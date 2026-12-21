"""Repository for BrandConfiguration persistence."""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select

from app.models.brand_configuration import BrandConfiguration
from app.repositories.base import BaseRepository


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "brand"


class BrandRepository(BaseRepository):
    def get_by_id(self, brand_id: uuid.UUID) -> BrandConfiguration | None:
        return self.session.get(BrandConfiguration, brand_id)

    def get_by_name(self, brand_name: str) -> BrandConfiguration | None:
        stmt = select(BrandConfiguration).where(BrandConfiguration.brand_name == brand_name)
        return self.session.scalar(stmt)

    def get_by_slug(self, slug: str) -> BrandConfiguration | None:
        stmt = select(BrandConfiguration).where(BrandConfiguration.slug == slug)
        return self.session.scalar(stmt)

    def list_all(self, *, active_only: bool = False) -> list[BrandConfiguration]:
        stmt = select(BrandConfiguration).order_by(BrandConfiguration.brand_name.asc())
        if active_only:
            stmt = stmt.where(BrandConfiguration.is_active.is_(True))
        return list(self.session.scalars(stmt).all())

    def create(self, brand: BrandConfiguration) -> BrandConfiguration:
        self.session.add(brand)
        self.session.flush()
        return brand

    def get_or_create_default(self, brand_name: str) -> BrandConfiguration:
        existing = self.get_by_name(brand_name)
        if existing is not None:
            return existing
        brand = BrandConfiguration(
            brand_name=brand_name,
            slug=_slugify(brand_name),
        )
        return self.create(brand)
