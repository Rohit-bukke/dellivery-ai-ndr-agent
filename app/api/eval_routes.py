"""Mandatory challenge evaluation endpoints (gated by ENABLE_EVAL_ENDPOINTS).

Exact required contracts:
  POST /api/eval/conversations
    Request:  {"awb": "...", "tms_api_key": "..."}
    Response: {"conversation_id": "...", "messages": [{"text": "..."}]}

  POST /api/eval/conversations/{conversation_id}/messages
    Request:  {"text": "..."}
    Response: {"messages": [{"text": "..."}]}

NOTE: Against this environment, https://d1koyi9gmfyw6w.cloudfront.net/ could not be
reached, so these endpoints operate against the local mock TMS (/mock/v1/...) when
TMS_MODE=mock. Supplied tms_api_key values are held ephemerally in memory only and
are NEVER written to the database, logs, or API responses.
"""

from __future__ import annotations

import threading
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import build_tms_client_for_key, get_llm_provider
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import TMSClientError
from app.integrations.llm import LLMProvider
from app.integrations.tms.contracts import TMSClient
from app.models.enums import ConversationChannel
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.ndr_repository import NDREventRepository
from app.repositories.shipment_repository import ShipmentRepository
from app.schemas.eval_api import (
    EvalCreateConversationRequest,
    EvalCreateConversationResponse,
    EvalMessageItem,
    EvalSendMessageRequest,
    EvalSendMessageResponse,
)
from app.services.conversation_engine import ConversationEngine
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.tms_action_service import TMSActionService

router = APIRouter(prefix="/api/eval", tags=["evaluation"])

# Ephemeral process-local map: conversation_id -> sandbox API key (never persisted or logged).
_eval_keys_lock = threading.Lock()
_eval_session_keys: dict[str, str] = {}


def _require_eval_enabled(settings: Settings = Depends(get_settings)) -> Settings:
    if not settings.enable_eval_endpoints:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "EVAL_DISABLED", "message": "Evaluation endpoints are disabled."},
        )
    return settings


def _find_or_ingest_awb(
    *,
    db: Session,
    tms_client: TMSClient,
    awb: str,
    page_size: int = 50,
    max_pages: int = 40,
):
    """Validate API key against TMS, locate shipment/NDR for AWB, and ingest if missing."""
    # Always verify the supplied key against the TMS first (so invalid keys fail with 401).
    ingestion = NDRIngestionService(db, tms_client)
    ship_repo = ShipmentRepository(db)
    ndr_repo = NDREventRepository(db)

    page = 1
    found_awb = False
    while page <= max_pages:
        try:
            feed = tms_client.fetch_ndr_page(page=page, page_size=page_size)
        except TMSClientError as exc:
            if exc.http_status in (401, 403):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"code": "INVALID_TMS_KEY", "message": "Supplied TMS API key was rejected."},
                ) from None
            raise

        for item in feed.items:
            if item.awb == awb:
                ingestion.ingest_event(item)
                db.commit()
                found_awb = True
                break
        if found_awb or not feed.has_more or not feed.items:
            break
        page += 1

    shipment = ship_repo.get_by_awb(awb)
    if shipment is None:
        return None
    events = [e for e in ndr_repo.list_events(limit=500) if e.shipment_id == shipment.id]
    if not events:
        return None
    events.sort(key=lambda e: (e.attempted_at, e.attempt_no), reverse=True)
    return events[0]


@router.post("/conversations", response_model=EvalCreateConversationResponse)
def eval_create_conversation(
    body: EvalCreateConversationRequest,
    db: Session = Depends(get_db),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    settings: Settings = Depends(_require_eval_enabled),
) -> EvalCreateConversationResponse:
    # Support FastAPI dependency overrides on get_tms_client cleanly during tests.
    tms_client = build_tms_client_for_key(settings, body.tms_api_key)
    try:
        ndr_event = _find_or_ingest_awb(
            db=db,
            tms_client=tms_client,
            awb=body.awb.strip(),
            page_size=settings.tms_page_size,
        )
        if ndr_event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "AWB_NOT_FOUND", "message": f"No NDR found for AWB '{body.awb}'."},
            )
        action_service = TMSActionService(db, tms_client, timezone=settings.timezone)
        engine = ConversationEngine(
            db,
            llm_provider,
            action_service=action_service,
            timezone=settings.timezone,
        )
        result = engine.start_conversation(
            ndr_id=ndr_event.ndr_id,
            channel=ConversationChannel.WHATSAPP,
        )
        conv_id_str = str(result.conversation_id)
        with _eval_keys_lock:
            _eval_session_keys[conv_id_str] = body.tms_api_key
        return EvalCreateConversationResponse(
            conversation_id=conv_id_str,
            messages=[EvalMessageItem(text=t) for t in result.outbound_messages],
        )
    finally:
        tms_client.close()


@router.post("/conversations/{conversation_id}/messages", response_model=EvalSendMessageResponse)
def eval_send_message(
    conversation_id: uuid.UUID,
    body: EvalSendMessageRequest,
    db: Session = Depends(get_db),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    settings: Settings = Depends(_require_eval_enabled),
) -> EvalSendMessageResponse:
    conv = ConversationRepository(db).get_by_id(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found."},
        )
    with _eval_keys_lock:
        api_key = _eval_session_keys.get(str(conversation_id), settings.tms_api_key)

    tms_client = build_tms_client_for_key(settings, api_key)
    try:
        action_service = TMSActionService(db, tms_client, timezone=settings.timezone)
        engine = ConversationEngine(
            db,
            llm_provider,
            action_service=action_service,
            timezone=settings.timezone,
        )
        result = engine.process_customer_message(conversation_id, body.text)
        return EvalSendMessageResponse(
            messages=[EvalMessageItem(text=t) for t in result.outbound_messages]
        )
    finally:
        tms_client.close()
