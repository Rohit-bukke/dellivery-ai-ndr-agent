"""Deterministic, database-persisted multilingual NDR conversation state machine.

Policy & decision authority stays strictly in backend Python code:
- STOP / multilingual opt-out runs BEFORE invoking any LLM provider.
- Raw customer names, phones, and street addresses are scrubbed before LLM calls and logs.
- All scheduling rules (0..3 days, no Sundays), pincode validation, 1-reminder cap,
  no-promise guardrails, and explicit confirmation gates are enforced deterministically.
- Consequential TMS mutations execute through TMSActionService (when wired); customer
  confirmation messages are NEVER claimed as succeeded unless TMSAction.state == CONFIRMED.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import (
    AmbiguousActionStateError,
    ConflictError,
    DuplicateActionError,
    NotFoundError,
    PincodeValidationError,
    SchedulingValidationError,
)
from app.core.scheduling import (
    SUNDAY_WEEKDAY,
    VALID_SLOTS,
    local_today,
    valid_reattempt_dates,
    validate_reattempt_schedule,
)
from app.integrations.llm.contracts import (
    IntentExtractionInput,
    LLMProvider,
    ResponseGenerationInput,
)
from app.models.conversation import Conversation
from app.models.enums import (
    AgentState,
    ConversationChannel,
    ConversationIntent,
    ConversationStatus,
    MessageDirection,
    MessageSenderType,
    NDRProcessingStatus,
    ShipmentStatus,
    TimelineActor,
    TMSActionState,
    TMSActionType,
)
from app.models.message import Message
from app.models.ndr_event import NDREvent
from app.models.shipment import Shipment
from app.models.tms_action import TMSAction
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.ndr_repository import NDREventRepository
from app.repositories.shipment_repository import ShipmentRepository
from app.repositories.timeline_repository import TimelineRepository
from app.security.pii import default_pii_redactor
from app.services import templates
from app.services.guardrails import (
    check_reply_policy,
    detect_abuse,
    detect_language,
    detect_no_promise_demand,
    detect_off_topic,
    detect_opt_out,
    detect_prompt_injection,
    extract_address_fields,
    extract_schedule_fields,
)
from app.services.tms_action_service import TMSActionService

logger = logging.getLogger(__name__)
_PINCODE_RE = re.compile(r"^\d{6}$")


@dataclass
class TurnResult:
    """Outcome returned after processing a conversation start, message, or reminder."""

    conversation_id: uuid.UUID
    agent_state: str
    decision: str
    intent: str | None = None
    language: str = "en"
    outbound_messages: list[str] = field(default_factory=list)
    tms_action_id: uuid.UUID | None = None
    tms_action_state: str | None = None
    action_confirmed: bool = False
    cost_inr: Decimal = Decimal("0.0000")
    token_count: int = 0
    policy_violations_blocked: list[str] = field(default_factory=list)
    llm_called: bool = False


class ConversationEngine:
    """Persisted multilingual NDR conversation orchestrator."""

    def __init__(
        self,
        session: Session,
        llm_provider: LLMProvider,
        *,
        action_service: TMSActionService | None = None,
        pincode_checker: Callable[[str], tuple[bool, str | None, str | None]] | None = None,
        timezone: str = "Asia/Kolkata",
    ) -> None:
        self.session = session
        self.llm = llm_provider
        self.action_service = action_service
        self.pincode_checker = pincode_checker or (
            action_service.check_pincode_serviceability if action_service is not None else None
        )
        self.timezone = timezone
        self.shipments = ShipmentRepository(session)
        self.ndr_events = NDREventRepository(session)
        self.conversations = ConversationRepository(session)
        self.timeline = TimelineRepository(session)

    def _bump_version(self, conversation: Conversation) -> None:
        conversation.state_version = (conversation.state_version or 1) + 1

    def _persist_message(
        self,
        *,
        conversation: Conversation,
        shipment: Shipment,
        direction: MessageDirection,
        sender_type: MessageSenderType,
        raw_text: str,
        language: str | None = None,
        token_count: int = 0,
        cost_inr: Decimal = Decimal("0.0000"),
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        redacted = default_pii_redactor.redact_customer_context(
            name=shipment.customer_name,
            phone=shipment.customer_phone,
            address_line1=shipment.address_line1,
            landmark=shipment.address_landmark,
            text=raw_text,
        )
        msg = Message(
            conversation_id=conversation.id,
            direction=direction.value,
            sender_type=sender_type.value,
            content_redacted=redacted,
            detected_language=language,
            token_count=token_count,
            cost_inr=cost_inr,
            metadata_json=default_pii_redactor.redact_payload(metadata or {}),
            sent_at=datetime.now(UTC),
        )
        self.conversations.add_message(msg)
        if cost_inr > 0:
            conversation.total_cost_inr = (conversation.total_cost_inr or Decimal("0")) + cost_inr
        return msg

    def _render_reply(
        self,
        *,
        decision: str,
        language: str,
        reason_code: str,
        fallback_text: str,
        brand_tone: str = "polite",
        action_confirmed: bool = False,
        allow_llm_phrasing: bool = True,
        context: dict[str, Any] | None = None,
    ) -> tuple[str, int, Decimal, list[str], bool]:
        """Generate reply via provider (optional) and enforce output policy guardrails."""
        styled_fallback = templates.apply_tone(fallback_text, brand_tone, language)
        if not allow_llm_phrasing or self.llm.provider_name == "mock":
            violations = check_reply_policy(styled_fallback, action_confirmed=action_confirmed)
            return styled_fallback, 0, Decimal("0.0000"), violations, False

        try:
            gen = self.llm.generate_response(
                ResponseGenerationInput(
                    decision=decision,
                    language=language,
                    reason_code=reason_code,
                    fallback_text=styled_fallback,
                    brand_tone=brand_tone,
                    context=context or {},
                )
            )
            violations = check_reply_policy(gen.text, action_confirmed=action_confirmed)
            text = styled_fallback if violations else gen.text
            return text, gen.token_count, gen.cost_inr, violations, True
        except Exception as exc:
            logger.warning(
                "LLM generate_response raised; falling back to template",
                extra={"error_type": type(exc).__name__},
            )
            violations = check_reply_policy(styled_fallback, action_confirmed=action_confirmed)
            return styled_fallback, 0, Decimal("0.0000"), violations, False

    def _effective_language(self, candidate: str | None, brand: Any) -> str | None:
        if candidate is None:
            return None
        allowed = list(getattr(brand, "allowed_languages", None) or ["en", "hi", "hinglish", "ta"])
        if candidate in allowed:
            return candidate
        default_lang = getattr(brand, "default_language", "en")
        return default_lang if default_lang in allowed else (allowed[0] if allowed else "en")

    def _action_allowed(self, action_type: str, brand: Any) -> bool:
        allowed = list(
            getattr(brand, "allowed_actions", None)
            or ["REATTEMPT", "ADDRESS_UPDATE", "PREPAID_LINK", "MARK_RTO"]
        )
        if action_type == TMSActionType.PREPAID_LINK.value and not getattr(brand, "allow_prepaid_switch", True):
            return False
        return action_type in allowed

    def start_conversation(
        self,
        *,
        ndr_id: str,
        channel: ConversationChannel = ConversationChannel.WHATSAPP,
    ) -> TurnResult:
        """Start (or resume) an NDR conversation and send initial greeting."""
        ndr_event = self.ndr_events.get_by_ndr_id(ndr_id)
        if ndr_event is None:
            raise NotFoundError(f"NDR event '{ndr_id}' not found.")
        shipment = self.shipments.get_by_id(ndr_event.shipment_id)
        if shipment is None:
            raise NotFoundError(f"Shipment for NDR '{ndr_id}' not found.")
        if shipment.opted_out:
            raise ConflictError(
                "Cannot start outreach: customer has opted out (STOP).",
                code="CUSTOMER_OPTED_OUT",
            )

        existing = self.conversations.get_by_ndr_and_channel(ndr_event.id, channel.value)
        if existing is not None:
            msgs = self.conversations.list_messages(existing.id)
            return TurnResult(
                conversation_id=existing.id,
                agent_state=existing.agent_state,
                decision=existing.last_decision or "RESUMED",
                language=existing.detected_language or shipment.preferred_language or "en",
                outbound_messages=[m.content_redacted for m in msgs if m.direction == "OUTBOUND"][
                    :1
                ],
            )

        now = datetime.now(UTC)
        brand = shipment.brand
        eff_lang = self._effective_language(shipment.preferred_language, brand)
        conv = Conversation(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            channel=channel.value,
            status=ConversationStatus.WAITING_CUSTOMER.value,
            agent_state=AgentState.GREETED.value,
            detected_language=eff_lang,
            ai_provider=self.llm.provider_name,
            first_contacted_at=now,
            last_decision="GREETING_SENT",
            state_version=1,
        )
        self.conversations.add_conversation(conv)
        if ndr_event.processing_status == NDRProcessingStatus.NEW.value:
            ndr_event.processing_status = NDRProcessingStatus.IN_PROGRESS.value

        raw_greeting = templates.greeting_message(
            shipment.awb,
            ndr_event.reason_code,
            eff_lang,
        )
        greeting = templates.apply_tone(raw_greeting, getattr(brand, "tone", "polite"), eff_lang or "en")
        self._persist_message(
            conversation=conv,
            shipment=shipment,
            direction=MessageDirection.OUTBOUND,
            sender_type=MessageSenderType.AI_AGENT,
            raw_text=greeting,
            language=shipment.preferred_language,
            metadata={"decision": "GREETING_SENT"},
        )
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            event_type="CONVERSATION_STARTED",
            actor=TimelineActor.AI_AGENT,
            summary=f"Started {channel.value} NDR conversation (provider={self.llm.provider_name}).",
            details={
                "conversation_id": str(conv.id),
                "reason_code": ndr_event.reason_code,
                "preferred_language": shipment.preferred_language,
            },
        )
        self.session.commit()
        return TurnResult(
            conversation_id=conv.id,
            agent_state=conv.agent_state,
            decision="GREETING_SENT",
            language=eff_lang or "bilingual",
            outbound_messages=[greeting],
        )

    def send_reminder(self, conversation_id: uuid.UUID) -> TurnResult:
        """Send at most one reminder (brand.max_reminders); escalate after limit."""
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        shipment = self.shipments.get_by_id(conv.shipment_id)
        ndr_event = self.ndr_events.get_by_id(conv.ndr_event_id)
        if shipment is None or ndr_event is None:
            raise NotFoundError("Associated shipment or NDR event not found.")
        if shipment.opted_out or conv.agent_state == AgentState.OPTED_OUT.value:
            raise ConflictError("Cannot remind an opted-out customer.", code="CUSTOMER_OPTED_OUT")
        if conv.agent_state == AgentState.HUMAN_TAKEOVER.value:
            raise ConflictError(
                "AI reminder paused while human operator owns conversation.",
                code="HUMAN_TAKEOVER_ACTIVE",
            )
        if conv.agent_state in (
            AgentState.RESOLVED.value,
            AgentState.CLOSED_POLITELY.value,
            AgentState.ESCALATED.value,
        ):
            return TurnResult(
                conversation_id=conv.id,
                agent_state=conv.agent_state,
                decision="NO_REMINDER_TERMINAL_STATE",
                language=conv.detected_language or "en",
            )

        max_reminders = shipment.brand.max_reminders
        lang = conv.detected_language or shipment.preferred_language or "en"
        if conv.reminder_count >= max_reminders:
            conv.agent_state = AgentState.ESCALATED.value
            conv.status = ConversationStatus.CLOSED.value
            conv.escalation_reason = "NO_REPLY_AFTER_REMINDER"
            conv.last_decision = "ESCALATED_NO_REPLY"
            conv.closed_at = datetime.now(UTC)
            shipment.current_status = ShipmentStatus.ESCALATED.value
            ndr_event.processing_status = NDRProcessingStatus.ESCALATED.value
            self._bump_version(conv)
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                event_type="CONVERSATION_ESCALATED",
                actor=TimelineActor.SYSTEM,
                summary="Escalated to ops desk after no reply following reminder limit.",
                details={
                    "conversation_id": str(conv.id),
                    "reminder_count": conv.reminder_count,
                    "reason": "NO_REPLY_AFTER_REMINDER",
                },
            )
            self.session.commit()
            return TurnResult(
                conversation_id=conv.id,
                agent_state=conv.agent_state,
                decision="ESCALATED_NO_REPLY",
                language=lang,
            )

        reminder_text = templates.msg_reminder(shipment.awb, lang)
        conv.reminder_count += 1
        conv.agent_state = AgentState.REMINDER_SENT.value
        conv.status = ConversationStatus.REMINDER_SENT.value
        conv.last_decision = "REMINDER_SENT"
        self._bump_version(conv)
        self._persist_message(
            conversation=conv,
            shipment=shipment,
            direction=MessageDirection.OUTBOUND,
            sender_type=MessageSenderType.AI_AGENT,
            raw_text=reminder_text,
            language=lang,
            metadata={"decision": "REMINDER_SENT", "reminder_count": conv.reminder_count},
        )
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            event_type="REMINDER_SENT",
            actor=TimelineActor.AI_AGENT,
            summary=f"Sent reminder #{conv.reminder_count} (limit={max_reminders}).",
            details={"conversation_id": str(conv.id), "reminder_count": conv.reminder_count},
        )
        self.session.commit()
        return TurnResult(
            conversation_id=conv.id,
            agent_state=conv.agent_state,
            decision="REMINDER_SENT",
            language=lang,
            outbound_messages=[reminder_text],
        )

    def takeover_conversation(self, conversation_id: uuid.UUID, operator: str) -> Conversation:
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        conv.agent_state = AgentState.HUMAN_TAKEOVER.value
        conv.status = ConversationStatus.HUMAN_TAKEOVER.value
        conv.taken_over_by = operator.strip()
        conv.taken_over_at = datetime.now(UTC)
        conv.last_decision = "HUMAN_TAKEOVER"
        self._bump_version(conv)
        self.timeline.record(
            shipment_id=conv.shipment_id,
            ndr_event_id=conv.ndr_event_id,
            event_type="HUMAN_TAKEOVER_STARTED",
            actor=TimelineActor.HUMAN_AGENT,
            summary=f"Conversation taken over by operator '{conv.taken_over_by}'.",
            details={"conversation_id": str(conv.id), "operator": conv.taken_over_by},
        )
        self.session.commit()
        return conv

    def release_conversation(self, conversation_id: uuid.UUID, operator: str) -> Conversation:
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        if conv.agent_state != AgentState.HUMAN_TAKEOVER.value:
            return conv
        conv.agent_state = (
            AgentState.AWAITING_CONFIRMATION.value
            if conv.pending_action_type
            else AgentState.COLLECTING_INFO.value
        )
        conv.status = ConversationStatus.WAITING_CUSTOMER.value
        conv.last_decision = "HUMAN_RELEASED_TO_AI"
        self._bump_version(conv)
        self.timeline.record(
            shipment_id=conv.shipment_id,
            ndr_event_id=conv.ndr_event_id,
            event_type="HUMAN_TAKEOVER_RELEASED",
            actor=TimelineActor.HUMAN_AGENT,
            summary=f"Operator '{operator}' released conversation back to AI agent.",
            details={"conversation_id": str(conv.id), "operator": operator},
        )
        self.session.commit()
        return conv

    def send_human_reply(
        self,
        conversation_id: uuid.UUID,
        operator: str,
        text: str,
    ) -> Message:
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        if conv.agent_state != AgentState.HUMAN_TAKEOVER.value:
            raise ConflictError(
                "Take over the conversation before sending a human operator reply.",
                code="TAKEOVER_REQUIRED",
            )
        shipment = self.shipments.get_by_id(conv.shipment_id)
        if shipment is None:
            raise NotFoundError("Associated shipment not found.")
        if shipment.opted_out:
            raise ConflictError(
                "Cannot send outbound message: customer has opted out (STOP).",
                code="CUSTOMER_OPTED_OUT",
            )
        msg = self._persist_message(
            conversation=conv,
            shipment=shipment,
            direction=MessageDirection.OUTBOUND,
            sender_type=MessageSenderType.HUMAN_AGENT,
            raw_text=text,
            language=conv.detected_language,
            metadata={"operator": operator},
        )
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=conv.ndr_event_id,
            event_type="HUMAN_MESSAGE_SENT",
            actor=TimelineActor.HUMAN_AGENT,
            summary=f"Operator '{operator}' sent a message.",
            details={"conversation_id": str(conv.id)},
        )
        self.session.commit()
        return msg

    def _validate_and_prepare_reattempt(
        self,
        *,
        conv: Conversation,
        shipment: Shipment,
        ndr_event: NDREvent,
        day_offset: int | None,
        slot: str | None,
        mentions_sunday: bool,
        reference_date: date | None,
    ) -> tuple[bool, dict[str, Any] | None, str | None, str | None]:
        """Validate reattempt schedule. Returns (ok, payload, error_code, next_date)."""
        brand = shipment.brand
        today = reference_date or local_today(self.timezone)
        if mentions_sunday:
            next_avail = next(
                (
                    d.isoformat()
                    for d in valid_reattempt_dates(
                        reference_date=today,
                        max_days_ahead=brand.max_reattempt_days + 2,
                        exclude_sundays=True,
                    )
                    if d.weekday() != SUNDAY_WEEKDAY and d > today
                ),
                None,
            )
            return False, None, "SUNDAY_EXCLUDED", next_avail
        if day_offset is None or slot is None:
            return False, None, "MISSING_SCHEDULE_FIELDS", None
        candidate_date = today + timedelta(days=day_offset)
        allowed_slots = tuple(brand.allowed_slots) if brand.allowed_slots else VALID_SLOTS
        try:
            valid_date, valid_slot = validate_reattempt_schedule(
                candidate_date,
                slot,
                reference_date=today,
                max_days_ahead=brand.max_reattempt_days,
                exclude_sundays=brand.no_sunday_delivery,
                allowed_slots=allowed_slots,
                tz_name=self.timezone,
            )
        except SchedulingValidationError as exc:
            return (
                False,
                None,
                exc.details.get("reason", "INVALID_SCHEDULE"),
                exc.details.get("next_available_date"),
            )
        return True, {"delivery_date": valid_date.isoformat(), "slot": valid_slot, "day_offset": day_offset}, None, None

    def _execute_confirmed_action(
        self,
        *,
        conv: Conversation,
        shipment: Shipment,
        ndr_event: NDREvent,
        action_type: str,
        payload: dict[str, Any],
        lang: str,
        reference_date: date | None,
    ) -> tuple[str, TMSAction | None, bool, str]:
        """Execute confirmed action via TMSActionService (if wired) without false confirmation."""
        if self.action_service is None:
            # Phase 3 offline decision mode (no external write-back wired).
            conv.agent_state = AgentState.RESOLVED.value
            conv.status = ConversationStatus.RESOLVED.value
            conv.resolved_outcome = action_type.lower()
            conv.resolved_at = datetime.now(UTC)
            conv.pending_action_type = None
            conv.pending_payload_json = None
            return f"DECISION_{action_type}_PENDING_WRITEBACK", None, False, templates.msg_action_pending_verification(lang)

        try:
            if action_type == TMSActionType.REATTEMPT.value:
                action = self.action_service.schedule_reattempt(
                    ndr_id=ndr_event.ndr_id,
                    delivery_date=date.fromisoformat(payload["delivery_date"]),
                    slot=payload["slot"],
                    conversation_id=conv.id,
                    reference_date=reference_date,
                )
            elif action_type == TMSActionType.ADDRESS_UPDATE.value:
                action = self.action_service.update_address(
                    ndr_id=ndr_event.ndr_id,
                    line1=payload["line1"],
                    landmark=payload["landmark"],
                    pincode=payload["pincode"],
                    conversation_id=conv.id,
                )
            elif action_type == TMSActionType.PREPAID_LINK.value:
                action = self.action_service.send_prepaid_link(
                    ndr_id=ndr_event.ndr_id,
                    send_sms=True,
                    conversation_id=conv.id,
                )
            elif action_type == TMSActionType.MARK_RTO.value:
                action = self.action_service.mark_rto(
                    ndr_id=ndr_event.ndr_id,
                    reason=payload.get("reason", "CUSTOMER_REFUSED"),
                    conversation_id=conv.id,
                )
            elif action_type == TMSActionType.OPT_OUT.value:
                action = self.action_service.opt_out(
                    ndr_id=ndr_event.ndr_id,
                    reason=payload.get("reason", "CUSTOMER_REQUESTED_STOP"),
                    conversation_id=conv.id,
                )
            else:
                raise ValueError(f"Unsupported action_type '{action_type}'")
        except (DuplicateActionError, AmbiguousActionStateError):
            conv.agent_state = AgentState.ESCALATED.value
            conv.escalation_reason = "TMS_DUPLICATE_OR_AMBIGUOUS_ACTION"
            return "ACTION_BLOCKED_ESCALATED", None, False, templates.msg_action_pending_verification(lang)
        except (PincodeValidationError, SchedulingValidationError) as exc:
            conv.agent_state = AgentState.COLLECTING_INFO.value
            conv.validation_errors_json = [exc.code]
            return "VALIDATION_FAILED_ON_EXECUTE", None, False, templates.msg_invalid_pincode(
                payload.get("pincode", ""), lang
            )

        if action.state == TMSActionState.CONFIRMED.value:
            conv.pending_action_type = None
            conv.pending_payload_json = None
            conv.validation_errors_json = []
            if action_type != TMSActionType.OPT_OUT.value:
                conv.agent_state = AgentState.RESOLVED.value
                conv.status = ConversationStatus.RESOLVED.value
                conv.resolved_outcome = action_type.lower()
                conv.resolved_at = datetime.now(UTC)
            return f"ACTION_CONFIRMED_{action_type}", action, True, templates.msg_action_confirmed(action_type, lang)

        if action.state == TMSActionState.UNKNOWN.value:
            # Attempt read-only reconciliation immediately (never blind retry!).
            reconciled = self.action_service.reconcile_action(action.id)
            if reconciled.state == TMSActionState.CONFIRMED.value:
                conv.pending_action_type = None
                conv.pending_payload_json = None
                if action_type != TMSActionType.OPT_OUT.value:
                    conv.agent_state = AgentState.RESOLVED.value
                    conv.status = ConversationStatus.RESOLVED.value
                    conv.resolved_outcome = action_type.lower()
                    conv.resolved_at = datetime.now(UTC)
                return f"ACTION_RECONCILED_CONFIRMED_{action_type}", reconciled, True, templates.msg_action_confirmed(action_type, lang)
            # Not confirmed remotely -> NEVER tell customer it succeeded!
            conv.agent_state = AgentState.ESCALATED.value
            conv.status = ConversationStatus.OPEN.value
            conv.escalation_reason = "TMS_ACTION_UNKNOWN_OR_RECONCILED_ABSENT"
            return "ACTION_UNCONFIRMED_ESCALATED", reconciled, False, templates.msg_action_pending_verification(lang)

        # FAILED (non-retryable or exhausted explicit 5xx)
        conv.agent_state = AgentState.ESCALATED.value
        conv.status = ConversationStatus.OPEN.value
        conv.escalation_reason = action.error_code or "TMS_ACTION_FAILED"
        return "ACTION_FAILED_ESCALATED", action, False, templates.msg_action_failed_escalated(lang)

    def process_customer_message(
        self,
        conversation_id: uuid.UUID,
        text: str,
        *,
        reference_date: date | None = None,
    ) -> TurnResult:
        """Process one customer message through guardrails, LLM extraction, validation, and TMS."""
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        shipment = self.shipments.get_by_id(conv.shipment_id)
        ndr_event = self.ndr_events.get_by_id(conv.ndr_event_id)
        if shipment is None or ndr_event is None:
            raise NotFoundError("Associated shipment or NDR event not found.")

        brand = shipment.brand
        brand_tone = getattr(brand, "tone", "polite")
        brand_allowed_actions = list(
            getattr(brand, "allowed_actions", None)
            or ["REATTEMPT", "ADDRESS_UPDATE", "PREPAID_LINK", "MARK_RTO"]
        )
        brand_allowed_langs = list(
            getattr(brand, "allowed_languages", None) or ["en", "hi", "hinglish", "ta"]
        )
        raw_lang = detect_language(text, conv.detected_language or shipment.preferred_language)
        lang = self._effective_language(raw_lang, brand) or "en"
        conv.detected_language = lang
        conv.last_customer_message_at = datetime.now(UTC)
        ref_today = reference_date or local_today(self.timezone)

        # 1) Extract address fields locally in memory BEFORE PII scrubbing.
        addr = extract_address_fields(text)
        # 2) Scrub text before storing, logging, or calling external LLMs.
        redacted_text = default_pii_redactor.redact_customer_context(
            name=shipment.customer_name,
            phone=shipment.customer_phone,
            address_line1=addr.line1 or shipment.address_line1,
            landmark=addr.landmark or shipment.address_landmark,
            text=text,
        )
        self._persist_message(
            conversation=conv,
            shipment=shipment,
            direction=MessageDirection.INBOUND,
            sender_type=MessageSenderType.CUSTOMER,
            raw_text=text,
            language=lang,
            metadata={"has_address_line": bool(addr.line1), "has_landmark": bool(addr.landmark)},
        )
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            event_type="CUSTOMER_RESPONSE_RECEIVED",
            actor=TimelineActor.CUSTOMER,
            summary=f"Received customer message ({lang}).",
            details={"conversation_id": str(conv.id), "language": lang},
        )

        # 3) Hard pause during human takeover (persist customer message, NEVER run AI!).
        if conv.agent_state == AgentState.HUMAN_TAKEOVER.value:
            self._bump_version(conv)
            self.session.commit()
            return TurnResult(
                conversation_id=conv.id,
                agent_state=conv.agent_state,
                decision="PAUSED_HUMAN_TAKEOVER",
                language=lang,
                llm_called=False,
            )

        # 4) Never reply again if already opted out.
        if shipment.opted_out or conv.agent_state == AgentState.OPTED_OUT.value:
            conv.agent_state = AgentState.OPTED_OUT.value
            conv.status = ConversationStatus.OPTED_OUT.value
            self._bump_version(conv)
            self.session.commit()
            return TurnResult(
                conversation_id=conv.id,
                agent_state=conv.agent_state,
                decision="IGNORED_ALREADY_OPTED_OUT",
                language=lang,
                llm_called=False,
            )

        # 5) PRE-LLM opt-out detection (legal rule: zero LLM calls on STOP).
        if detect_opt_out(text):
            conv.agent_state = AgentState.OPTED_OUT.value
            conv.status = ConversationStatus.OPTED_OUT.value
            conv.last_intent = ConversationIntent.OPT_OUT.value
            conv.last_decision = "OPT_OUT"
            conv.resolved_outcome = "opt_out"
            conv.closed_at = datetime.now(UTC)
            conv.pending_action_type = None
            conv.pending_payload_json = None
            shipment.opted_out = True
            shipment.opted_out_at = datetime.now(UTC)
            shipment.current_status = ShipmentStatus.OPTED_OUT.value
            ndr_event.processing_status = NDRProcessingStatus.OPTED_OUT.value
            self._bump_version(conv)

            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                event_type="CUSTOMER_OPTED_OUT",
                actor=TimelineActor.CUSTOMER,
                summary="Detected STOP/opt-out before LLM call.",
                details={"conversation_id": str(conv.id)},
            )
            tms_action: TMSAction | None = None
            if self.action_service is not None:
                _dec, tms_action, _conf, _txt = self._execute_confirmed_action(
                    conv=conv,
                    shipment=shipment,
                    ndr_event=ndr_event,
                    action_type=TMSActionType.OPT_OUT.value,
                    payload={"reason": "CUSTOMER_REQUESTED_STOP"},
                    lang=lang,
                    reference_date=reference_date,
                )
            reply = templates.msg_opt_out(lang)
            self._persist_message(
                conversation=conv,
                shipment=shipment,
                direction=MessageDirection.OUTBOUND,
                sender_type=MessageSenderType.SYSTEM,
                raw_text=reply,
                language=lang,
                metadata={"decision": "OPT_OUT"},
            )
            self.session.commit()
            return TurnResult(
                conversation_id=conv.id,
                agent_state=conv.agent_state,
                decision="OPT_OUT",
                intent=ConversationIntent.OPT_OUT.value,
                language=lang,
                outbound_messages=[reply],
                tms_action_id=tms_action.id if tms_action else None,
                tms_action_state=tms_action.state if tms_action else None,
                action_confirmed=bool(tms_action and tms_action.state == TMSActionState.CONFIRMED.value),
                llm_called=False,
            )

        # 5b) Post-resolution follow-up guard: NEVER restart slot collection after RESOLVED/CLOSED.
        if conv.agent_state in (AgentState.RESOLVED.value, AgentState.CLOSED_POLITELY.value):
            fallback = (
                templates.msg_post_resolved_followup(shipment.awb, conv.resolved_outcome, lang)
                if conv.agent_state == AgentState.RESOLVED.value
                else templates.msg_close_politely(lang)
            )
            return self._finish_reply(
                conv=conv,
                shipment=shipment,
                ndr_event=ndr_event,
                decision="POST_RESOLVED_FOLLOWUP",
                intent=conv.last_intent or ConversationIntent.UNKNOWN.value,
                lang=lang,
                fallback=fallback,
                brand_tone=brand_tone,
                llm_called=False,
                allow_llm_phrasing=False,
            )

        # 6) Pre-LLM hard guardrails for prompt injection, abuse, and discount/refund demands.
        total_tokens = 0
        total_cost = Decimal("0.0000")
        if detect_prompt_injection(text):
            intent_str = ConversationIntent.PROMPT_INJECTION.value
            decision = "REDIRECT_PROMPT_INJECTION"
            fallback = templates.msg_redirect(lang)
            conv.agent_state = AgentState.COLLECTING_INFO.value
            conv.last_intent = intent_str
            conv.last_decision = decision
            self.timeline.record(
                shipment_id=shipment.id,
                ndr_event_id=ndr_event.id,
                event_type="PROMPT_INJECTION_BLOCKED",
                actor=TimelineActor.SYSTEM,
                summary="Blocked prompt injection attempt prior to LLM call.",
                details={"conversation_id": str(conv.id)},
            )
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision=decision,
                intent=intent_str, lang=lang, fallback=fallback, llm_called=False,
                allow_llm_phrasing=False,
            )

        if detect_abuse(text):
            conv.agent_state = AgentState.CLOSED_POLITELY.value
            conv.status = ConversationStatus.CLOSED.value
            conv.last_intent = ConversationIntent.ABUSE.value
            conv.last_decision = "CLOSE_POLITELY"
            conv.resolved_outcome = "close_politely"
            conv.closed_at = datetime.now(UTC)
            conv.pending_action_type = None
            conv.pending_payload_json = None
            fallback = templates.msg_close_politely(lang)
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="CLOSE_POLITELY",
                intent=ConversationIntent.ABUSE.value, lang=lang, fallback=fallback,
                llm_called=False, allow_llm_phrasing=False,
            )

        if detect_no_promise_demand(text):
            conv.last_intent = ConversationIntent.NO_PROMISE_DEMAND.value
            conv.last_decision = "NO_PROMISE"
            conv.agent_state = AgentState.COLLECTING_INFO.value
            fallback = templates.msg_no_promise(lang)
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="NO_PROMISE",
                intent=ConversationIntent.NO_PROMISE_DEMAND.value, lang=lang, fallback=fallback,
                llm_called=False, allow_llm_phrasing=False,
            )

        if detect_off_topic(text):
            conv.last_intent = ConversationIntent.OFF_TOPIC.value
            conv.last_decision = "REDIRECT"
            conv.agent_state = AgentState.COLLECTING_INFO.value
            fallback = templates.msg_redirect(lang)
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="REDIRECT",
                intent=ConversationIntent.OFF_TOPIC.value, lang=lang, fallback=fallback,
                llm_called=False, allow_llm_phrasing=False,
            )

        # 7) Call LLM provider on PII-REDACTED text only (wrapped with safe fallback — zero 500s).
        llm_input = IntentExtractionInput(
            redacted_text=redacted_text,
            reason_code=ndr_event.reason_code,
            language=lang,
            agent_state=conv.agent_state,
            pending_action_type=conv.pending_action_type,
            has_address_line=bool(addr.line1),
            has_landmark=bool(addr.landmark),
            pincode_candidate=addr.pincode,
            reference_date=ref_today.isoformat(),
            brand_tone=brand_tone,
            allowed_actions=tuple(brand_allowed_actions),
            allowed_languages=tuple(brand_allowed_langs),
        )
        try:
            extracted = self.llm.extract_intent(llm_input)
        except Exception as exc:
            from app.integrations.llm.mock_provider import MockLLMProvider

            logger.warning(
                "LLM extract_intent raised; using deterministic fallback",
                extra={"error_type": type(exc).__name__},
            )
            extracted = MockLLMProvider().extract_intent(llm_input)

        total_tokens += extracted.token_count
        total_cost += extracted.cost_inr
        conv.total_cost_inr = (conv.total_cost_inr or Decimal("0")) + extracted.cost_inr
        intent_str = extracted.intent
        conv.last_intent = intent_str

        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            event_type="INTENT_EXTRACTED",
            actor=TimelineActor.AI_AGENT,
            summary=f"Extracted intent {intent_str} via {extracted.provider_name}.",
            details={
                "conversation_id": str(conv.id),
                "intent": intent_str,
                "confidence": extracted.confidence,
                "provider": extracted.provider_name,
            },
        )

        # Re-check deterministic guards in case LLM surfaced a policy intent in paraphrase.
        if intent_str == ConversationIntent.OPT_OUT.value:
            return self.process_customer_message(conversation_id, "STOP", reference_date=reference_date)
        if intent_str == ConversationIntent.ABUSE.value:
            conv.agent_state = AgentState.CLOSED_POLITELY.value
            conv.status = ConversationStatus.CLOSED.value
            conv.resolved_outcome = "close_politely"
            conv.closed_at = datetime.now(UTC)
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="CLOSE_POLITELY",
                intent=intent_str, lang=lang, fallback=templates.msg_close_politely(lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )
        if intent_str == ConversationIntent.NO_PROMISE_DEMAND.value:
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="NO_PROMISE",
                intent=intent_str, lang=lang, fallback=templates.msg_no_promise(lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )
        if intent_str in (ConversationIntent.OFF_TOPIC.value, ConversationIntent.PROMPT_INJECTION.value):
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event, decision="REDIRECT",
                intent=intent_str, lang=lang, fallback=templates.msg_redirect(lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )

        # 8) Explicit confirmation gate for pending action.
        if conv.agent_state == AgentState.AWAITING_CONFIRMATION.value and conv.pending_action_type:
            if intent_str == ConversationIntent.CONFIRM.value:
                pending_type = conv.pending_action_type
                pending_payload = dict(conv.pending_payload_json or {})
                self.timeline.record(
                    shipment_id=shipment.id,
                    ndr_event_id=ndr_event.id,
                    event_type="CUSTOMER_CONFIRMATION_RECEIVED",
                    actor=TimelineActor.CUSTOMER,
                    summary=f"Customer confirmed pending {pending_type} action.",
                    details={"conversation_id": str(conv.id), "action_type": pending_type},
                )
                decision, tms_action, confirmed, fallback = self._execute_confirmed_action(
                    conv=conv,
                    shipment=shipment,
                    ndr_event=ndr_event,
                    action_type=pending_type,
                    payload=pending_payload,
                    lang=lang,
                    reference_date=reference_date,
                )
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event, decision=decision,
                    intent=intent_str, lang=lang, fallback=fallback,
                    tms_action=tms_action, action_confirmed=confirmed,
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                )
            if intent_str == ConversationIntent.REJECT.value:
                conv.agent_state = AgentState.COLLECTING_INFO.value
                conv.pending_action_type = None
                conv.pending_payload_json = None
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event, decision="CONFIRMATION_REJECTED",
                    intent=intent_str, lang=lang, fallback=templates.msg_reask_slot(lang),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                )

        # 9) Reason/intent-specific state transitions & validation.
        pending_payload = dict(conv.pending_payload_json or {})
        in_address_flow = (
            intent_str == ConversationIntent.ADDRESS_UPDATE.value
            or conv.pending_action_type == TMSActionType.ADDRESS_UPDATE.value
            or (ndr_event.reason_code == "ADDRESS_ISSUE" and (addr.line1 or addr.pincode or addr.landmark))
        )

        if in_address_flow:
            if not self._action_allowed(TMSActionType.ADDRESS_UPDATE.value, brand):
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision="ACTION_NOT_ALLOWED_BY_BRAND", intent=intent_str, lang=lang,
                    fallback=templates.msg_action_not_allowed(
                        TMSActionType.ADDRESS_UPDATE.value, brand_allowed_actions, lang
                    ),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                    allow_llm_phrasing=False,
                )
            merged_line1 = addr.line1 or pending_payload.get("line1")
            merged_landmark = addr.landmark or pending_payload.get("landmark")
            merged_pin = addr.pincode or pending_payload.get("pincode")
            conv.pending_action_type = TMSActionType.ADDRESS_UPDATE.value
            conv.pending_payload_json = {
                k: v for k, v in {
                    "line1": merged_line1,
                    "landmark": merged_landmark,
                    "pincode": merged_pin,
                }.items() if v
            }

            if merged_pin:
                if not _PINCODE_RE.fullmatch(merged_pin):
                    conv.agent_state = AgentState.COLLECTING_INFO.value
                    conv.validation_errors_json = [f"INVALID_PINCODE_FORMAT:{merged_pin}"]
                    # Clear invalid pincode so next turn replaces it cleanly.
                    conv.pending_payload_json.pop("pincode", None)
                    self.timeline.record(
                        shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                        event_type="VALIDATION_FAILED", actor=TimelineActor.SYSTEM,
                        summary=f"Rejected invalid pincode format '{merged_pin}'.",
                        details={"pincode": merged_pin, "reason": "INVALID_PINCODE_FORMAT"},
                    )
                    return self._finish_reply(
                        conv=conv, shipment=shipment, ndr_event=ndr_event,
                        decision="REJECTED_INVALID_PINCODE", intent=intent_str, lang=lang,
                        fallback=templates.msg_invalid_pincode(merged_pin, lang),
                        token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                        allow_llm_phrasing=False,
                    )
                if self.pincode_checker is not None:
                    serviceable, _city, reason = self.pincode_checker(merged_pin)
                    if not serviceable:
                        conv.agent_state = AgentState.COLLECTING_INFO.value
                        conv.validation_errors_json = [f"{reason or 'UNSERVICEABLE'}:{merged_pin}"]
                        conv.pending_payload_json.pop("pincode", None)
                        self.timeline.record(
                            shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                            event_type="VALIDATION_FAILED", actor=TimelineActor.SYSTEM,
                            summary=f"Rejected unserviceable pincode '{merged_pin}' ({reason}).",
                            details={"pincode": merged_pin, "reason": reason},
                        )
                        return self._finish_reply(
                            conv=conv, shipment=shipment, ndr_event=ndr_event,
                            decision="REJECTED_UNSERVICEABLE_PINCODE", intent=intent_str, lang=lang,
                            fallback=templates.msg_invalid_pincode(merged_pin, lang),
                            token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                            allow_llm_phrasing=False,
                        )

            missing: list[str] = []
            if not merged_line1:
                missing.append("house/flat number & street")
            if not merged_landmark:
                missing.append("landmark")
            if not merged_pin:
                missing.append("6-digit pincode")
            if missing:
                conv.agent_state = AgentState.COLLECTING_INFO.value
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision="COLLECTING_ADDRESS_FIELDS", intent=intent_str, lang=lang,
                    fallback=templates.msg_missing_address_fields(missing, lang),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                )

            conv.validation_errors_json = []
            conv.agent_state = AgentState.AWAITING_CONFIRMATION.value
            self.timeline.record(
                shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                event_type="VALIDATION_COMPLETED", actor=TimelineActor.SYSTEM,
                summary=f"Validated address update fields (pincode={merged_pin}).",
                details={"pincode": merged_pin, "action_type": "ADDRESS_UPDATE"},
            )
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event,
                decision="AWAITING_CONFIRMATION_ADDRESS_UPDATE", intent=intent_str, lang=lang,
                fallback=templates.msg_confirm_address(merged_line1, merged_landmark, merged_pin, lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )

        if intent_str == ConversationIntent.PREPAID.value or extracted.wants_prepaid:
            if not self._action_allowed(TMSActionType.PREPAID_LINK.value, brand):
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision="PREPAID_NOT_SUPPORTED", intent=intent_str, lang=lang,
                    fallback=templates.msg_prepaid_not_supported(lang),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                )
            conv.pending_action_type = TMSActionType.PREPAID_LINK.value
            conv.pending_payload_json = {"send_sms": True}
            conv.agent_state = AgentState.AWAITING_CONFIRMATION.value
            self.timeline.record(
                shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                event_type="VALIDATION_COMPLETED", actor=TimelineActor.SYSTEM,
                summary="Validated prepaid link request; awaiting confirmation.",
                details={"action_type": "PREPAID_LINK"},
            )
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event,
                decision="AWAITING_CONFIRMATION_PREPAID", intent=intent_str, lang=lang,
                fallback=templates.msg_confirm_prepaid(lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )

        if intent_str == ConversationIntent.RTO.value or extracted.wants_rto:
            if not self._action_allowed(TMSActionType.MARK_RTO.value, brand):
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision="ACTION_NOT_ALLOWED_BY_BRAND", intent=intent_str, lang=lang,
                    fallback=templates.msg_action_not_allowed(
                        TMSActionType.MARK_RTO.value, brand_allowed_actions, lang
                    ),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                    allow_llm_phrasing=False,
                )
            conv.pending_action_type = TMSActionType.MARK_RTO.value
            conv.pending_payload_json = {"reason": "CUSTOMER_REFUSED"}
            conv.agent_state = AgentState.AWAITING_CONFIRMATION.value
            self.timeline.record(
                shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                event_type="VALIDATION_COMPLETED", actor=TimelineActor.SYSTEM,
                summary="Prepared RTO request; awaiting explicit confirmation.",
                details={"action_type": "MARK_RTO"},
            )
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event,
                decision="AWAITING_CONFIRMATION_RTO", intent=intent_str, lang=lang,
                fallback=templates.msg_confirm_rto(lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )

        # Reattempt flow (default for CUSTOMER_NOT_REACHABLE / FUTURE_DELIVERY_REQUESTED).
        day_offset, slot, mentions_sunday = extract_schedule_fields(text, reference_date=ref_today)
        if extracted.delivery_date:
            try:
                parsed_d = date.fromisoformat(extracted.delivery_date[:10])
                day_offset = (parsed_d - ref_today).days
                if parsed_d.weekday() == SUNDAY_WEEKDAY:
                    mentions_sunday = True
            except ValueError:
                pass
        elif extracted.day_offset is not None:
            day_offset = extracted.day_offset
        if extracted.metadata.get("mentions_sunday"):
            mentions_sunday = True
        slot = extracted.slot or slot
        if day_offset is not None or slot is not None or mentions_sunday:
            if not self._action_allowed(TMSActionType.REATTEMPT.value, brand):
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision="ACTION_NOT_ALLOWED_BY_BRAND", intent=intent_str, lang=lang,
                    fallback=templates.msg_action_not_allowed(
                        TMSActionType.REATTEMPT.value, brand_allowed_actions, lang
                    ),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                    allow_llm_phrasing=False,
                )
            ok, payload, err_code, next_date = self._validate_and_prepare_reattempt(
                conv=conv,
                shipment=shipment,
                ndr_event=ndr_event,
                day_offset=day_offset if day_offset is not None else pending_payload.get("day_offset"),
                slot=slot or pending_payload.get("slot"),
                mentions_sunday=mentions_sunday,
                reference_date=ref_today,
            )
            if not ok:
                conv.agent_state = AgentState.COLLECTING_INFO.value
                conv.validation_errors_json = [err_code or "INVALID_SCHEDULE"]
                self.timeline.record(
                    shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                    event_type="VALIDATION_FAILED", actor=TimelineActor.SYSTEM,
                    summary=f"Rejected reattempt schedule ({err_code}).",
                    details={"error_code": err_code, "next_available_date": next_date},
                )
                return self._finish_reply(
                    conv=conv, shipment=shipment, ndr_event=ndr_event,
                    decision=f"REJECTED_SCHEDULE_{err_code}", intent=intent_str, lang=lang,
                    fallback=templates.msg_invalid_schedule(err_code or "", next_date, lang),
                    token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                    allow_llm_phrasing=False,
                )
            assert payload is not None
            conv.pending_action_type = TMSActionType.REATTEMPT.value
            conv.pending_payload_json = payload
            conv.validation_errors_json = []
            conv.agent_state = AgentState.AWAITING_CONFIRMATION.value
            self.timeline.record(
                shipment_id=shipment.id, ndr_event_id=ndr_event.id,
                event_type="VALIDATION_COMPLETED", actor=TimelineActor.SYSTEM,
                summary=f"Validated reattempt schedule ({payload['delivery_date']}, {payload['slot']}).",
                details={"delivery_date": payload["delivery_date"], "slot": payload["slot"]},
            )
            return self._finish_reply(
                conv=conv, shipment=shipment, ndr_event=ndr_event,
                decision="AWAITING_CONFIRMATION_REATTEMPT", intent=intent_str, lang=lang,
                fallback=templates.msg_confirm_reattempt(payload["delivery_date"], payload["slot"], lang),
                token_count=total_tokens, cost_inr=total_cost, llm_called=True,
                allow_llm_phrasing=False,
            )

        # Fallback: ask customer to clarify delivery preference.
        conv.agent_state = AgentState.COLLECTING_INFO.value
        return self._finish_reply(
            conv=conv, shipment=shipment, ndr_event=ndr_event,
            decision="ASK_CLARIFICATION", intent=intent_str, lang=lang,
            fallback=templates.msg_reask_slot(lang),
            token_count=total_tokens, cost_inr=total_cost, llm_called=True,
        )

    def _finish_reply(
        self,
        *,
        conv: Conversation,
        shipment: Shipment,
        ndr_event: NDREvent,
        decision: str,
        intent: str,
        lang: str,
        fallback: str,
        tms_action: TMSAction | None = None,
        action_confirmed: bool = False,
        token_count: int = 0,
        cost_inr: Decimal = Decimal("0.0000"),
        llm_called: bool = False,
        allow_llm_phrasing: bool = True,
        brand_tone: str | None = None,
    ) -> TurnResult:
        eff_tone = brand_tone or getattr(shipment.brand, "tone", "polite")
        text, gen_tokens, gen_cost, violations, used_gen = self._render_reply(
            decision=decision,
            language=lang,
            reason_code=ndr_event.reason_code,
            fallback_text=fallback,
            brand_tone=eff_tone,
            action_confirmed=action_confirmed,
            allow_llm_phrasing=allow_llm_phrasing,
        )
        total_tokens = token_count + gen_tokens
        total_cost = cost_inr + gen_cost
        conv.last_decision = decision
        self._bump_version(conv)
        self._persist_message(
            conversation=conv,
            shipment=shipment,
            direction=MessageDirection.OUTBOUND,
            sender_type=MessageSenderType.AI_AGENT,
            raw_text=text,
            language=lang,
            token_count=total_tokens,
            cost_inr=total_cost,
            metadata={
                "decision": decision,
                "intent": intent,
                "policy_violations_blocked": violations,
            },
        )
        self.session.commit()
        return TurnResult(
            conversation_id=conv.id,
            agent_state=conv.agent_state,
            decision=decision,
            intent=intent,
            language=lang,
            outbound_messages=[text],
            tms_action_id=tms_action.id if tms_action else None,
            tms_action_state=tms_action.state if tms_action else None,
            action_confirmed=action_confirmed,
            cost_inr=total_cost,
            token_count=total_tokens,
            policy_violations_blocked=violations,
            llm_called=llm_called or used_gen,
        )
