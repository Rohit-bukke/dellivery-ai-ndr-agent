"""NDR event listing and paginated TMS sync endpoints (RBAC-protected)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_ndr_ingestion_service
from app.core.database import get_db
from app.models.ops_user import OpsUser
from app.repositories.ndr_repository import NDREventRepository
from app.schemas.ndr import NDREventRead, NDRSyncRequest, NDRSyncResponse
from app.security.auth import require_role
from app.services.ndr_ingestion_service import NDRIngestionService

router = APIRouter(prefix="/ndr-events", tags=["ndr-events"])


@router.get("", response_model=list[NDREventRead])
def list_ndr_events(
    reason_code: str | None = None,
    processing_status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> list[NDREventRead]:
    repo = NDREventRepository(db)
    events = repo.list_events(
        reason_code=reason_code,
        processing_status=processing_status,
        limit=limit,
        offset=offset,
    )
    return [NDREventRead.model_validate(e) for e in events]


@router.post("/sync", response_model=NDRSyncResponse)
def sync_ndr_events(
    body: NDRSyncRequest,
    service: NDRIngestionService = Depends(get_ndr_ingestion_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> NDRSyncResponse:
    summary = service.sync_all_pages(
        start_page=body.start_page,
        page_size=body.page_size,
        max_pages=body.max_pages,
    )
    return NDRSyncResponse(
        pages_fetched=summary.pages_fetched,
        events_seen=summary.events_seen,
        events_created=summary.events_created,
        events_skipped_duplicate=summary.events_skipped_duplicate,
        shipments_created=summary.shipments_created,
        shipments_updated=summary.shipments_updated,
    )
