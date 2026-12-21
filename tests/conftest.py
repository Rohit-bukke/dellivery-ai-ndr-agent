"""Shared pytest fixtures for backend, database, and local mock TMS tests."""

from __future__ import annotations

import os
from collections.abc import Generator
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_tms_client
from app.core.config import Settings
from app.core.database import get_db
from app.integrations.tms.mock_client import MockTMSClient
from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy
from app.main import create_app
from app.models import Base
from app.services.ndr_ingestion_service import NDRIngestionService
from mock_tms.config import MockTMSSettings
from mock_tms.main import create_mock_tms_app

TEST_API_KEY = "test-mock-key-001"
MONDAY_REF = date(2026, 12, 21)  # Monday — +1 Tue, +2 Wed, +3 Thu (no Sunday)
DATASET_PATH = Path("data/raw/dellivery_pack_v1/ndr_events.jsonl")


def _enable_sqlite_fks(dbapi_conn: object, _conn_record: object) -> None:
    cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture()
def db_engine() -> Generator[Engine, None, None]:
    """Use TEST_DATABASE_URL (PostgreSQL) when provided, else isolated in-memory SQLite."""
    pg_url = os.getenv("TEST_DATABASE_URL")
    if pg_url:
        engine = create_engine(pg_url, future=True)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        try:
            yield engine
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()
        return

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    event.listen(engine, "connect", _enable_sqlite_fks)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    factory = sessionmaker(
        bind=db_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def mock_tms_app():
    """Fresh Mock TMS instance seeded with 120 real events (3 pages) when raw pack exists."""
    settings = MockTMSSettings(
        mock_tms_api_key=TEST_API_KEY,
        mock_tms_dataset_path=str(DATASET_PATH),
        mock_tms_rate_limit_per_minute=30,
        mock_tms_enforce_rate_limit=True,
        mock_tms_max_records=120,
    )
    return create_mock_tms_app(settings)


@pytest.fixture()
def mock_tms_http(mock_tms_app) -> Generator[httpx.Client, None, None]:
    """Synchronous HTTPX client connected directly to Mock TMS ASGI app via ASGITransport."""
    with TestClient(mock_tms_app) as tc:
        yield tc  # TestClient is an httpx.Client subclass


@pytest.fixture()
def tms_client(mock_tms_http: httpx.Client) -> MockTMSClient:
    """MockTMSClient using fast zero-sleep retries and generous rate limit by default."""
    return MockTMSClient(
        base_url="http://testserver",
        api_key=TEST_API_KEY,
        http_client=mock_tms_http,
        rate_limiter=TokenBucketRateLimiter(rate_per_minute=1000, capacity=1000),
        retry_policy=RetryPolicy(
            max_retries=3,
            base_delay_seconds=0.0,
            max_delay_seconds=0.0,
            jitter_ratio=0.0,
        ),
        sleeper=lambda _secs: None,
    )


@pytest.fixture()
def seeded_db(db_session: Session, tms_client: MockTMSClient) -> Session:
    """Ingest first page (50 events) into the test DB."""
    service = NDRIngestionService(db_session, tms_client)
    service.sync_all_pages(start_page=1, page_size=50, max_pages=1)
    return db_session


@pytest.fixture()
def api_client(db_session: Session, tms_client: MockTMSClient) -> Generator[TestClient, None, None]:
    from app.models.ops_user import OpsUser
    from app.security.auth import create_access_token, hash_password

    settings = Settings(
        app_env="test",
        tms_mode="mock",
        tms_api_key=TEST_API_KEY,
        app_secret_key="test-secret-key-for-unit-tests-only-32bytes!",
        database_url="sqlite://",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_tms() -> Generator[MockTMSClient, None, None]:
        yield tms_client

    admin = db_session.query(OpsUser).filter_by(email="admin@test.local").first()
    if admin is None:
        admin = OpsUser(
            email="admin@test.local",
            full_name="Test Admin",
            role="ADMIN",
            password_hash=hash_password("test-only-pw"),
            is_active=True,
        )
        db_session.add(admin)
        db_session.commit()

    token = create_access_token(admin, settings)

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_tms_client] = _override_tms
    app.dependency_overrides[get_settings_dep()] = lambda: settings
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def get_settings_dep():
    from app.core.config import get_settings

    return get_settings
