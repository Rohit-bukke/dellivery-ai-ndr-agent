"""Shipment model representing a delivery shipment keyed by AWB."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType
from app.models.enums import PaymentMode, ShipmentStatus

if TYPE_CHECKING:
    from app.models.brand_configuration import BrandConfiguration
    from app.models.conversation import Conversation
    from app.models.ndr_event import NDREvent
    from app.models.timeline_event import ShipmentTimelineEvent
    from app.models.tms_action import TMSAction


class Shipment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Canonical shipment record synced from TMS NDR events."""

    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint("cod_amount >= 0", name="ck_shipment_cod_amount_nonneg"),
        CheckConstraint("attempt_count >= 0", name="ck_shipment_attempt_count_nonneg"),
        CheckConstraint(
            "payment_mode IN ('COD', 'PREPAID')",
            name="ck_shipment_payment_mode",
        ),
        CheckConstraint(
            "current_status IN ('NDR_OPEN', 'REATTEMPT_SCHEDULED', 'ADDRESS_UPDATED', "
            "'PREPAID_LINK_SENT', 'RTO_MARKED', 'OPTED_OUT', 'ESCALATED')",
            name="ck_shipment_status",
        ),
        Index("ix_shipments_brand_status", "brand_id", "current_status"),
        Index("ix_shipments_opted_out_status", "opted_out", "current_status"),
    )

    awb: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("brand_configurations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=PaymentMode.COD.value,
    )
    cod_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    current_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ShipmentStatus.NDR_OPEN.value,
        index=True,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Customer fields — never write raw values to application logs or external AI calls.
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    customer_phone_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    customer_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Delivery address — validate pincode via TMS before mutation.
    address_line1: Mapped[str] = mapped_column(String(300), nullable=False)
    address_landmark: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address_city: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    address_pincode: Mapped[str] = mapped_column(String(12), nullable=False, index=True)

    items_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    latest_ndr_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    brand: Mapped[BrandConfiguration] = relationship(back_populates="shipments")
    ndr_events: Mapped[list[NDREvent]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
    )
    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
    )
    tms_actions: Mapped[list[TMSAction]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
    )
    timeline_events: Mapped[list[ShipmentTimelineEvent]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentTimelineEvent.occurred_at.asc()",
    )
