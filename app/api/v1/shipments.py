"""Shipment query, timeline, and action history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_shipment_service
from app.schemas.shipment import ShipmentRead, ShipmentTimelineEventRead
from app.schemas.tms_action import TMSActionRead
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.get("", response_model=list[ShipmentRead])
def list_shipments(
    status: str | None = None,
    opted_out: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: ShipmentService = Depends(get_shipment_service),
) -> list[ShipmentRead]:
    items = service.list_shipments(
        status=status,
        opted_out=opted_out,
        limit=limit,
        offset=offset,
    )
    return [ShipmentRead.model_validate(s) for s in items]


@router.get("/{awb}", response_model=ShipmentRead)
def get_shipment(
    awb: str,
    service: ShipmentService = Depends(get_shipment_service),
) -> ShipmentRead:
    return ShipmentRead.model_validate(service.get_by_awb(awb))


@router.get("/{awb}/timeline", response_model=list[ShipmentTimelineEventRead])
def get_shipment_timeline(
    awb: str,
    service: ShipmentService = Depends(get_shipment_service),
) -> list[ShipmentTimelineEventRead]:
    return [ShipmentTimelineEventRead.model_validate(e) for e in service.get_timeline(awb)]


@router.get("/{awb}/actions", response_model=list[TMSActionRead])
def get_shipment_actions(
    awb: str,
    service: ShipmentService = Depends(get_shipment_service),
) -> list[TMSActionRead]:
    return [TMSActionRead.model_validate(a) for a in service.get_actions(awb)]
