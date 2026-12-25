"""Dependency injection providers for FastAPI routes."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.llm import LLMProvider, build_llm_provider
from app.integrations.tms.contracts import TMSClient
from app.integrations.tms.live_client import LIVE_SANDBOX_DEFAULT_URL, LiveTMSClient
from app.integrations.tms.mock_client import MockTMSClient
from app.integrations.tms.rate_limiter import KeyedTokenBucketRateLimiter, TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy
from app.services.brand_service import BrandService
from app.services.conversation_engine import ConversationEngine
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.shipment_service import ShipmentService
from app.services.tms_action_service import TMSActionService


@lru_cache
def get_tms_keyed_rate_limiter() -> KeyedTokenBucketRateLimiter:
    settings = get_settings()
    return KeyedTokenBucketRateLimiter(rate_per_minute=settings.tms_rate_limit_per_minute)


def get_tms_rate_limiter(api_key: str = "") -> TokenBucketRateLimiter:
    return get_tms_keyed_rate_limiter().for_key(api_key)


def build_tms_client_for_key(settings: Settings, api_key: str) -> TMSClient:
    """Create a live or mock TMSClient bound to a specific API key with an isolated per-key limiter."""
    retry_policy = RetryPolicy(
        max_retries=settings.tms_max_retries,
        base_delay_seconds=settings.tms_retry_base_delay_seconds,
        max_delay_seconds=settings.tms_retry_max_delay_seconds,
    )
    limiter = get_tms_keyed_rate_limiter().for_key(api_key)
    mode = settings.tms_mode.strip().lower()
    if mode == "live":
        base = settings.tms_base_url.strip()
        if not base or "localhost" in base or "127.0.0.1" in base:
            base = LIVE_SANDBOX_DEFAULT_URL
        return LiveTMSClient(
            base_url=base,
            api_key=api_key,
            timeout_seconds=max(settings.tms_timeout_seconds, 10.0),
            rate_limiter=limiter,
            retry_policy=retry_policy,
        )
    return MockTMSClient(
        base_url=settings.tms_base_url,
        api_key=api_key,
        timeout_seconds=settings.tms_timeout_seconds,
        rate_limiter=limiter,
        retry_policy=retry_policy,
    )


def get_tms_client(settings: Settings = Depends(get_settings)) -> Generator[TMSClient, None, None]:
    """Provide the configured default TMS client (mock adapter in Phase 2–4)."""
    client = build_tms_client_for_key(settings, settings.tms_api_key)
    try:
        yield client
    finally:
        client.close()


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider:
    return build_llm_provider(settings)


def get_brand_service(db: Session = Depends(get_db)) -> BrandService:
    return BrandService(db)


def get_shipment_service(db: Session = Depends(get_db)) -> ShipmentService:
    return ShipmentService(db)


def get_ndr_ingestion_service(
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> NDRIngestionService:
    return NDRIngestionService(db, tms_client)


def get_tms_action_service(
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
    settings: Settings = Depends(get_settings),
) -> TMSActionService:
    return TMSActionService(db, tms_client, timezone=settings.timezone)


def get_conversation_engine(
    db: Session = Depends(get_db),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    action_service: TMSActionService = Depends(get_tms_action_service),
    settings: Settings = Depends(get_settings),
) -> ConversationEngine:
    return ConversationEngine(
        db,
        llm_provider,
        action_service=action_service,
        timezone=settings.timezone,
    )
