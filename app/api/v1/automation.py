"""Webhook and scheduled worker endpoints for automatic NDR intake and reminders."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_llm_provider, get_tms_action_service, get_tms_client
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.integrations.llm.contracts import LLMProvider
from app.integrations.tms.contracts import ExternalNDREvent, TMSClient
from app.models.enums import ConversationChannel
from app.models.ops_user import OpsUser
from app.security.auth import decode_access_token
from app.services.automation_service import run_auto_intake, run_due_reminders
from app.services.conversation_engine import ConversationEngine
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.tms_action_service import TMSActionService

router = APIRouter(tags=["automation"])


class NDRWebhookCustomer(BaseModel):
    name: str = "Customer"
    phone: str = "9000000000"
    preferred_language: str | None = None


class NDRWebhookAddress(BaseModel):
    line1: str = ""
    city: str = ""
    pincode: str = "000000"


class NDRWebhookPayload(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=120)
    awb: str = Field(min_length=1, max_length=120)
    brand: str = Field(min_length=1, max_length=120)
    reason_code: str = Field(min_length=1, max_length=64)
    courier_remark: str = ""
    attempt_no: int = Field(default=1, ge=1)
    attempted_at: str
    payment_mode: str = "COD"
    cod_amount: int = Field(default=0, ge=0)
    customer: NDRWebhookCustomer = Field(default_factory=NDRWebhookCustomer)
    address: NDRWebhookAddress = Field(default_factory=NDRWebhookAddress)
    items: list[dict[str, Any]] = Field(default_factory=list)


def _require_cron_or_operator(
    authorization: str | None = Header(default=None),
    x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.cron_secret and x_cron_secret and hmac.compare_digest(x_cron_secret, settings.cron_secret):
        return
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        payload = decode_access_token(token, settings)
        email = str(payload.get("sub", ""))
        from sqlalchemy import select

        user = db.scalar(select(OpsUser).where(OpsUser.email == email, OpsUser.is_active.is_(True)))
        if user is not None and user.role in ("OPERATOR", "ADMIN"):
            return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "WORKER_AUTH_REQUIRED", "message": "Valid X-Cron-Secret or OPERATOR/ADMIN JWT required."},
    )


@router.post("/webhooks/ndr", status_code=status.HTTP_202_ACCEPTED)
def receive_ndr_webhook(
    body: NDRWebhookPayload,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    db: Session = Depends(get_db),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    action_service: TMSActionService = Depends(get_tms_action_service),
    tms_client: TMSClient = Depends(get_tms_client),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Ingest a pushed NDR event and auto-start customer outreach immediately."""
    expected = settings.webhook_secret.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "WEBHOOK_NOT_CONFIGURED", "message": "WEBHOOK_SECRET is not configured."},
        )
    if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_WEBHOOK_SECRET", "message": "Invalid webhook signature secret."},
        )

    event = ExternalNDREvent(
        ndr_id=body.ndr_id,
        awb=body.awb,
        brand=body.brand,
        reason_code=body.reason_code,
        courier_remark=body.courier_remark,
        attempt_no=body.attempt_no,
        attempted_at=body.attempted_at,
        payment_mode=body.payment_mode,
        cod_amount=body.cod_amount,
        customer_name=body.customer.name,
        customer_phone=body.customer.phone,
        preferred_language=body.customer.preferred_language,
        address_line1=body.address.line1,
        address_city=body.address.city,
        address_pincode=body.address.pincode,
        items=body.items,
        raw=body.model_dump(),
    )
    from app.models.enums import IngestionSource

    ingestion = NDRIngestionService(db, tms_client)
    event_created, shipment_created, _shipment_updated = ingestion.ingest_event(
        event,
        source=IngestionSource.WEBHOOK,
    )
    db.commit()

    conv_id: str | None = None
    greeting: str | None = None
    if event_created or shipment_created:
        engine = ConversationEngine(
            db,
            llm_provider,
            action_service=action_service,
            timezone=settings.timezone,
        )
        turn = engine.start_conversation(ndr_id=body.ndr_id, channel=ConversationChannel.WHATSAPP)
        conv_id = str(turn.conversation_id)
        greeting = turn.outbound_messages[0] if turn.outbound_messages else None

    return {
        "accepted": True,
        "ndr_id": body.ndr_id,
        "awb": body.awb,
        "event_created": event_created,
        "conversation_id": conv_id,
        "greeting_sent": bool(greeting),
    }


@router.post("/workers/auto-intake")
def trigger_auto_intake(
    max_pages: int = 1,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    action_service: TMSActionService = Depends(get_tms_action_service),
    settings: Settings = Depends(get_settings),
    _auth: None = Depends(_require_cron_or_operator),
) -> dict[str, Any]:
    res = run_auto_intake(
        db,
        tms_client,
        llm_provider,
        action_service=action_service,
        timezone=settings.timezone,
        max_pages=min(max(max_pages, 1), 5),
        page_size=settings.tms_page_size,
    )
    return {
        "events_created": res.events_created,
        "events_skipped_duplicate": res.events_skipped_duplicate,
        "conversations_started": res.conversations_started,
        "skipped_opted_out": res.skipped_opted_out,
        "errors": res.errors,
    }


@router.post("/workers/reminders")
def trigger_due_reminders(
    delay_minutes: int | None = None,
    db: Session = Depends(get_db),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    action_service: TMSActionService = Depends(get_tms_action_service),
    settings: Settings = Depends(get_settings),
    _auth: None = Depends(_require_cron_or_operator),
) -> dict[str, Any]:
    res = run_due_reminders(
        db,
        llm_provider,
        action_service=action_service,
        timezone=settings.timezone,
        delay_minutes=delay_minutes if delay_minutes is not None else settings.reminder_delay_minutes,
    )
    return {
        "checked": res.checked,
        "reminders_sent": res.reminders_sent,
        "escalated_no_reply": res.escalated_no_reply,
        "skipped_not_due": res.skipped_not_due,
        "errors": res.errors,
    }
