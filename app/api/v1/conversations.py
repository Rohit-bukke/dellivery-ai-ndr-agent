"""Conversation and message persistence foundation endpoints (no AI chatbot)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_shipment_service
from app.core.database import get_db
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.conversation import (
    ConversationCreate,
    ConversationRead,
    MessageCreate,
    MessageRead,
)
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ConversationRead]:
    repo = ConversationRepository(db)
    items = repo.list_conversations(status=status_filter, limit=limit, offset=offset)
    return [ConversationRead.model_validate(c) for c in items]


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_or_get_conversation(
    body: ConversationCreate,
    service: ShipmentService = Depends(get_shipment_service),
) -> ConversationRead:
    conv = service.create_or_get_conversation(ndr_id=body.ndr_id, channel=body.channel)
    return ConversationRead.model_validate(conv)


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> list[MessageRead]:
    repo = ConversationRepository(db)
    return [MessageRead.model_validate(m) for m in repo.list_messages(conversation_id)]


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageRead,
    status_code=status.HTTP_201_CREATED,
)
def append_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    service: ShipmentService = Depends(get_shipment_service),
) -> MessageRead:
    msg = service.append_message(
        conversation_id=conversation_id,
        direction=body.direction,
        sender_type=body.sender_type,
        content=body.content,
        detected_language=body.detected_language,
        external_message_id=body.external_message_id,
    )
    return MessageRead.model_validate(msg)
