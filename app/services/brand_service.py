"""BrandConfiguration CRUD service."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.brand_configuration import BrandConfiguration
from app.repositories.brand_repository import BrandRepository


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "brand"


class BrandService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = BrandRepository(session)

    def list_brands(self, *, active_only: bool = False) -> list[BrandConfiguration]:
        return self.repo.list_all(active_only=active_only)

    def get_brand(self, brand_id: uuid.UUID) -> BrandConfiguration:
        brand = self.repo.get_by_id(brand_id)
        if brand is None:
            raise NotFoundError(f"Brand '{brand_id}' not found.")
        return brand

    def create_brand(
        self,
        *,
        brand_name: str,
        default_language: str = "en",
        allow_prepaid_switch: bool = True,
        max_reattempt_days: int = 3,
        no_sunday_delivery: bool = True,
        allowed_slots: list[str] | None = None,
        max_reminders: int = 1,
        tone: str = "polite",
        allowed_actions: list[str] | None = None,
        allowed_languages: list[str] | None = None,
        cost_alert_threshold_inr: Decimal = Decimal("10.00"),
        metadata_json: dict[str, Any] | None = None,
    ) -> BrandConfiguration:
        if self.repo.get_by_name(brand_name) is not None:
            raise ConflictError(f"Brand '{brand_name}' already exists.")
        brand = BrandConfiguration(
            brand_name=brand_name,
            slug=_slugify(brand_name),
            default_language=default_language,
            allow_prepaid_switch=allow_prepaid_switch,
            allow_discounts=False,
            allow_refund_promises=False,
            max_reattempt_days=max_reattempt_days,
            no_sunday_delivery=no_sunday_delivery,
            allowed_slots=allowed_slots or ["morning", "afternoon", "evening"],
            max_reminders=max_reminders,
            tone=tone,
            allowed_actions=allowed_actions
            or ["REATTEMPT", "ADDRESS_UPDATE", "PREPAID_LINK", "MARK_RTO"],
            allowed_languages=allowed_languages or ["en", "hi", "hinglish", "ta"],
            cost_alert_threshold_inr=cost_alert_threshold_inr,
            metadata_json=metadata_json or {},
        )
        self.repo.create(brand)
        self.session.commit()
        return brand

    def update_brand(self, brand_id: uuid.UUID, updates: dict[str, Any]) -> BrandConfiguration:
        brand = self.get_brand(brand_id)
        for key, value in updates.items():
            if value is not None and hasattr(brand, key):
                setattr(brand, key, value)
        self.session.commit()
        return brand
