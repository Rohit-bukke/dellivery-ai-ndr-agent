"""Durable TMS mutation, reconciliation, and pincode check endpoints (RBAC-protected)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_tms_action_service
from app.core.database import get_db
from app.models.ops_user import OpsUser
from app.repositories.tms_action_repository import TMSActionRepository
from app.schemas.tms_action import (
    AddressUpdateActionRequest,
    MarkRTOActionRequest,
    OptOutActionRequest,
    PincodeCheckResponse,
    PrepaidLinkActionRequest,
    ReattemptActionRequest,
    TMSActionRead,
)
from app.security.auth import require_role
from app.services.tms_action_service import TMSActionService

router = APIRouter(tags=["tms-actions"])


@router.get("/pincodes/{pincode}", response_model=PincodeCheckResponse)
def check_pincode(
    pincode: str,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> PincodeCheckResponse:
    serviceable, city, reason = service.check_pincode_serviceability(pincode)
    return PincodeCheckResponse(
        pincode=pincode,
        serviceable=serviceable,
        city=city,
        reason=reason,
    )


@router.get("/actions", response_model=list[TMSActionRead])
def list_actions(
    state: str | None = None,
    action_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> list[TMSActionRead]:
    repo = TMSActionRepository(db)
    items = repo.list_actions(state=state, action_type=action_type, limit=limit, offset=offset)
    return [TMSActionRead.model_validate(a) for a in items]


@router.post("/actions/reattempt", response_model=TMSActionRead)
def schedule_reattempt(
    body: ReattemptActionRequest,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    action = service.schedule_reattempt(**body.model_dump())
    return TMSActionRead.model_validate(action)


@router.post("/actions/address-update", response_model=TMSActionRead)
def update_address(
    body: AddressUpdateActionRequest,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    action = service.update_address(**body.model_dump())
    return TMSActionRead.model_validate(action)


@router.post("/actions/prepaid-link", response_model=TMSActionRead)
def send_prepaid_link(
    body: PrepaidLinkActionRequest,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    action = service.send_prepaid_link(**body.model_dump())
    return TMSActionRead.model_validate(action)


@router.post("/actions/rto", response_model=TMSActionRead)
def mark_rto(
    body: MarkRTOActionRequest,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    action = service.mark_rto(**body.model_dump())
    return TMSActionRead.model_validate(action)


@router.post("/actions/opt-out", response_model=TMSActionRead)
def opt_out(
    body: OptOutActionRequest,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    action = service.opt_out(**body.model_dump())
    return TMSActionRead.model_validate(action)


@router.post("/actions/{action_id}/reconcile", response_model=TMSActionRead)
def reconcile_action(
    action_id: uuid.UUID,
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> TMSActionRead:
    return TMSActionRead.model_validate(service.reconcile_action(action_id))


@router.post("/actions/reconcile-unknown", response_model=list[TMSActionRead])
def reconcile_unknown(
    limit: int = Query(default=100, ge=1, le=500),
    service: TMSActionService = Depends(get_tms_action_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> list[TMSActionRead]:
    return [TMSActionRead.model_validate(a) for a in service.reconcile_all_unknown(limit=limit)]
