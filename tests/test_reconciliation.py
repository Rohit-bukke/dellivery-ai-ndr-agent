"""Tests for reconciling UNKNOWN actions before retrying."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent, Shipment, TMSAction
from app.models.enums import ShipmentStatus, TMSActionState, TMSActionType
from app.services.tms_action_service import TMSActionService
from tests.conftest import MONDAY_REF


def test_reconcile_unknown_found_remotely_transitions_to_confirmed_without_second_write(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_http,
    mock_tms_app,
) -> None:
    mock_tms_http.post("/mock/v1/_admin/faults", json={"drop_next_n_after_write": 1})
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None

    service = TMSActionService(seeded_db, tms_client)
    unknown = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="afternoon",
        reference_date=MONDAY_REF,
    )
    assert unknown.state == TMSActionState.UNKNOWN.value
    assert mock_tms_app.state.store.mutation_write_count == 1

    reconciled = service.reconcile_action(unknown.id)
    assert reconciled.state == TMSActionState.CONFIRMED.value
    assert reconciled.external_action_id is not None
    assert reconciled.reconciled_at is not None
    # Still only 1 remote mutation — no duplicate courier run!
    assert mock_tms_app.state.store.mutation_write_count == 1

    shipment = seeded_db.get(Shipment, ndr.shipment_id)
    assert shipment is not None
    assert shipment.current_status == ShipmentStatus.REATTEMPT_SCHEDULED.value


def test_reconcile_unknown_absent_remotely_enables_safe_retry(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    service = TMSActionService(seeded_db, tms_client)

    # Simulate an UNKNOWN action whose write never reached the TMS.
    target_date = MONDAY_REF + timedelta(days=2)
    payload = {"delivery_date": target_date.isoformat(), "slot": "morning"}
    action = TMSAction(
        shipment_id=ndr.shipment_id,
        ndr_event_id=ndr.id,
        action_type=TMSActionType.REATTEMPT.value,
        state=TMSActionState.UNKNOWN.value,
        idempotency_key="idem_absent_reconcile_01",
        payload_hash="not_checked_until_retry",
        request_payload_redacted=payload,
        attempt_count=1,
    )
    seeded_db.add(action)
    seeded_db.commit()

    # Reconcile confirms it does not exist remotely -> transitions UNKNOWN -> FAILED.
    reconciled = service.reconcile_action(action.id)
    assert reconciled.state == TMSActionState.FAILED.value
    assert reconciled.error_code == "RECONCILED_NOT_FOUND"
    assert reconciled.reconciled_at is not None

    # Controlled retry now succeeds with a valid action.
    from app.security.hashing import compute_payload_hash

    reconciled.payload_hash = compute_payload_hash(
        {"ndr_id": ndr.ndr_id, "action_type": "REATTEMPT", "payload": payload}
    )
    seeded_db.commit()

    retried = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=target_date,
        slot="morning",
        idempotency_key="idem_absent_reconcile_01",
        reference_date=MONDAY_REF,
    )
    assert retried.state == TMSActionState.CONFIRMED.value
    assert mock_tms_app.state.store.mutation_write_count == 1
