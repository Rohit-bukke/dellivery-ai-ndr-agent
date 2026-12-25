"""Tests for LiveTMSClient contract, retries, reconciliation, and eval-hook integration."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import TMSAmbiguousOutcomeError, TMSClientError
from app.integrations.tms.live_client import LiveTMSClient
from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy
from app.main import create_app


def _make_live_client(handler) -> LiveTMSClient:
    return LiveTMSClient(
        base_url="https://sandbox.example",
        api_key="live-test-key",
        http_client=httpx.Client(
            base_url="https://sandbox.example",
            transport=httpx.MockTransport(handler),
        ),
        rate_limiter=TokenBucketRateLimiter(rate_per_minute=1000, capacity=1000),
        retry_policy=RetryPolicy(
            max_retries=2,
            base_delay_seconds=0.0,
            max_delay_seconds=0.0,
            jitter_ratio=0.0,
        ),
        sleeper=lambda _s: None,
    )


def test_live_client_pagination_bearer_auth_and_retries() -> None:
    calls: list[tuple[str, str, str | None]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url), req.headers.get("Authorization")))
        if len(calls) == 1:
            return httpx.Response(500, json={"error": {"code": "FLAKY", "message": "boom"}})
        if len(calls) == 2:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": "RATE_LIMIT"}})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "ndr_id": "NDRL1",
                        "awb": "DLVL1",
                        "brand": "Wakefit",
                        "reason_code": "FUTURE_DELIVERY_REQUESTED",
                        "courier_remark": "Later",
                        "attempt_no": 1,
                        "attempted_at": "2026-12-25T06:00:00Z",
                        "payment_mode": "COD",
                        "cod_amount": 399,
                        "customer": {"name": "A", "phone": "9000000001", "preferred_language": "en"},
                        "address": {"line1": "10 Road", "city": "Mumbai", "pincode": "400013"},
                        "items": [],
                    }
                ],
                "page": 1,
                "per_page": 50,
                "total": 1,
                "next_page": None,
            },
        )

    client = _make_live_client(handler)
    page = client.fetch_ndr_page(page=1, page_size=50)
    assert len(calls) == 3
    assert all(auth == "Bearer live-test-key" for _, _, auth in calls)
    assert page.has_more is False
    assert page.items[0].awb == "DLVL1"


def test_live_client_lost_write_triggers_ambiguous_and_reconciles_via_shipment() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path == "/v1/shipments/DLVL1/reattempt":
            assert req.headers.get("Idempotency-Key") == "idem-123"
            raise httpx.ReadTimeout("simulated lost response after write")
        if req.method == "GET" and req.url.path == "/v1/shipments/DLVL1":
            return httpx.Response(
                200,
                json={
                    "awb": "DLVL1",
                    "status": "REATTEMPT_SCHEDULED",
                    "next_attempt": {"date": "2026-12-26", "slot": "morning"},
                    "timeline": [{"at": "2026-12-25T06:00:00Z", "event": "REATTEMPT_SCHEDULED", "detail": "ok"}],
                },
            )
        return httpx.Response(404)

    client = _make_live_client(handler)
    client.register_ndr_awb("NDRL1", "DLVL1")
    with pytest.raises(TMSAmbiguousOutcomeError):
        client.schedule_reattempt(
            ndr_id="NDRL1",
            delivery_date=date(2026, 12, 26),
            slot="morning",
            idempotency_key="idem-123",
        )

    rec = client.reconcile_action_from_shipment(
        awb="DLVL1",
        action_type="REATTEMPT",
        payload={"delivery_date": "2026-12-26", "slot": "morning"},
    )
    assert rec.found is True
    assert rec.status == "CONFIRMED"


def test_live_client_pincode_and_422_error_mapping() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/pincodes/560038":
            return httpx.Response(200, json={"pincode": "560038", "valid": True, "serviceable": True})
        if req.url.path == "/v1/pincodes/411001":
            return httpx.Response(200, json={"pincode": "411001", "valid": True, "serviceable": False})
        if req.url.path == "/v1/shipments/DLVL1/rto":
            return httpx.Response(422, json={"error": {"code": "INVALID", "message": "bad payload"}})
        return httpx.Response(404)

    client = _make_live_client(handler)
    client.register_ndr_awb("NDRL1", "DLVL1")
    assert client.check_pincode("560038").serviceable is True
    bad = client.check_pincode("411001")
    assert bad.serviceable is False
    assert bad.reason == "NOT_SERVICEABLE"

    with pytest.raises(TMSClientError) as exc_info:
        client.mark_rto(ndr_id="NDRL1", reason="CUSTOMER_REFUSED", idempotency_key="k1")
    assert exc_info.value.retryable is False
    assert exc_info.value.http_status == 422


def test_eval_routes_use_direct_awb_lookup_on_live_mode(db_session: Session, monkeypatch) -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.path}?{req.url.query.decode()}")
        if req.url.path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": "NDR_DIR_1",
                            "awb": "DLV_DIR_1",
                            "brand": "Wakefit",
                            "reason_code": "FUTURE_DELIVERY_REQUESTED",
                            "courier_remark": "Later",
                            "attempt_no": 1,
                            "attempted_at": "2026-12-25T06:00:00Z",
                            "payment_mode": "COD",
                            "cod_amount": 399,
                            "customer": {"name": "Direct User", "phone": "9000000001", "preferred_language": "en"},
                            "address": {"line1": "10 Road", "city": "Mumbai", "pincode": "400013"},
                            "items": [],
                        }
                    ],
                    "page": 1,
                    "per_page": 1,
                    "total": 1,
                    "next_page": None,
                },
            )
        if req.method == "POST" and req.url.path == "/v1/shipments/DLV_DIR_1/payment-mode":
            return httpx.Response(
                200,
                json={"awb": "DLV_DIR_1", "status": "NDR", "payment_mode": "PREPAID_PENDING", "payment_link": "https://pay.dellivery.example/DLV_DIR_1"},
            )
        return httpx.Response(404)

    settings = Settings(
        app_env="test",
        tms_mode="live",
        tms_base_url="https://sandbox.example",
        llm_provider="mock",
        enable_eval_endpoints=True,
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    from app.api import eval_routes

    monkeypatch.setattr(eval_routes, "build_tms_client_for_key", lambda _s, _k: _make_live_client(handler))

    with TestClient(app) as tc:
        r1 = tc.post("/api/eval/conversations", json={"awb": "DLV_DIR_1", "tms_api_key": "live-test-key"})
        assert r1.status_code == 200
        cid = r1.json()["conversation_id"]
        assert any("awb=DLV_DIR_1" in c for c in calls)

        r2 = tc.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Send online UPI link"})
        assert r2.status_code == 200
        r3 = tc.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes, confirm"})
        assert r3.status_code == 200
        assert "confirmed" in r3.json()["messages"][0]["text"].lower()
        assert any("POST /v1/shipments/DLV_DIR_1/payment-mode" in c for c in calls)
