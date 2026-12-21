"""FastAPI application entrypoint for Dellivery AI NDR Agent (Phase 2 backend foundation)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.error_handlers import register_error_handlers
from app.api.v1 import health
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info(
        "Starting Dellivery AI NDR Agent backend",
        extra={"environment": settings.app_env, "tms_mode": settings.tms_mode},
    )
    yield
    logger.info("Shutting down Dellivery AI NDR Agent backend")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    app = FastAPI(
        title="Dellivery AI NDR Agent API",
        version="0.2.0",
        description=(
            "Phase 2 backend foundation: durable TMS orchestration, PII redaction, "
            "PostgreSQL persistence, and mock TMS integration. No AI chatbot or UI yet."
        ),
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(api_v1_router)
    return app


app = create_app()
