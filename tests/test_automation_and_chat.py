"""Tests for auto NDR intake, signed webhook, delayed reminder escalation, and WhatsApp web chat."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_llm_provider, get_tms_client
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.llm.mock_provider import MockLLMProvider
from app.integrations.tms.mock_client import MockTMSClient
from app.main import create_app
from app.models import Conversation, NDREvent, Shipment
from app.models.enums import AgentState
from app.services.automation_service import run_auto_intake, run_due_reminders
from tests.conftest import TEST_API_KEY


def _make_client(
    db_session: Session,
    tms_client: MockTMSClient,
    *,
    webhook_secret: str = "wh-test-secret",
    cron_secret: str = "cron-test-secret",
    chat_max_turns: int = 3,
) -> TestClient:
    settings = Settings(
        app_env="test",
        tms_mode="mock",
        tms_api_key=TEST_API_KEY,
        llm_provider="mock",
        webhook_secret=webhook_secret,
        cron_secret=cron_secret,
        chat_max_turns=chat_max_turns,
        chat_rate_limit_per_minute=60,
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_tms() -> Generator[MockTMSClient, None, None]:
        yield tms_client

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_tms_client] = _override_tms
    app.dependency_overrides[get_llm_provider] = lambda: MockLLMProvider()
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_auto_intake_starts_conversations_and_is_idempotent(
    db_session: Session,
    tms_client: MockTMSClient,
) -> None:
    first = run_auto_intake(
        db_session,
        tms_client,
        MockLLMProvider(),
        max_pages=1,
        page_size=5,
    )
    assert first.events_created == 5
    assert first.conversations_started == 5
    assert not first.errors

    second = run_auto_intake(
        db_session,
        tms_client,
        MockLLMProvider(),
        max_pages=1,
        page_size=5,
    )
    assert second.events_created == 0
    assert second.conversations_started == 0


def test_due_reminder_sends_once_then_escalates(
    db_session: Session,
    tms_client: MockTMSClient,
) -> None:
    run_auto_intake(db_session, tms_client, MockLLMProvider(), max_pages=1, page_size=2)
    convs = db_session.query(Conversation).all()
    assert len(convs) == 2

    # Fresh conversations should NOT receive reminders yet.
    now = datetime.now(UTC)
    early = run_due_reminders(db_session, MockLLMProvider(), delay_minutes=120, now=now)
    assert early.reminders_sent == 0
    assert early.skipped_not_due == 2

    # Age first conversation past delay; pause second in HUMAN_TAKEOVER.
    convs[0].first_contacted_at = now - timedelta(minutes=180)
    convs[1].first_contacted_at = now - timedelta(minutes=180)
    convs[1].agent_state = AgentState.HUMAN_TAKEOVER.value
    db_session.commit()

    due_1 = run_due_reminders(db_session, MockLLMProvider(), delay_minutes=120, now=now)
    assert due_1.reminders_sent == 1
    assert due_1.escalated_no_reply == 0

    # Age past delay again after 1 reminder -> must escalate, NEVER send a 2nd reminder!
    db_session.refresh(convs[0])
    assert convs[0].reminder_count == 1
    convs[0].updated_at = now - timedelta(minutes=180)
    db_session.commit()

    due_2 = run_due_reminders(db_session, MockLLMProvider(), delay_minutes=120, now=now)
    assert due_2.reminders_sent == 0
    assert due_2.escalated_no_reply == 1
    db_session.refresh(convs[0])
    assert convs[0].agent_state == AgentState.ESCALATED.value


def test_ndr_webhook_and_worker_auth(
    db_session: Session,
    tms_client: MockTMSClient,
) -> None:
    with _make_client(db_session, tms_client) as client:
        payload = {
            "ndr_id": "NDR_WH_001",
            "awb": "AWB_WH_001",
            "brand": "Webhook Brand",
            "reason_code": "FUTURE_DELIVERY_REQUESTED",
            "courier_remark": "Requested next day",
            "attempt_no": 1,
            "attempted_at": "2026-12-21T08:00:00Z",
            "payment_mode": "COD",
            "cod_amount": 499,
            "customer": {"name": "Hidden Buyer", "phone": "9000000088", "preferred_language": "en"},
            "address": {"line1": "9 Secret Lane", "city": "Mumbai", "pincode": "400013"},
            "items": [],
        }
        assert client.post("/api/v1/webhooks/ndr", json=payload).status_code == 401
        ok = client.post(
            "/api/v1/webhooks/ndr",
            json=payload,
            headers={"X-Webhook-Secret": "wh-test-secret"},
        )
        assert ok.status_code == 202
        data = ok.json()
        assert data["event_created"] is True
        assert data["conversation_id"] is not None
        assert data["greeting_sent"] is True

        # Workers reject unauthenticated requests and accept X-Cron-Secret.
        assert client.post("/api/v1/workers/reminders").status_code == 403
        rem = client.post(
            "/api/v1/workers/reminders",
            headers={"X-Cron-Secret": "cron-test-secret"},
        )
        assert rem.status_code == 200
        assert "reminders_sent" in rem.json()


def test_customer_web_chat_masks_pii_handles_opt_out_and_caps_turns(
    db_session: Session,
    tms_client: MockTMSClient,
) -> None:
    run_auto_intake(db_session, tms_client, MockLLMProvider(), max_pages=1, page_size=2)
    ship = db_session.query(Shipment).first()
    assert ship is not None
    ndr = db_session.query(NDREvent).filter_by(shipment_id=ship.id).first()
    assert ndr is not None

    with _make_client(db_session, tms_client, chat_max_turns=2) as client:
        sess = client.get(f"/api/v1/chat/{ship.awb}")
        assert sess.status_code == 200
        raw_json = sess.text
        assert ship.customer_phone not in raw_json
        assert ship.customer_name not in raw_json
        assert ship.address_line1 not in raw_json

        r1 = client.post(f"/api/v1/chat/{ship.awb}/messages", json={"text": "hello"})
        assert r1.status_code == 200
        assert r1.json()["turn_count"] == 1

        r2 = client.post(f"/api/v1/chat/{ship.awb}/messages", json={"text": "please stop"})
        assert r2.status_code == 200
        assert r2.json()["opted_out"] is True

        # 3rd message exceeds chat_max_turns=2 and is blocked cleanly with 429.
        r3 = client.post(f"/api/v1/chat/{ship.awb}/messages", json={"text": "still there?"})
        assert r3.status_code == 429
