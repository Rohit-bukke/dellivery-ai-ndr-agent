"""Real-database metrics overview, filterable NDR queue, and shipment detail endpoints."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.models import (
    BrandConfiguration,
    Conversation,
    NDREvent,
    OpsUser,
    Shipment,
    TMSAction,
)
from app.models.enums import (
    AgentState,
    ShipmentStatus,
    TimelineActor,
    TMSActionState,
    TMSActionType,
)
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.timeline_repository import TimelineRepository
from app.schemas.conversation import ConversationRead, MessageRead
from app.schemas.ndr import NDREventRead
from app.schemas.ops import (
    MetricsOverviewResponse,
    QueueItemResponse,
    QueueListResponse,
    ShipmentDetailResponse,
)
from app.schemas.shipment import ShipmentRead, ShipmentTimelineEventRead
from app.schemas.tms_action import TMSActionRead
from app.security.auth import require_role

router = APIRouter(tags=["operations"])

_RESCUE_ACTION_TYPES = (
    TMSActionType.REATTEMPT.value,
    TMSActionType.ADDRESS_UPDATE.value,
    TMSActionType.PREPAID_LINK.value,
)


@router.get("/metrics/overview", response_model=MetricsOverviewResponse)
def get_metrics_overview(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> MetricsOverviewResponse:
    """Compute real SQL-backed metrics with explicit rescue rate denominator."""
    total_shipments = db.scalar(select(func.count(Shipment.id))) or 0
    contacted = (
        db.scalar(
            select(func.count(func.distinct(Conversation.shipment_id))).where(
                Conversation.first_contacted_at.is_not(None)
            )
        )
        or 0
    )
    engaged = (
        db.scalar(
            select(func.count(func.distinct(Conversation.shipment_id))).where(
                Conversation.last_customer_message_at.is_not(None)
            )
        )
        or 0
    )
    resolved = (
        db.scalar(
            select(func.count(func.distinct(Conversation.shipment_id))).where(
                Conversation.agent_state == AgentState.RESOLVED.value
            )
        )
        or 0
    )
    verified_rescued = (
        db.scalar(
            select(func.count(func.distinct(TMSAction.shipment_id))).where(
                TMSAction.state == TMSActionState.CONFIRMED.value,
                TMSAction.action_type.in_(_RESCUE_ACTION_TYPES),
            )
        )
        or 0
    )
    rescue_rate = round((verified_rescued / total_shipments) * 100.0, 2) if total_shipments else 0.0

    # Average time to resolution computed from real persisted timestamps.
    resolved_rows = db.execute(
        select(Conversation.first_contacted_at, Conversation.resolved_at).where(
            Conversation.first_contacted_at.is_not(None),
            Conversation.resolved_at.is_not(None),
        )
    ).all()
    if resolved_rows:
        deltas = [
            max(0.0, (r_at - c_at).total_seconds())
            for c_at, r_at in resolved_rows
            if c_at is not None and r_at is not None
        ]
        avg_ttr = round(sum(deltas) / len(deltas), 2) if deltas else None
    else:
        avg_ttr = None

    pending = (
        db.scalar(
            select(func.count(Shipment.id)).where(
                Shipment.current_status == ShipmentStatus.NDR_OPEN.value
            )
        )
        or 0
    )
    escalated = (
        db.scalar(
            select(func.count(func.distinct(Conversation.shipment_id))).where(
                Conversation.agent_state == AgentState.ESCALATED.value
            )
        )
        or 0
    )
    opted_out = (
        db.scalar(select(func.count(Shipment.id)).where(Shipment.opted_out.is_(True))) or 0
    )
    human_takeover = (
        db.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.agent_state == AgentState.HUMAN_TAKEOVER.value
            )
        )
        or 0
    )
    total_cost = db.scalar(select(func.coalesce(func.sum(Conversation.total_cost_inr), 0))) or Decimal("0.0000")
    total_cost = Decimal(str(total_cost)).quantize(Decimal("0.0001"))
    cost_per_rescue = (
        (total_cost / Decimal(verified_rescued)).quantize(Decimal("0.0001"))
        if verified_rescued > 0
        else None
    )

    provider_mode = (
        "gemini"
        if (settings.llm_provider == "gemini" or (settings.llm_provider == "auto" and settings.gemini_api_key.strip()))
        else "mock"
    )
    cost_note = (
        "Measured from Gemini token usageMetadata using configured INR rates."
        if provider_mode == "gemini"
        else "Mock LLM provider active (no external API charges; INR 0.0000 observed)."
    )

    return MetricsOverviewResponse(
        total_ndr_shipments=total_shipments,
        contacted_shipments=contacted,
        engaged_customers=engaged,
        resolved_shipments=resolved,
        verified_rescued_shipments=verified_rescued,
        rescue_rate_percent=rescue_rate,
        rescue_rate_denominator="verified_rescued_shipments / total_ndr_shipments",
        avg_time_to_resolution_seconds=avg_ttr,
        pending_cases=pending,
        escalated_cases=escalated,
        opted_out_cases=opted_out,
        human_takeover_cases=human_takeover,
        total_ai_cost_inr=total_cost,
        cost_per_verified_rescue_inr=cost_per_rescue,
        ai_provider_mode=provider_mode,
        tms_mode=settings.tms_mode,
        cost_note=cost_note,
    )


@router.get("/queue", response_model=QueueListResponse)
def list_queue(
    awb: str | None = None,
    reason_code: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    language: str | None = None,
    brand: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> QueueListResponse:
    """Filterable NDR operations queue backed by live database rows."""
    shipments_stmt = (
        select(Shipment, BrandConfiguration.brand_name)
        .join(BrandConfiguration, Shipment.brand_id == BrandConfiguration.id)
        .order_by(Shipment.latest_ndr_at.desc().nullslast(), Shipment.updated_at.desc())
    )
    if awb:
        shipments_stmt = shipments_stmt.where(Shipment.awb.ilike(f"%{awb.strip()}%"))
    if status_filter:
        shipments_stmt = shipments_stmt.where(Shipment.current_status == status_filter.strip())
    if brand:
        shipments_stmt = shipments_stmt.where(BrandConfiguration.brand_name == brand.strip())
    if date_from:
        shipments_stmt = shipments_stmt.where(
            Shipment.latest_ndr_at >= datetime.combine(date_from, time.min)
        )
    if date_to:
        shipments_stmt = shipments_stmt.where(
            Shipment.latest_ndr_at <= datetime.combine(date_to, time.max)
        )

    rows = db.execute(shipments_stmt).all()
    items: list[QueueItemResponse] = []
    for ship, brand_name in rows:
        latest_ndr = db.scalar(
            select(NDREvent)
            .where(NDREvent.shipment_id == ship.id)
            .order_by(NDREvent.attempted_at.desc(), NDREvent.attempt_no.desc())
            .limit(1)
        )
        conv = db.scalar(
            select(Conversation)
            .where(Conversation.shipment_id == ship.id)
            .order_by(Conversation.updated_at.desc())
            .limit(1)
        )
        latest_action = db.scalar(
            select(TMSAction)
            .where(TMSAction.shipment_id == ship.id)
            .order_by(TMSAction.created_at.desc())
            .limit(1)
        )
        lang = (conv.detected_language if conv and conv.detected_language else ship.preferred_language)
        if reason_code and (latest_ndr is None or latest_ndr.reason_code != reason_code):
            continue
        if language:
            if language == "unknown":
                if lang is not None:
                    continue
            elif lang != language:
                continue

        items.append(
            QueueItemResponse(
                shipment_id=ship.id,
                awb=ship.awb,
                brand_name=brand_name,
                current_status=ship.current_status,
                cod_amount=ship.cod_amount,
                attempt_count=ship.attempt_count,
                opted_out=ship.opted_out,
                address_city=ship.address_city,
                address_pincode=ship.address_pincode,
                ndr_id=latest_ndr.ndr_id if latest_ndr else None,
                reason_code=latest_ndr.reason_code if latest_ndr else None,
                attempted_at=latest_ndr.attempted_at if latest_ndr else ship.latest_ndr_at,
                language=lang,
                conversation_id=conv.id if conv else None,
                conversation_status=conv.status if conv else None,
                agent_state=conv.agent_state if conv else None,
                taken_over_by=conv.taken_over_by if conv else None,
                latest_action_type=latest_action.action_type if latest_action else None,
                latest_action_state=latest_action.state if latest_action else None,
                escalation_reason=conv.escalation_reason if conv else None,
            )
        )

    total = len(items)
    return QueueListResponse(items=items[offset : offset + limit], total=total, limit=limit, offset=offset)


@router.get("/shipments/{awb}/detail", response_model=ShipmentDetailResponse)
def get_shipment_detail(
    awb: str,
    reveal_pii: bool = False,
    db: Session = Depends(get_db),
    user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> ShipmentDetailResponse:
    """Return PII-minimized shipment detail; reveal_pii=true requires ADMIN role and is audited."""
    if reveal_pii and user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PII_ACCESS_FORBIDDEN",
                "message": "Only ADMIN users may reveal raw customer PII.",
            },
        )
    ship = db.scalar(select(Shipment).where(Shipment.awb == awb))
    if ship is None:
        raise NotFoundError(f"Shipment '{awb}' not found.")
    brand = db.get(BrandConfiguration, ship.brand_id)
    ndrs = list(
        db.scalars(
            select(NDREvent)
            .where(NDREvent.shipment_id == ship.id)
            .order_by(NDREvent.attempted_at.desc())
        ).all()
    )
    conv = db.scalar(
        select(Conversation)
        .where(Conversation.shipment_id == ship.id)
        .order_by(Conversation.updated_at.desc())
        .limit(1)
    )
    messages = ConversationRepository(db).list_messages(conv.id) if conv else []
    actions = list(
        db.scalars(
            select(TMSAction)
            .where(TMSAction.shipment_id == ship.id)
            .order_by(TMSAction.created_at.desc())
        ).all()
    )
    customer_pii = None
    if reveal_pii:
        customer_pii = {
            "customer_name": ship.customer_name,
            "customer_phone": ship.customer_phone,
            "address_line1": ship.address_line1,
            "address_landmark": ship.address_landmark,
        }
        TimelineRepository(db).record(
            shipment_id=ship.id,
            event_type="PII_VIEWED",
            actor=TimelineActor.HUMAN_AGENT,
            summary=f"ADMIN '{user.email}' accessed customer contact details.",
            details={"viewer_email": user.email, "role": user.role},
        )
        db.commit()
    timeline = TimelineRepository(db).list_for_shipment(ship.id)

    return ShipmentDetailResponse(
        shipment=ShipmentRead.model_validate(ship),
        brand_name=brand.brand_name if brand else "Unknown",
        pii_revealed=reveal_pii,
        customer_pii=customer_pii,
        ndr_events=[NDREventRead.model_validate(e) for e in ndrs],
        conversation=ConversationRead.model_validate(conv) if conv else None,
        messages=[MessageRead.model_validate(m) for m in messages],
        tms_actions=[TMSActionRead.model_validate(a) for a in actions],
        timeline=[ShipmentTimelineEventRead.model_validate(t) for t in timeline],
    )
