"""Tests for mandatory challenge evaluation endpoints (/api/eval/conversations...)."""

from __future__ import annotations

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import eval_routes
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.tms.mock_client import MockTMSClient
from app.main import create_app
from tests.conftest import TEST_API_KEY


def test_mandatory_eval_endpoints_full_flow(
    db_session: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
    monkeypatch,
) -> None:
    target_awb = mock_tms_app.state.store.events[0].awb
    settings = Settings(
        app_env="test",
        tms_mode="mock",
        tms_base_url="http://testserver",
        tms_api_key=TEST_API_KEY,
        llm_provider="mock",
        enable_eval_endpoints=True,
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(eval_routes, "build_tms_client_for_key", lambda _s, _k: tms_client)

    with TestClient(app) as client:
        create_resp = client.post(
            "/api/eval/conversations",
            json={"awb": target_awb, "tms_api_key": TEST_API_KEY},
        )
        assert create_resp.status_code == 200
        body = create_resp.json()
        assert "conversation_id" in body
        assert isinstance(body["messages"], list) and len(body["messages"]) >= 1
        assert "text" in body["messages"][0]
        conv_id = body["conversation_id"]

        # Verify tenant key is persisted encrypted (not plaintext!) for multi-instance safety.
        import uuid

        from app.models.conversation import Conversation

        conv_row = db_session.get(Conversation, uuid.UUID(conv_id))
        assert conv_row is not None
        assert conv_row.tms_api_key_encrypted is not None
        assert TEST_API_KEY not in conv_row.tms_api_key_encrypted

        turn1 = client.post(
            f"/api/eval/conversations/{conv_id}/messages",
            json={"text": "Send me a UPI link, I will pay now"},
        )
        assert turn1.status_code == 200
        assert isinstance(turn1.json()["messages"], list)
        assert "text" in turn1.json()["messages"][0]

        turn2 = client.post(
            f"/api/eval/conversations/{conv_id}/messages",
            json={"text": "Yes, correct"},
        )
        assert turn2.status_code == 200
        assert "confirmed" in turn2.json()["messages"][0]["text"].lower()
        assert mock_tms_app.state.store.mutation_write_count == 1


def test_eval_endpoints_return_404_when_disabled(db_session: Session) -> None:
    settings = Settings(
        app_env="production",
        app_secret_key="prod-test-secret-key-at-least-32-bytes-long!!",
        llm_provider="mock",
        enable_eval_endpoints=False,
        database_url="sqlite://",
    )
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: (yield db_session)  # type: ignore[misc]
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        resp = client.post(
            "/api/eval/conversations",
            json={"awb": "ANY", "tms_api_key": "ANY"},
        )
        assert resp.status_code == 404


def test_eval_endpoints_reject_invalid_tms_key(
    db_session: Session,
    mock_tms_http,
    monkeypatch,
) -> None:
    settings = Settings(
        app_env="test",
        tms_mode="mock",
        tms_base_url="http://testserver",
        tms_api_key=TEST_API_KEY,
        llm_provider="mock",
        enable_eval_endpoints=True,
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(
        eval_routes,
        "build_tms_client_for_key",
        lambda _s, key: MockTMSClient(
            base_url="http://testserver",
            api_key=key,
            http_client=mock_tms_http,
            sleeper=lambda _sec: None,
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/eval/conversations",
            json={"awb": "ANYAWB", "tms_api_key": "bad-key"},
        )
        assert resp.status_code == 401
