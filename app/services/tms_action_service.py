"""Durable TMS mutation execution, idempotency, pincode validation, and reconciliation."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AmbiguousActionStateError,
    DuplicateActionError,
    NotFoundError,
    PincodeValidationError,
    TMSAmbiguousOutcomeError,
    TMSClientError,
    TMSConflictError,
)
from app.core.scheduling import VALID_SLOTS, validate_reattempt_schedule
from app.integrations.tms.contracts import ExternalActionResult, TMSClient
from app.models.brand_configuration import BrandConfiguration
from app.models.enums import (
    NDRProcessingStatus,
    ShipmentStatus,
    TimelineActor,
    TMSActionState,
    TMSActionType,
)
from app.models.ndr_event import NDREvent
from app.models.shipment import Shipment
from app.models.tms_action import TMSAction
from app.repositories.ndr_repository import NDREventRepository
from app.repositories.shipment_repository import ShipmentRepository
from app.repositories.timeline_repository import TimelineRepository
from app.repositories.tms_action_repository import TMSActionRepository
from app.security.hashing import build_idempotency_key, compute_payload_hash
from app.security.pii import default_pii_redactor

logger = logging.getLogger(__name__)
_PINCODE_RE = re.compile(r"^\d{6}$")


class TMSActionService:
    """Coordinates safe, durable, idempotent mutations against a TMSClient.

    Guarantees:
    - Idempotency key is persisted (PENDING) and committed BEFORE calling the TMS.
    - Re-attempts are validated against the 0..3 day window, slots, and Sunday exclusion.
    - Address updates validate pincode format locally and serviceability via TMS before writing.
    - Ambiguous outcomes (timeouts / 504 / lost response) transition to UNKNOWN and MUST be
      reconciled before retrying — preventing duplicate courier runs.
    """

    def __init__(
        self,
        session: Session,
        tms_client: TMSClient,
        *,
        timezone: str = "Asia/Kolkata",
    ) -> None:
        self.session = session
        self.tms_client = tms_client
        self.timezone = timezone
        self.shipments = ShipmentRepository(session)
        self.ndr_events = NDREventRepository(session)
        self.actions = TMSActionRepository(session)
        self.timeline = TimelineRepository(session)

    def _get_ndr_and_shipment(self, ndr_id: str) -> tuple[NDREvent, Shipment, BrandConfiguration]:
        ndr_event = self.ndr_events.get_by_ndr_id(ndr_id)
        if ndr_event is None:
            raise NotFoundError(f"NDR event '{ndr_id}' not found.")
        shipment = self.shipments.get_by_id(ndr_event.shipment_id)
        if shipment is None:
            raise NotFoundError(f"Shipment for NDR event '{ndr_id}' not found.")
        brand = shipment.brand
        return ndr_event, shipment, brand

    def _apply_confirmed_side_effects(
        self,
        *,
        action: TMSAction,
        shipment: Shipment,
        ndr_event: NDREvent,
        payload: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(UTC)
        action_type = TMSActionType(action.action_type)
        if action_type == TMSActionType.REATTEMPT:
            shipment.current_status = ShipmentStatus.REATTEMPT_SCHEDULED.value
            ndr_event.processing_status = NDRProcessingStatus.RESOLVED.value
        elif action_type == TMSActionType.ADDRESS_UPDATE:
            shipment.current_status = ShipmentStatus.ADDRESS_UPDATED.value
            ndr_event.processing_status = NDRProcessingStatus.RESOLVED.value
            if payload:
                if "line1" in payload:
                    shipment.address_line1 = str(payload["line1"])
                if "landmark" in payload:
                    shipment.address_landmark = str(payload["landmark"])
                if "pincode" in payload:
                    shipment.address_pincode = str(payload["pincode"])
                if payload.get("city"):
                    shipment.address_city = str(payload["city"])
        elif action_type == TMSActionType.PREPAID_LINK:
            shipment.current_status = ShipmentStatus.PREPAID_LINK_SENT.value
            ndr_event.processing_status = NDRProcessingStatus.RESOLVED.value
        elif action_type == TMSActionType.MARK_RTO:
            shipment.current_status = ShipmentStatus.RTO_MARKED.value
            ndr_event.processing_status = NDRProcessingStatus.RESOLVED.value
        elif action_type == TMSActionType.OPT_OUT:
            shipment.opted_out = True
            shipment.opted_out_at = now
            shipment.current_status = ShipmentStatus.OPTED_OUT.value
            ndr_event.processing_status = NDRProcessingStatus.OPTED_OUT.value

    def _persist_intent_or_get_existing(
        self,
        *,
        shipment: Shipment,
        ndr_event: NDREvent,
        action_type: TMSActionType,
        canonical_payload: dict[str, Any],
        conversation_id: uuid.UUID | None = None,
        explicit_idempotency_key: str | None = None,
        prevent_duplicate_active: bool = False,
    ) -> tuple[TMSAction, bool]:
        """Persist PENDING action with idempotency key BEFORE any external write call.

        Returns (action, should_execute).
        """
        payload_hash = compute_payload_hash(
            {
                "ndr_id": ndr_event.ndr_id,
                "action_type": action_type.value,
                "payload": canonical_payload,
            }
        )
        idem_key = explicit_idempotency_key or build_idempotency_key(
            ndr_event.ndr_id,
            action_type.value,
            canonical_payload,
        )

        existing = self.actions.get_by_idempotency_key(idem_key)
        if existing is not None:
            if existing.payload_hash != payload_hash:
                raise DuplicateActionError(
                    "Idempotency key was already persisted with a different payload.",
                    details={"idempotency_key": idem_key, "action_id": str(existing.id)},
                )
            if existing.state == TMSActionState.CONFIRMED.value:
                return existing, False
            if existing.state == TMSActionState.UNKNOWN.value:
                raise AmbiguousActionStateError(
                    "Previous attempt has UNKNOWN outcome. Reconcile before retrying.",
                    details={"action_id": str(existing.id), "idempotency_key": idem_key},
                )
            if existing.state == TMSActionState.FAILED.value and existing.reconciled_at is None:
                # Failed cleanly without ambiguity (e.g. exhausted explicit 500s) -> allow retry.
                existing.state = TMSActionState.PENDING.value
                self.session.commit()
                return existing, True
            if existing.state == TMSActionState.FAILED.value and existing.reconciled_at is not None:
                # Reconciled as absent on TMS -> safe to retry with same idempotency key.
                existing.state = TMSActionState.PENDING.value
                self.session.commit()
                return existing, True
            return existing, True

        if prevent_duplicate_active:
            active = self.actions.has_active_or_confirmed_action(shipment.id, action_type.value)
            if active is not None:
                raise DuplicateActionError(
                    f"A {action_type.value} action already exists in state {active.state} "
                    f"for shipment '{shipment.awb}'.",
                    details={"existing_action_id": str(active.id), "state": active.state},
                )

        redacted_payload = default_pii_redactor.redact_payload(
            canonical_payload,
            known_names=(shipment.customer_name,),
        )
        action = TMSAction(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            conversation_id=conversation_id,
            action_type=action_type.value,
            state=TMSActionState.PENDING.value,
            idempotency_key=idem_key,
            payload_hash=payload_hash,
            request_payload_redacted=redacted_payload,
            attempt_count=0,
        )
        self.actions.add(action)
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            tms_action_id=action.id,
            event_type="TMS_ACTION_PENDING",
            actor=TimelineActor.SYSTEM,
            summary=f"Persisted {action_type.value} intent prior to TMS call.",
            details={"idempotency_key": idem_key, "action_type": action_type.value},
        )
        # Durable commit BEFORE external HTTP mutation!
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raced = self.actions.get_by_idempotency_key(idem_key)
            if raced is None:
                raise
            if raced.state == TMSActionState.CONFIRMED.value:
                return raced, False
            if raced.state == TMSActionState.UNKNOWN.value:
                raise AmbiguousActionStateError(
                    "Concurrent attempt entered UNKNOWN state. Reconcile before retrying.",
                    details={"action_id": str(raced.id), "idempotency_key": idem_key},
                ) from None
            raise DuplicateActionError(
                f"Concurrent {action_type.value} action already in state {raced.state}.",
                details={"action_id": str(raced.id), "state": raced.state},
            ) from None
        return action, True

    def _execute_and_finalize(
        self,
        *,
        action: TMSAction,
        shipment: Shipment,
        ndr_event: NDREvent,
        caller: Callable[[], ExternalActionResult],
        raw_payload: dict[str, Any] | None = None,
    ) -> TMSAction:
        if hasattr(self.tms_client, "register_ndr_awb"):
            self.tms_client.register_ndr_awb(ndr_event.ndr_id, shipment.awb)
        try:
            result = caller()
        except TMSAmbiguousOutcomeError as exc:
            action.state = TMSActionState.UNKNOWN.value
            action.attempt_count += 1
            action.last_http_status = exc.http_status
            action.error_code = exc.code
            action.error_message = default_pii_redactor.redact_text(
                exc.message,
                known_names=(shipment.customer_name,),
            )
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                tms_action_id=action.id,
                event_type="TMS_ACTION_UNKNOWN",
                actor=TimelineActor.TMS,
                summary=(
                    f"{action.action_type} outcome is UNKNOWN after lost response/timeout. "
                    "Reconciliation required before retry."
                ),
                details={"error_code": exc.code, "idempotency_key": action.idempotency_key},
            )
            self.session.commit()
            logger.warning(
                "TMS mutation marked UNKNOWN pending reconciliation",
                extra={
                    "action_id": str(action.id),
                    "action_type": action.action_type,
                    "idempotency_key": action.idempotency_key,
                    "error_code": exc.code,
                },
            )
            return action
        except (TMSConflictError, TMSClientError) as exc:
            action.state = TMSActionState.FAILED.value
            action.attempt_count += 1
            action.last_http_status = exc.http_status
            action.error_code = exc.code
            action.error_message = default_pii_redactor.redact_text(
                exc.message,
                known_names=(shipment.customer_name,),
            )
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                tms_action_id=action.id,
                event_type="TMS_ACTION_FAILED",
                actor=TimelineActor.TMS,
                summary=f"{action.action_type} failed with {exc.code}.",
                details={
                    "error_code": exc.code,
                    "http_status": exc.http_status,
                    "idempotency_key": action.idempotency_key,
                },
            )
            self.session.commit()
            return action

        action.state = TMSActionState.CONFIRMED.value
        action.attempt_count += result.attempts
        action.last_http_status = result.http_status
        action.external_action_id = result.external_action_id
        action.response_payload_redacted = default_pii_redactor.redact_payload(
            result.response_body,
            known_names=(shipment.customer_name,),
        )
        action.error_code = None
        action.error_message = None
        action.confirmed_at = datetime.now(UTC)

        self._apply_confirmed_side_effects(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            payload=raw_payload,
        )
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            tms_action_id=action.id,
            event_type="TMS_ACTION_CONFIRMED",
            actor=TimelineActor.TMS,
            summary=f"{action.action_type} confirmed by TMS (replayed={result.replayed}).",
            details={
                "external_action_id": result.external_action_id,
                "attempts": result.attempts,
                "replayed": result.replayed,
            },
        )
        self.session.commit()
        return action

    def schedule_reattempt(
        self,
        *,
        ndr_id: str,
        delivery_date: date,
        slot: str,
        notes: str | None = None,
        conversation_id: uuid.UUID | None = None,
        reference_date: date | None = None,
        idempotency_key: str | None = None,
    ) -> TMSAction:
        ndr_event, shipment, brand = self._get_ndr_and_shipment(ndr_id)
        allowed_slots = tuple(brand.allowed_slots) if brand.allowed_slots else VALID_SLOTS
        validated_date, validated_slot = validate_reattempt_schedule(
            delivery_date,
            slot,
            reference_date=reference_date,
            max_days_ahead=brand.max_reattempt_days,
            exclude_sundays=brand.no_sunday_delivery,
            allowed_slots=allowed_slots,
            tz_name=self.timezone,
        )
        payload: dict[str, Any] = {
            "delivery_date": validated_date.isoformat(),
            "slot": validated_slot,
        }
        if notes is not None:
            payload["notes"] = notes

        action, should_execute = self._persist_intent_or_get_existing(
            shipment=shipment,
            ndr_event=ndr_event,
            action_type=TMSActionType.REATTEMPT,
            canonical_payload=payload,
            conversation_id=conversation_id,
            explicit_idempotency_key=idempotency_key,
            prevent_duplicate_active=True,
        )
        if not should_execute:
            return action
        return self._execute_and_finalize(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            raw_payload=payload,
            caller=lambda: self.tms_client.schedule_reattempt(
                ndr_id=ndr_event.ndr_id,
                delivery_date=validated_date,
                slot=validated_slot,
                idempotency_key=action.idempotency_key,
                notes=notes,
            ),
        )

    def check_pincode_serviceability(self, pincode: str) -> tuple[bool, str | None, str | None]:
        """Validate 6-digit format locally, then query the TMS pincode endpoint."""
        cleaned = pincode.strip()
        if not _PINCODE_RE.fullmatch(cleaned):
            return False, None, "INVALID_PINCODE_FORMAT"
        result = self.tms_client.check_pincode(cleaned)
        return result.serviceable, result.city, result.reason

    def update_address(
        self,
        *,
        ndr_id: str,
        line1: str,
        landmark: str,
        pincode: str,
        city: str | None = None,
        conversation_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> TMSAction:
        ndr_event, shipment, _brand = self._get_ndr_and_shipment(ndr_id)
        cleaned_pincode = pincode.strip()
        serviceable, resolved_city, reason = self.check_pincode_serviceability(cleaned_pincode)
        if not serviceable:
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                event_type="PINCODE_CHECK_FAILED",
                actor=TimelineActor.SYSTEM,
                summary=f"Rejected address update for pincode {cleaned_pincode} ({reason}).",
                details={"pincode": cleaned_pincode, "reason": reason},
            )
            self.session.commit()
            raise PincodeValidationError(
                f"Pincode '{cleaned_pincode}' is not valid or serviceable ({reason}).",
                details={"pincode": cleaned_pincode, "reason": reason},
            )

        payload: dict[str, Any] = {
            "line1": line1.strip(),
            "landmark": landmark.strip(),
            "pincode": cleaned_pincode,
        }
        effective_city = city.strip() if city else resolved_city
        if effective_city:
            payload["city"] = effective_city

        action, should_execute = self._persist_intent_or_get_existing(
            shipment=shipment,
            ndr_event=ndr_event,
            action_type=TMSActionType.ADDRESS_UPDATE,
            canonical_payload=payload,
            conversation_id=conversation_id,
            explicit_idempotency_key=idempotency_key,
        )
        if not should_execute:
            return action
        return self._execute_and_finalize(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            raw_payload=payload,
            caller=lambda: self.tms_client.update_address(
                ndr_id=ndr_event.ndr_id,
                line1=payload["line1"],
                landmark=payload["landmark"],
                pincode=cleaned_pincode,
                city=effective_city,
                idempotency_key=action.idempotency_key,
            ),
        )

    def send_prepaid_link(
        self,
        *,
        ndr_id: str,
        send_sms: bool = True,
        conversation_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> TMSAction:
        ndr_event, shipment, _brand = self._get_ndr_and_shipment(ndr_id)
        payload = {"send_sms": send_sms}
        action, should_execute = self._persist_intent_or_get_existing(
            shipment=shipment,
            ndr_event=ndr_event,
            action_type=TMSActionType.PREPAID_LINK,
            canonical_payload=payload,
            conversation_id=conversation_id,
            explicit_idempotency_key=idempotency_key,
            prevent_duplicate_active=True,
        )
        if not should_execute:
            return action
        return self._execute_and_finalize(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            raw_payload=payload,
            caller=lambda: self.tms_client.send_prepaid_link(
                ndr_id=ndr_event.ndr_id,
                send_sms=send_sms,
                idempotency_key=action.idempotency_key,
            ),
        )

    def mark_rto(
        self,
        *,
        ndr_id: str,
        reason: str,
        conversation_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> TMSAction:
        ndr_event, shipment, _brand = self._get_ndr_and_shipment(ndr_id)
        payload = {"reason": reason.strip()}
        action, should_execute = self._persist_intent_or_get_existing(
            shipment=shipment,
            ndr_event=ndr_event,
            action_type=TMSActionType.MARK_RTO,
            canonical_payload=payload,
            conversation_id=conversation_id,
            explicit_idempotency_key=idempotency_key,
            prevent_duplicate_active=True,
        )
        if not should_execute:
            return action
        return self._execute_and_finalize(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            raw_payload=payload,
            caller=lambda: self.tms_client.mark_rto(
                ndr_id=ndr_event.ndr_id,
                reason=payload["reason"],
                idempotency_key=action.idempotency_key,
            ),
        )

    def opt_out(
        self,
        *,
        ndr_id: str,
        reason: str = "CUSTOMER_REQUESTED_STOP",
        conversation_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> TMSAction:
        ndr_event, shipment, _brand = self._get_ndr_and_shipment(ndr_id)
        payload = {"reason": reason.strip()}
        action, should_execute = self._persist_intent_or_get_existing(
            shipment=shipment,
            ndr_event=ndr_event,
            action_type=TMSActionType.OPT_OUT,
            canonical_payload=payload,
            conversation_id=conversation_id,
            explicit_idempotency_key=idempotency_key,
        )
        if not should_execute:
            return action
        return self._execute_and_finalize(
            action=action,
            shipment=shipment,
            ndr_event=ndr_event,
            raw_payload=payload,
            caller=lambda: self.tms_client.opt_out(
                ndr_id=ndr_event.ndr_id,
                reason=payload["reason"],
                idempotency_key=action.idempotency_key,
            ),
        )

    def reconcile_action(self, action_id: uuid.UUID) -> TMSAction:
        """Query the TMS read-only before retrying an UNKNOWN action."""
        action = self.actions.get_by_id(action_id)
        if action is None:
            raise NotFoundError(f"TMS action '{action_id}' not found.")
        if action.state != TMSActionState.UNKNOWN.value:
            return action

        shipment = self.shipments.get_by_id(action.shipment_id)
        ndr_event = self.ndr_events.get_by_id(action.ndr_event_id)
        if shipment is None or ndr_event is None:
            raise NotFoundError("Associated shipment or NDR event missing for action.")

        if hasattr(self.tms_client, "reconcile_action_from_shipment"):
            lookup = self.tms_client.reconcile_action_from_shipment(
                awb=shipment.awb,
                action_type=action.action_type,
                payload=dict(action.request_payload_redacted or {}),
            )
        else:
            lookup = self.tms_client.lookup_action_by_idempotency_key(action.idempotency_key)
        now = datetime.now(UTC)
        action.reconciled_at = now

        if lookup.found:
            action.state = TMSActionState.CONFIRMED.value
            action.external_action_id = lookup.external_action_id
            action.response_payload_redacted = default_pii_redactor.redact_payload(
                lookup.response_body,
                known_names=(shipment.customer_name,),
            )
            action.error_code = None
            action.error_message = None
            action.confirmed_at = now
            self._apply_confirmed_side_effects(
                action=action,
                shipment=shipment,
                ndr_event=ndr_event,
                payload=None,
            )
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                tms_action_id=action.id,
                event_type="TMS_ACTION_RECONCILED_CONFIRMED",
                actor=TimelineActor.TMS,
                summary=(
                    f"Reconciled UNKNOWN {action.action_type} as CONFIRMED "
                    f"without issuing a duplicate write."
                ),
                details={
                    "external_action_id": lookup.external_action_id,
                    "idempotency_key": action.idempotency_key,
                },
            )
        else:
            action.state = TMSActionState.FAILED.value
            action.error_code = "RECONCILED_NOT_FOUND"
            action.error_message = (
                "Verified absent on TMS during reconciliation; safe to retry with same key."
            )
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                tms_action_id=action.id,
                event_type="TMS_ACTION_RECONCILED_ABSENT",
                actor=TimelineActor.TMS,
                summary=(
                    f"Reconciled UNKNOWN {action.action_type} as absent on TMS; "
                    "marked FAILED and safe for controlled retry."
                ),
                details={"idempotency_key": action.idempotency_key},
            )

        self.session.commit()
        return action

    def reconcile_all_unknown(self, *, limit: int = 100) -> list[TMSAction]:
        unknown_actions = self.actions.list_by_state(TMSActionState.UNKNOWN, limit=limit)
        return [self.reconcile_action(action.id) for action in unknown_actions]
