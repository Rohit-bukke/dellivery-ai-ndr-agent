"""Tests for lost response / timeout after successful remote write."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import AmbiguousActionStateError
from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent
from app.models.enums import TMSActionState
from app.services.tms_action_service import TMSActionService
from tests.conftest import MONDAY_REF, TEST_API_KEY


def test_lost_response_after_successful_write_marks_unknown_no_blind_retry(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_http,
    mock_tms_app,
) -> None:
    mock_tms_http.post("/mock/v1/_admin/faults", json={"drop_next_n_after_write": 1})
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None

    service = TMSActionService(seeded_db, tms_client)
    action = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="morning",
        reference_date=MONDAY_REF,
    )
    # Write actually committed remotely, yet response was lost (504).
    assert action.state == TMSActionState.UNKNOWN.value
    assert action.last_http_status == 504
    assert mock_tms_app.state.store.mutation_write_count == 1
    assert mock_tms_app.state.store.dropped_response_count == 1
    # Zero blind retries occurred!
    assert action.attempt_count == 1

    # Attempting to call again MUST be blocked until reconciled.
    with pytest.raises(AmbiguousActionStateError):
        service.schedule_reattempt(
            ndr_id=ndr.ndr_id,
            delivery_date=MONDAY_REF + timedelta(days=1),
            slot="morning",
            reference_date=MONDAY_REF,
        )
    assert mock_tms_app.state.store.mutation_write_count == 1


def test_read_timeout_during_mutation_is_marked_unknown(seeded_db: Session) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    call_count = [0]

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        call_count[0] += 1
        raise httpx.ReadTimeout("simulated read timeout after write")

    transport = httpx.MockTransport(timeout_handler)
    with httpx.Client(transport=transport, base_url="http://mock") as http:
        client = MockTMSClient(
            base_url="http://mock",
            api_key=TEST_API_KEY,
            http_client=http,
            sleeper=lambda _s: None,
        )
        service = TMSActionService(seeded_db, client)
        action = service.schedule_reattempt(
            ndr_id=ndr.ndr_id,
            delivery_date=MONDAY_REF + timedelta(days=1),
            slot="evening",
            reference_date=MONDAY_REF,
        )
    assert action.state == TMSActionState.UNKNOWN.value
    # ReadTimeout on mutation MUST NOT retry blindly.
    assert call_count[0] == 1
