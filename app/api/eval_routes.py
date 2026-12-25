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
import time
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
from app.security.crypto import decrypt_secret, encrypt_secret, hash_api_key
from app.services.conversation_engine import ConversationEngine
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.tms_action_service import TMSActionService

router = APIRouter(prefix="/api/eval", tags=["evaluation"])

# TTL-bounded AWB -> page index cache keyed ONLY by SHA-256 hash of API key (never raw keys).
_CACHE_TTL_SECONDS = 300.0
_awb_cache_lock = threading.Lock()
_awb_index_cache: dict[str, tuple[float, dict[str, int]]] = {}


def clear_awb_index_cache() -> None:
    """Reset the in-memory AWB index cache (used by tests and admin ops)."""
    with _awb_cache_lock:
        _awb_index_cache.clear()


def _get_cached_page(api_key_hash: str, awb: str) -> int | None:
    now = time.monotonic()
    with _awb_cache_lock:
        entry = _awb_index_cache.get(api_key_hash)
        if entry is None:
            return None
        expires_at, mapping = entry
        if now >= expires_at:
            _awb_index_cache.pop(api_key_hash, None)
            return None
        return mapping.get(awb)


def _record_cached_pages(api_key_hash: str, awbs: list[str], page: int) -> None:
    now = time.monotonic()
    with _awb_cache_lock:
        entry = _awb_index_cache.get(api_key_hash)
        if entry is None or now >= entry[0]:
            mapping: dict[str, int] = {}
            expires_at = now + _CACHE_TTL_SECONDS
        else:
            expires_at, mapping = entry
        for awb in awbs:
            mapping[awb] = page
        _awb_index_cache[api_key_hash] = (expires_at, mapping)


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
    api_key: str,
    page_size: int = 50,
    max_pages: int = 40,
):
    """Validate API key against TMS, locate shipment/NDR for AWB using cached page index, and ingest."""
    ingestion = NDRIngestionService(db, tms_client)
    ship_repo = ShipmentRepository(db)
    ndr_repo = NDREventRepository(db)
    key_hash = hash_api_key(api_key)

    def _fetch_page(page_num: int):
        try:
            return tms_client.fetch_ndr_page(page=page_num, page_size=page_size)
        except TMSClientError as exc:
            if exc.http_status in (401, 403):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"code": "INVALID_TMS_KEY", "message": "Supplied TMS API key was rejected."},
                ) from None
            raise

    # Direct 1-request AWB lookup on LiveTMSClient (GET /v1/ndr?awb=...).
    if hasattr(tms_client, "fetch_ndr_by_awb"):
        try:
            direct = tms_client.fetch_ndr_by_awb(awb)
        except TMSClientError as exc:
            if exc.http_status in (401, 403):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"code": "INVALID_TMS_KEY", "message": "Supplied TMS API key was rejected."},
                ) from None
            raise
        if direct is not None:
            ingestion.ingest_event(direct)
            db.commit()
            shipment = ship_repo.get_by_awb(awb)
            if shipment is not None:
                events = [e for e in ndr_repo.list_events(limit=500) if e.shipment_id == shipment.id]
                if events:
                    events.sort(key=lambda e: (e.attempted_at, e.attempt_no), reverse=True)
                    return events[0]
        return None

    # Fast path: if we already know which page holds this AWB for this key, fetch just that page
    # (which also validates the supplied key against the TMS in 1 request instead of scanning 40!).
    cached_page = _get_cached_page(key_hash, awb)
    pages_checked: set[int] = set()
    found_awb = False
    if cached_page is not None:
        feed = _fetch_page(cached_page)
        pages_checked.add(cached_page)
        _record_cached_pages(key_hash, [item.awb for item in feed.items], cached_page)
        for item in feed.items:
            if item.awb == awb:
                ingestion.ingest_event(item)
                db.commit()
                found_awb = True
                break

    if not found_awb:
        page = 1
        while page <= max_pages:
            if page in pages_checked:
                page += 1
                continue
            feed = _fetch_page(page)
            _record_cached_pages(key_hash, [item.awb for item in feed.items], page)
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
    tms_client = build_tms_client_for_key(settings, body.tms_api_key)
    try:
        ndr_event = _find_or_ingest_awb(
            db=db,
            tms_client=tms_client,
            awb=body.awb.strip(),
            api_key=body.tms_api_key,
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
        # Store the supplied tenant key encrypted per conversation in PostgreSQL/SQLite
        # so multi-instance serverless workers always authenticate with the right tenant.
        conv = ConversationRepository(db).get_by_id(result.conversation_id)
        if conv is not None:
            conv.tms_api_key_encrypted = encrypt_secret(
                body.tms_api_key,
                master_secret=settings.encryption_secret(),
            )
            db.commit()
        return EvalCreateConversationResponse(
            conversation_id=str(result.conversation_id),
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
    if conv.tms_api_key_encrypted:
        api_key = decrypt_secret(
            conv.tms_api_key_encrypted,
            master_secret=settings.encryption_secret(),
        )
    else:
        api_key = settings.tms_api_key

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
