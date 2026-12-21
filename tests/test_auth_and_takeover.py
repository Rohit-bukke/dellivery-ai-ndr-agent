"""Tests for RBAC authentication, PII access auditing, secret non-exposure, and persistent human takeover."""

from __future__ import annotations

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_tms_client
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.tms.mock_client import MockTMSClient
from app.main import create_app
from app.models import NDREvent, OpsUser
from app.security.auth import hash_password
from tests.conftest import TEST_API_KEY


def _make_app_and_users(db_session: Session, tms_client: MockTMSClient) -> tuple[TestClient, Settings]:
    settings = Settings(
        app_env="test",
        tms_mode="mock",
        tms_api_key=TEST_API_KEY,
        gemini_api_key="test-gemini-sentinel-do-not-leak",
        app_secret_key="test-secret-sentinel-min-32-chars-ok!",
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_tms() -> Generator[MockTMSClient, None, None]:
        yield tms_client

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_tms_client] = _override_tms
    app.dependency_overrides[get_settings] = lambda: settings

    for email, role in (
        ("viewer@test.local", "VIEWER"),
        ("operator@test.local", "OPERATOR"),
        ("admin2@test.local", "ADMIN"),
    ):
        db_session.add(
            OpsUser(
                email=email,
                full_name=f"Test {role}",
                role=role,
                password_hash=hash_password("pw-test-123"),
                is_active=True,
            )
        )
    db_session.commit()
    return TestClient(app), settings


def _login(client: TestClient, email: str, password: str = "pw-test-123") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_rbac_auth_pii_audit_and_secret_non_exposure(
    seeded_db: Session,
    tms_client: MockTMSClient,
) -> None:
    client, _settings = _make_app_and_users(seeded_db, tms_client)
    with client:
        # Unauthenticated rejected with 401
        assert client.get("/api/v1/metrics/overview").status_code == 401
        assert client.get("/api/v1/queue").status_code == 401
        assert (
            client.post("/api/v1/auth/login", json={"email": "viewer@test.local", "password": "wrong"})
            .status_code
            == 401
        )

        viewer_h = _login(client, "viewer@test.local")
        op_h = _login(client, "operator@test.local")
        admin_h = _login(client, "admin2@test.local")

        # VIEWER can read metrics and queue, cannot mutate or sync
        metrics_resp = client.get("/api/v1/metrics/overview", headers=viewer_h)
        assert metrics_resp.status_code == 200
        # Secrets must NEVER appear in API responses
        raw_json = metrics_resp.text
        assert TEST_API_KEY not in raw_json
        assert "test-gemini-sentinel-do-not-leak" not in raw_json
        assert "test-secret-sentinel-min-32-chars-ok!" not in raw_json

        assert client.post("/api/v1/ndr-events/sync", json={}, headers=viewer_h).status_code == 403

        # PII reveal blocked for VIEWER and OPERATOR, allowed + audited for ADMIN
        awb = client.get("/api/v1/queue?limit=1", headers=viewer_h).json()["items"][0]["awb"]
        assert (
            client.get(f"/api/v1/shipments/{awb}/detail?reveal_pii=true", headers=viewer_h).status_code
            == 403
        )
        assert (
            client.get(f"/api/v1/shipments/{awb}/detail?reveal_pii=true", headers=op_h).status_code
            == 403
        )
        admin_detail = client.get(
            f"/api/v1/shipments/{awb}/detail?reveal_pii=true", headers=admin_h
        )
        assert admin_detail.status_code == 200
        assert admin_detail.json()["pii_revealed"] is True
        assert admin_detail.json()["customer_pii"]["customer_phone"]
        assert any(e["event_type"] == "PII_VIEWED" for e in admin_detail.json()["timeline"])


def test_persistent_human_takeover_pauses_ai_and_distinguishes_messages(
    seeded_db: Session,
    tms_client: MockTMSClient,
) -> None:
    client, _settings = _make_app_and_users(seeded_db, tms_client)
    with client:
        op_h = _login(client, "operator@test.local")
        ndr_id = seeded_db.query(NDREvent).first().ndr_id

        started = client.post("/api/v1/conversations/start", json={"ndr_id": ndr_id}, headers=op_h)
        assert started.status_code == 201
        conv_id = started.json()["conversation_id"]

        # Human reply blocked BEFORE takeover
        pre = client.post(
            f"/api/v1/conversations/{conv_id}/human-reply",
            json={"text": "Hi, agent here"},
            headers=op_h,
        )
        assert pre.status_code == 409

        # Take over conversation -> persisted with operator email & timestamp
        to_resp = client.post(f"/api/v1/conversations/{conv_id}/takeover", json={}, headers=op_h)
        assert to_resp.status_code == 200
        assert to_resp.json()["agent_state"] == "HUMAN_TAKEOVER"
        assert to_resp.json()["taken_over_by"] == "operator@test.local"
        assert to_resp.json()["taken_over_at"] is not None

        # Incoming customer message MUST pause AI (no AI reply generated!)
        paused = client.post(
            f"/api/v1/conversations/{conv_id}/process",
            json={"text": "Please deliver tomorrow morning"},
            headers=op_h,
        )
        assert paused.status_code == 200
        assert paused.json()["decision"] == "PAUSED_HUMAN_TAKEOVER"
        assert paused.json()["outbound_messages"] == []
        assert paused.json()["llm_called"] is False

        # AI reminder also blocked while human owns thread
        assert (
            client.post(f"/api/v1/conversations/{conv_id}/reminder", headers=op_h).status_code
            == 409
        )

        # Human operator reply succeeds and is tagged HUMAN_AGENT
        hr = client.post(
            f"/api/v1/conversations/{conv_id}/human-reply",
            json={"text": "Hello, I am Priya from the NDR desk helping you directly."},
            headers=op_h,
        )
        assert hr.status_code == 201
        assert hr.json()["sender_type"] == "HUMAN_AGENT"

        # Release back to AI resumes agent state
        rel = client.post(f"/api/v1/conversations/{conv_id}/release", json={}, headers=op_h)
        assert rel.status_code == 200
        assert rel.json()["agent_state"] == "COLLECTING_INFO"
