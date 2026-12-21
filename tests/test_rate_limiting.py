"""Tests for outbound token-bucket rate limiter and Mock TMS 30 req/min 429 enforcement."""

from __future__ import annotations

from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from tests.conftest import TEST_API_KEY


def test_token_bucket_waits_when_exhausted() -> None:
    fake_now = [0.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return fake_now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        fake_now[0] += seconds

    limiter = TokenBucketRateLimiter(
        rate_per_minute=30,
        capacity=2,
        clock=fake_clock,
        sleeper=fake_sleep,
    )
    assert limiter.acquire() == 0.0
    assert limiter.acquire() == 0.0
    # Third call must wait 2.0s (30 req/min = 0.5 token/s)
    waited = limiter.acquire()
    assert abs(waited - 2.0) < 1e-6
    assert len(sleeps) == 1


def test_mock_tms_enforces_thirty_per_minute(mock_tms_http) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    statuses = [
        mock_tms_http.get("/mock/v1/pincodes/560038", headers=headers).status_code
        for _ in range(30)
    ]
    assert all(code == 200 for code in statuses)

    blocked = mock_tms_http.get("/mock/v1/pincodes/560038", headers=headers)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
