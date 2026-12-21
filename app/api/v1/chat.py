"""Customer-facing WhatsApp-style web chat endpoints (masked PII, rate-limited, turn-capped)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_conversation_engine
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import ConflictError
from app.integrations.tms.rate_limiter import KeyedTokenBucketRateLimiter
from app.models.brand_configuration import BrandConfiguration
from app.models.conversation import Conversation
from app.models.enums import AgentState, ConversationChannel
from app.models.ndr_event import NDREvent
from app.models.shipment import Shipment
from app.repositories.conversation_repository import ConversationRepository
from app.services.conversation_engine import ConversationEngine

router = APIRouter(prefix="/chat", tags=["customer-chat"])

_chat_limiters: dict[int, KeyedTokenBucketRateLimiter] = {}


def _get_chat_limiter(rate_per_minute: int) -> KeyedTokenBucketRateLimiter:
    limiter = _chat_limiters.get(rate_per_minute)
    if limiter is None:
        limiter = KeyedTokenBucketRateLimiter(rate_per_minute=rate_per_minute)
        _chat_limiters[rate_per_minute] = limiter
    return limiter


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class ChatMessageOut(BaseModel):
    id: str
    sender_type: str
    direction: str
    content: str
    language: str | None = None
    sent_at: datetime


class ChatSessionOut(BaseModel):
    awb: str
    brand_name: str
    reason_code: str
    city: str
    payment_mode: str
    cod_amount: int
    conversation_id: str | None
    agent_state: str
    language: str | None
    opted_out: bool
    human_takeover: bool
    resolved_outcome: str | None
    taken_over_by_label: str | None = None
    turn_count: int
    max_turns: int
    messages: list[ChatMessageOut]
    tms_mode: str


def _latest_ndr_for_awb(db: Session, awb: str) -> tuple[Shipment, NDREvent]:
    shipment = db.scalar(select(Shipment).where(Shipment.awb == awb.strip()))
    if shipment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "AWB_NOT_FOUND", "message": f"Order '{awb}' not found."},
        )
    ndr = db.scalar(
        select(NDREvent)
        .where(NDREvent.shipment_id == shipment.id)
        .order_by(NDREvent.attempted_at.desc(), NDREvent.attempt_no.desc())
    )
    if ndr is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NDR_NOT_FOUND", "message": f"No delivery exception found for '{awb}'."},
        )
    return shipment, ndr


def _serialize_session(
    db: Session,
    shipment: Shipment,
    ndr: NDREvent,
    conv: Conversation | None,
    settings: Settings,
) -> ChatSessionOut:
    brand = db.get(BrandConfiguration, shipment.brand_id)
    msgs_out: list[ChatMessageOut] = []
    inbound_count = 0
    if conv is not None:
        msgs = ConversationRepository(db).list_messages(conv.id)
        for m in msgs:
            if m.direction == "INBOUND":
                inbound_count += 1
            msgs_out.append(
                ChatMessageOut(
                    id=str(m.id),
                    sender_type=m.sender_type,
                    direction=m.direction,
                    content=m.content_redacted,
                    language=m.detected_language,
                    sent_at=m.sent_at,
                )
            )
    return ChatSessionOut(
        awb=shipment.awb,
        brand_name=brand.brand_name if brand else "Dellivery",
        reason_code=ndr.reason_code,
        city=shipment.address_city,
        payment_mode=shipment.payment_mode,
        cod_amount=int(shipment.cod_amount),
        conversation_id=str(conv.id) if conv else None,
        agent_state=conv.agent_state if conv else "NOT_STARTED",
        language=(conv.detected_language if conv else shipment.preferred_language),
        opted_out=bool(shipment.opted_out or (conv and conv.agent_state == AgentState.OPTED_OUT.value)),
        human_takeover=bool(conv and conv.agent_state == AgentState.HUMAN_TAKEOVER.value),
        resolved_outcome=conv.resolved_outcome if conv else None,
        taken_over_by_label="Support Specialist" if (conv and conv.agent_state == AgentState.HUMAN_TAKEOVER.value) else None,
        turn_count=inbound_count,
        max_turns=settings.chat_max_turns,
        messages=msgs_out,
        tms_mode=settings.tms_mode,
    )


@router.get("/{awb}", response_model=ChatSessionOut)
def get_customer_chat(
    awb: str,
    db: Session = Depends(get_db),
    engine: ConversationEngine = Depends(get_conversation_engine),
    settings: Settings = Depends(get_settings),
) -> ChatSessionOut:
    """Load masked customer-safe WhatsApp web chat (starts outreach if open NDR exists)."""
    shipment, ndr = _latest_ndr_for_awb(db, awb)
    conv = db.scalar(
        select(Conversation).where(
            Conversation.ndr_event_id == ndr.id,
            Conversation.channel == ConversationChannel.WHATSAPP.value,
        )
    )
    if conv is None and not shipment.opted_out:
        try:
            turn = engine.start_conversation(ndr_id=ndr.ndr_id, channel=ConversationChannel.WHATSAPP)
            conv = db.get(Conversation, turn.conversation_id)
        except ConflictError:
            conv = None
    return _serialize_session(db, shipment, ndr, conv, settings)


@router.post("/{awb}/messages", response_model=ChatSessionOut)
def post_customer_chat_message(
    awb: str,
    body: ChatMessageIn,
    request: Request,
    db: Session = Depends(get_db),
    engine: ConversationEngine = Depends(get_conversation_engine),
    settings: Settings = Depends(get_settings),
) -> ChatSessionOut:
    """Submit a customer message with per-IP rate limit and max-turn abuse cap."""
    client_ip = (request.client.host if request.client else "unknown") or "unknown"
    if not _get_chat_limiter(settings.chat_rate_limit_per_minute).for_key(client_ip).try_acquire():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "CHAT_RATE_LIMITED", "message": "Too many messages. Please wait a minute and try again."},
        )

    shipment, ndr = _latest_ndr_for_awb(db, awb)
    conv = db.scalar(
        select(Conversation).where(
            Conversation.ndr_event_id == ndr.id,
            Conversation.channel == ConversationChannel.WHATSAPP.value,
        )
    )
    if conv is None:
        if shipment.opted_out:
            return _serialize_session(db, shipment, ndr, None, settings)
        turn = engine.start_conversation(ndr_id=ndr.ndr_id, channel=ConversationChannel.WHATSAPP)
        conv = db.get(Conversation, turn.conversation_id)
    assert conv is not None

    inbound_count = sum(
        1 for m in ConversationRepository(db).list_messages(conv.id) if m.direction == "INBOUND"
    )
    if inbound_count >= settings.chat_max_turns:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "CHAT_TURN_LIMIT_REACHED",
                "message": "Maximum messages reached for this demo thread. Our ops team can assist from the console.",
            },
        )

    engine.process_customer_message(conv.id, body.text.strip())
    db.refresh(conv)
    db.refresh(shipment)
    return _serialize_session(db, shipment, ndr, conv, settings)


@router.get("", response_model=list[dict[str, Any]])
def list_chat_awbs(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """List masked AWB links available for customer chat testing (no customer PII)."""
    rows = db.scalars(select(Shipment).order_by(Shipment.awb.asc()).limit(25)).all()
    items: list[dict[str, Any]] = []
    for ship in rows:
        brand = db.get(BrandConfiguration, ship.brand_id)
        items.append(
            {
                "awb": ship.awb,
                "brand_name": brand.brand_name if brand else "Dellivery",
                "city": ship.address_city,
                "status": ship.current_status,
                "language": ship.preferred_language or "en",
            }
        )
    return items
