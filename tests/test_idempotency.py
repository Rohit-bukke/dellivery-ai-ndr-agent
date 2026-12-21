"""Tests for Idempotency-Key persistence, replay deduplication, and double-booking prevention."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import DuplicateActionError
from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent, TMSAction
from app.models.enums import TMSActionState
from app.services.tms_action_service import TMSActionService
from tests.conftest import MONDAY_REF, TEST_API_KEY


def test_idempotency_key_persisted_before_remote_write(
    seeded_db: Session,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    observed_states: list[str] = []

    class ObservingTMSClient:
        def schedule_reattempt(self, *, ndr_id, delivery_date, slot, idempotency_key, notes=None):
            # Confirm row is already durably committed in DB as PENDING BEFORE HTTP call.
            fresh = seeded_db.query(TMSAction).filter_by(idempotency_key=idempotency_key).one()
            observed_states.append(fresh.state)
            from app.integrations.tms.contracts import ExternalActionResult

            return ExternalActionResult(
                external_action_id="obs_1",
                ndr_id=ndr_id,
                action_type="REATTEMPT",
                idempotency_key=idempotency_key,
                status="CONFIRMED",
                http_status=200,
                attempts=1,
            )

    service = TMSActionService(seeded_db, ObservingTMSClient())  # type: ignore[arg-type]
    action = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="morning",
        reference_date=MONDAY_REF,
    )
    assert observed_states == [TMSActionState.PENDING.value]
    assert action.state == TMSActionState.CONFIRMED.value


def test_mock_tms_requires_and_deduplicates_idempotency_key(mock_tms_http, mock_tms_app) -> None:
    ndr_id = mock_tms_app.state.store.events[0].ndr_id
    body = {"delivery_date": (MONDAY_REF + timedelta(days=1)).isoformat(), "slot": "afternoon"}

    # Missing Idempotency-Key rejected
    missing = mock_tms_http.post(
        f"/mock/v1/ndr-events/{ndr_id}/reattempt",
        json=body,
        headers={"X-API-Key": TEST_API_KEY},
    )
    assert missing.status_code == 400

    # First write succeeds
    headers = {"X-API-Key": TEST_API_KEY, "Idempotency-Key": "idem_test_replay"}
    first = mock_tms_http.post(
        f"/mock/v1/ndr-events/{ndr_id}/reattempt",
        json=body,
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["replayed"] is False

    # Replay returns same action without incrementing mutation count
    second = mock_tms_http.post(
        f"/mock/v1/ndr-events/{ndr_id}/reattempt",
        json=body,
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["replayed"] is True
    assert second.json()["action_id"] == first.json()["action_id"]
    assert mock_tms_app.state.store.mutation_write_count == 1
    assert mock_tms_app.state.store.replayed_write_count == 1

    # Reusing key with DIFFERENT payload -> 409
    bad_reuse = mock_tms_http.post(
        f"/mock/v1/ndr-events/{ndr_id}/reattempt",
        json={"delivery_date": (MONDAY_REF + timedelta(days=2)).isoformat(), "slot": "evening"},
        headers=headers,
    )
    assert bad_reuse.status_code == 409

    # Different key on same NDR for second active re-attempt -> 409 double-booking blocked
    dup_reattempt = mock_tms_http.post(
        f"/mock/v1/ndr-events/{ndr_id}/reattempt",
        json={"delivery_date": (MONDAY_REF + timedelta(days=2)).isoformat(), "slot": "evening"},
        headers={"X-API-Key": TEST_API_KEY, "Idempotency-Key": "idem_second_key"},
    )
    assert dup_reattempt.status_code == 409


def test_service_prevents_duplicate_reattempt(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    service = TMSActionService(seeded_db, tms_client)

    first = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="morning",
        reference_date=MONDAY_REF,
    )
    # Identical retry returns existing confirmed action without hitting TMS twice
    same = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="morning",
        reference_date=MONDAY_REF,
    )
    assert same.id == first.id
    assert mock_tms_app.state.store.mutation_write_count == 1

    # Different slot on same shipment blocked locally
    with pytest.raises(DuplicateActionError):
        service.schedule_reattempt(
            ndr_id=ndr.ndr_id,
            delivery_date=MONDAY_REF + timedelta(days=2),
            slot="evening",
            reference_date=MONDAY_REF,
        )
