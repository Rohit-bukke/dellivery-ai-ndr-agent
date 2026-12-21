"""Tests for bounded exponential backoff retries on HTTP 500s and non-retryable 4xx."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.integrations.tms.mock_client import MockTMSClient
from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy
from app.models import NDREvent
from app.models.enums import TMSActionState
from app.services.tms_action_service import TMSActionService
from tests.conftest import MONDAY_REF, TEST_API_KEY


def test_retry_recovers_from_transient_500s_with_backoff(
    mock_tms_http,
    mock_tms_app,
) -> None:
    sleeps: list[float] = []
    mock_tms_http.post("/mock/v1/_admin/faults", json={"fail_next_n_500": 2})

    client = MockTMSClient(
        base_url="http://testserver",
        api_key=TEST_API_KEY,
        http_client=mock_tms_http,
        rate_limiter=TokenBucketRateLimiter(rate_per_minute=1000, capacity=1000),
        retry_policy=RetryPolicy(
            max_retries=3,
            base_delay_seconds=0.5,
            max_delay_seconds=8.0,
            jitter_ratio=0.0,
        ),
        sleeper=sleeps.append,
    )
    page = client.fetch_ndr_page(page=1, page_size=5)
    assert len(page.items) == 5
    # Exponential backoff: 0.5s then 1.0s
    assert sleeps == [0.5, 1.0]
    assert mock_tms_app.state.store.injected_500_count == 2


def test_exhausted_500_retries_mark_action_failed(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_http,
    mock_tms_app,
) -> None:
    mock_tms_http.post("/mock/v1/_admin/faults", json={"fail_next_n_500": 10})
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None

    service = TMSActionService(seeded_db, tms_client)
    action = service.schedule_reattempt(
        ndr_id=ndr.ndr_id,
        delivery_date=MONDAY_REF + timedelta(days=1),
        slot="morning",
        reference_date=MONDAY_REF,
    )
    assert action.state == TMSActionState.FAILED.value
    assert action.last_http_status == 500
    # 1 initial attempt + 3 retries = 4 injected 500s
    assert mock_tms_app.state.store.injected_500_count == 4
    assert mock_tms_app.state.store.mutation_write_count == 0
