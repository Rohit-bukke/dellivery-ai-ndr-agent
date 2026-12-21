"""Conversation persistence, engine turn processing, reminders, and human takeover endpoints (RBAC-protected)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_conversation_engine, get_shipment_service
from app.core.database import get_db
from app.models.ops_user import OpsUser
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.conversation import (
    ConversationCreate,
    ConversationRead,
    MessageCreate,
    MessageRead,
)
from app.schemas.ops import (
    ConversationTurnResponse,
    HumanReplyRequest,
    OperatorActionRequest,
    ProcessMessageRequest,
)
from app.security.auth import require_role
from app.services.conversation_engine import ConversationEngine, TurnResult
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _turn_to_response(result: TurnResult) -> ConversationTurnResponse:
    return ConversationTurnResponse(
        conversation_id=result.conversation_id,
        agent_state=result.agent_state,
        decision=result.decision,
        intent=result.intent,
        language=result.language,
        outbound_messages=result.outbound_messages,
        tms_action_id=result.tms_action_id,
        tms_action_state=result.tms_action_state,
        action_confirmed=result.action_confirmed,
        cost_inr=result.cost_inr,
        token_count=result.token_count,
        policy_violations_blocked=result.policy_violations_blocked,
        llm_called=result.llm_called,
    )


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> list[ConversationRead]:
    repo = ConversationRepository(db)
    items = repo.list_conversations(status=status_filter, limit=limit, offset=offset)
    return [ConversationRead.model_validate(c) for c in items]


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_or_get_conversation(
    body: ConversationCreate,
    service: ShipmentService = Depends(get_shipment_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationRead:
    conv = service.create_or_get_conversation(ndr_id=body.ndr_id, channel=body.channel)
    return ConversationRead.model_validate(conv)


@router.post("/start", response_model=ConversationTurnResponse, status_code=status.HTTP_201_CREATED)
def start_agent_conversation(
    body: ConversationCreate,
    engine: ConversationEngine = Depends(get_conversation_engine),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationTurnResponse:
    return _turn_to_response(engine.start_conversation(ndr_id=body.ndr_id, channel=body.channel))


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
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
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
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


@router.post("/{conversation_id}/process", response_model=ConversationTurnResponse)
def process_message(
    conversation_id: uuid.UUID,
    body: ProcessMessageRequest,
    engine: ConversationEngine = Depends(get_conversation_engine),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationTurnResponse:
    return _turn_to_response(engine.process_customer_message(conversation_id, body.text))


@router.post("/{conversation_id}/reminder", response_model=ConversationTurnResponse)
def send_reminder(
    conversation_id: uuid.UUID,
    engine: ConversationEngine = Depends(get_conversation_engine),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationTurnResponse:
    return _turn_to_response(engine.send_reminder(conversation_id))


@router.post("/{conversation_id}/takeover", response_model=ConversationRead)
def takeover_conversation(
    conversation_id: uuid.UUID,
    _body: OperatorActionRequest,
    engine: ConversationEngine = Depends(get_conversation_engine),
    user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationRead:
    # Always attribute takeover to the authenticated operator identity.
    return ConversationRead.model_validate(engine.takeover_conversation(conversation_id, user.email))


@router.post("/{conversation_id}/release", response_model=ConversationRead)
def release_conversation(
    conversation_id: uuid.UUID,
    _body: OperatorActionRequest,
    engine: ConversationEngine = Depends(get_conversation_engine),
    user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> ConversationRead:
    return ConversationRead.model_validate(engine.release_conversation(conversation_id, user.email))


@router.post(
    "/{conversation_id}/human-reply",
    response_model=MessageRead,
    status_code=status.HTTP_201_CREATED,
)
def send_human_reply(
    conversation_id: uuid.UUID,
    body: HumanReplyRequest,
    engine: ConversationEngine = Depends(get_conversation_engine),
    user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> MessageRead:
    return MessageRead.model_validate(
        engine.send_human_reply(conversation_id, user.email, body.text)
    )
