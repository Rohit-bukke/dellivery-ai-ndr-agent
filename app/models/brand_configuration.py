"""BrandConfiguration model storing per-brand NDR policy knobs."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, CheckConstraint, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.shipment import Shipment


class BrandConfiguration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-brand configuration for NDR rescue policies and cost guardrails."""

    __tablename__ = "brand_configurations"
    __table_args__ = (
        CheckConstraint(
            "max_reattempt_days >= 1 AND max_reattempt_days <= 3",
            name="ck_brand_max_reattempt_days",
        ),
        CheckConstraint("max_reminders >= 0 AND max_reminders <= 3", name="ck_brand_max_reminders"),
        CheckConstraint("cost_alert_threshold_inr >= 0", name="ck_brand_cost_threshold_nonneg"),
    )

    brand_name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    allow_prepaid_switch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_discounts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_refund_promises: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_reattempt_days: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    no_sunday_delivery: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allowed_slots: Mapped[list[str]] = mapped_column(
        JSONType,
        nullable=False,
        default=lambda: ["morning", "afternoon", "evening"],
    )
    max_reminders: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tone: Mapped[str] = mapped_column(String(24), nullable=False, default="polite")
    allowed_actions: Mapped[list[str]] = mapped_column(
        JSONType,
        nullable=False,
        default=lambda: ["REATTEMPT", "ADDRESS_UPDATE", "PREPAID_LINK", "MARK_RTO"],
    )
    allowed_languages: Mapped[list[str]] = mapped_column(
        JSONType,
        nullable=False,
        default=lambda: ["en", "hi", "hinglish", "ta"],
    )
    cost_alert_threshold_inr: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("10.00"),
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)

    shipments: Mapped[list[Shipment]] = relationship(back_populates="brand")
