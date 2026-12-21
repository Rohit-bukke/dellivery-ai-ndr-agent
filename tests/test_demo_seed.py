"""Tests for idempotent judge demo seeding, OPERATOR-only RBAC, and synthetic data integrity."""

from __future__ import annotations

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.demo_seed import DEMO_JUDGE_EMAIL, DEMO_JUDGE_ROLE, seed_demo_data
from app.main import create_app
from app.models import (
    BrandConfiguration,
    Conversation,
    NDREvent,
    OpsUser,
    Shipment,
    TMSAction,
)
from app.models.enums import TMSActionState
from app.security.auth import hash_password

DEMO_TEST_PW = "DemoJudge!TestPass2026"


def test_seed_demo_is_idempotent_and_preserves_admin(db_session: Session) -> None:
    admin = OpsUser(
        email="admin@dellivery.example",
        full_name="Production Admin",
        role="ADMIN",
        password_hash=hash_password("admin-secret-pw"),
        is_active=True,
    )
    db_session.add(admin)
    db_session.commit()
    original_admin_hash = admin.password_hash

    first = seed_demo_data(db_session, judge_password=DEMO_TEST_PW)
    assert first.judge_created is True
    assert first.judge_email == DEMO_JUDGE_EMAIL
    assert first.judge_role == DEMO_JUDGE_ROLE
    assert first.brands_created == 4
    assert first.shipments_created == 10
    assert first.ndr_events_created == 10
    assert first.conversations_created == 8
    assert first.tms_actions_created == 3

    # Second run must create zero duplicates.
    second = seed_demo_data(db_session, judge_password=DEMO_TEST_PW)
    assert second.judge_created is False
    assert second.brands_created == 0
    assert second.shipments_created == 0
    assert second.ndr_events_created == 0
    assert second.conversations_created == 0
    assert second.tms_actions_created == 0

    # Production ADMIN untouched.
    refreshed_admin = db_session.query(OpsUser).filter_by(email="admin@dellivery.example").one()
    assert refreshed_admin.role == "ADMIN"
    assert refreshed_admin.password_hash == original_admin_hash

    # No fabricated live TMS confirmations in synthetic demo data.
    confirmed_count = (
        db_session.query(TMSAction).filter_by(state=TMSActionState.CONFIRMED.value).count()
    )
    assert confirmed_count == 0
    assert db_session.query(BrandConfiguration).count() == 4
    assert db_session.query(Shipment).count() == 10
    assert db_session.query(NDREvent).count() == 10
    assert db_session.query(Conversation).count() == 8


def test_judge_demo_login_rbac_and_dashboard_endpoints(db_session: Session) -> None:
    seed_demo_data(db_session, judge_password=DEMO_TEST_PW)
    settings = Settings(
        app_env="test",
        tms_mode="mock",
        app_secret_key="test-secret-for-demo-verification-32b!",
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": DEMO_JUDGE_EMAIL, "password": DEMO_TEST_PW},
        )
        assert login.status_code == 200
        body = login.json()
        assert body["user"]["role"] == "OPERATOR"
        headers = {"Authorization": f"Bearer {body['access_token']}"}

        # Dashboard metrics populated & zero fake verified live rescues.
        metrics = client.get("/api/v1/metrics/overview", headers=headers)
        assert metrics.status_code == 200
        m = metrics.json()
        assert m["total_ndr_shipments"] == 10
        assert m["contacted_shipments"] == 8
        assert m["verified_rescued_shipments"] == 0
        assert m["escalated_cases"] == 3
        assert m["opted_out_cases"] == 1
        assert m["human_takeover_cases"] == 1

        # Queue & shipment detail work, PII remains masked.
        queue = client.get("/api/v1/queue", headers=headers)
        assert queue.status_code == 200
        assert queue.json()["total"] == 10

        detail = client.get("/api/v1/shipments/DEMOAWB10001/detail", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["pii_revealed"] is False
        assert detail.json()["customer_pii"] is None
        assert len(detail.json()["messages"]) == 5

        # Admin-only raw PII reveal MUST be blocked for OPERATOR demo user.
        forbidden = client.get(
            "/api/v1/shipments/DEMOAWB10001/detail?reveal_pii=true",
            headers=headers,
        )
        assert forbidden.status_code == 403
