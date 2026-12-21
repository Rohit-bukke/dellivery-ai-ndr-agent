"""Dependency injection providers for FastAPI routes."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.tms.contracts import TMSClient
from app.integrations.tms.mock_client import MockTMSClient
from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy
from app.services.brand_service import BrandService
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.shipment_service import ShipmentService
from app.services.tms_action_service import TMSActionService


@lru_cache
def get_tms_rate_limiter() -> TokenBucketRateLimiter:
    settings = get_settings()
    return TokenBucketRateLimiter(rate_per_minute=settings.tms_rate_limit_per_minute)


def get_tms_client(settings: Settings = Depends(get_settings)) -> Generator[TMSClient, None, None]:
    """Provide the configured TMS client (mock adapter in Phase 2)."""
    if settings.tms_mode != "mock":
        raise NotImplementedError(
            "Only TMS_MODE=mock is implemented in Phase 2; live sandbox docs are unverified."
        )
    client = MockTMSClient(
        base_url=settings.tms_base_url,
        api_key=settings.tms_api_key,
        timeout_seconds=settings.tms_timeout_seconds,
        rate_limiter=get_tms_rate_limiter(),
        retry_policy=RetryPolicy(
            max_retries=settings.tms_max_retries,
            base_delay_seconds=settings.tms_retry_base_delay_seconds,
            max_delay_seconds=settings.tms_retry_max_delay_seconds,
        ),
    )
    try:
        yield client
    finally:
        client.close()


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
