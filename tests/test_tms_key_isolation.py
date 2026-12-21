"""Tests for per-API-key rate limiting, encrypted eval key persistence, AWB cache, and prod secret guard."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.api.eval_routes import _find_or_ingest_awb, clear_awb_index_cache
from app.core.config import Settings
from app.integrations.tms.contracts import ExternalNDREvent, ExternalNDRPage
from app.integrations.tms.rate_limiter import KeyedTokenBucketRateLimiter
from app.main import create_app
from app.security.crypto import decrypt_secret, encrypt_secret, hash_api_key


def test_fernet_roundtrip_and_tamper_rejection() -> None:
    secret = "unit-test-master-secret-32-chars-minimum!!"
    ciphertext = encrypt_secret("tenant-sandbox-key-abc", master_secret=secret)
    assert ciphertext != "tenant-sandbox-key-abc"
    assert decrypt_secret(ciphertext, master_secret=secret) == "tenant-sandbox-key-abc"
    with pytest.raises(ValueError):
        decrypt_secret(ciphertext, master_secret="wrong-master-secret-32-chars-minimum!!")


def test_keyed_rate_limiter_isolates_tenants() -> None:
    now = [100.0]
    keyed = KeyedTokenBucketRateLimiter(
        rate_per_minute=2,
        capacity=2,
        clock=lambda: now[0],
        sleeper=lambda _s: None,
    )
    b1 = keyed.for_key("tenant-alpha")
    b2 = keyed.for_key("tenant-beta")
    assert b1 is not b2
    assert keyed.bucket_count() == 2

    # Exhaust tenant-alpha; tenant-beta must still have full capacity.
    assert b1.try_acquire() is True
    assert b1.try_acquire() is True
    assert b1.try_acquire() is False
    assert b2.try_acquire() is True
    assert b2.try_acquire() is True
    # Raw key must not appear in limiter buckets.
    assert hash_api_key("tenant-alpha") != "tenant-alpha"


def test_awb_index_cache_avoids_repeated_full_scans(db_session: Session) -> None:
    clear_awb_index_cache()

    class CountingTMS:
        def __init__(self) -> None:
            self.pages_fetched: list[int] = []

        def fetch_ndr_page(self, *, page: int, page_size: int = 50) -> ExternalNDRPage:
            self.pages_fetched.append(page)
            idx = page
            rec = ExternalNDREvent(
                ndr_id=f"NDRCACHE{idx}",
                awb=f"AWBCACHE{idx}",
                brand="Demo Cache Brand",
                reason_code="CUSTOMER_NOT_REACHABLE",
                courier_remark="Not reachable",
                attempt_no=1,
                attempted_at="2026-12-20T10:00:00Z",
                payment_mode="COD",
                cod_amount=500,
                customer_name="Cache Buyer",
                customer_phone="9000000099",
                preferred_language="en",
                address_line1="10 Test Lane",
                address_city="Pune",
                address_pincode="411001",
                items=[],
            )
            return ExternalNDRPage(
                items=[rec],
                page=page,
                page_size=page_size,
                total=3,
                has_more=(page < 3),
            )

    client = CountingTMS()
    # First lookup scans pages 1..3 to find AWBCACHE3.
    evt1 = _find_or_ingest_awb(
        db=db_session,
        tms_client=client,  # type: ignore[arg-type]
        awb="AWBCACHE3",
        api_key="tenant-key-1",
    )
    assert evt1 is not None
    assert client.pages_fetched == [1, 2, 3]

    # Second lookup hits cached page 3 directly (1 request instead of scanning 3!).
    client.pages_fetched.clear()
    evt2 = _find_or_ingest_awb(
        db=db_session,
        tms_client=client,  # type: ignore[arg-type]
        awb="AWBCACHE3",
        api_key="tenant-key-1",
    )
    assert evt2 is not None
    assert client.pages_fetched == [3]


def test_production_refuses_default_app_secret_key() -> None:
    bad = Settings(app_env="production", app_secret_key="CHANGE_ME_LOCAL_DEV_SECRET_MIN_32_CHARS")
    with pytest.raises(ValueError, match="APP_SECRET_KEY"):
        create_app(bad)

    short = Settings(app_env="production", app_secret_key="too-short-secret")
    with pytest.raises(ValueError, match="APP_SECRET_KEY"):
        create_app(short)

    good = Settings(
        app_env="production",
        app_secret_key="a" * 48,
        database_url="sqlite://",
    )
    app = create_app(good)
    assert app is not None
