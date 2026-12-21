"""BrandConfiguration API routes (RBAC-protected)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import get_brand_service
from app.models.ops_user import OpsUser
from app.schemas.brand import BrandCreate, BrandRead, BrandUpdate
from app.security.auth import require_role
from app.services.brand_service import BrandService

router = APIRouter(prefix="/brands", tags=["brands"])


@router.get("", response_model=list[BrandRead])
def list_brands(
    active_only: bool = False,
    service: BrandService = Depends(get_brand_service),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> list[BrandRead]:
    return [BrandRead.model_validate(b) for b in service.list_brands(active_only=active_only)]


@router.post("", response_model=BrandRead, status_code=status.HTTP_201_CREATED)
def create_brand(
    body: BrandCreate,
    service: BrandService = Depends(get_brand_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> BrandRead:
    brand = service.create_brand(**body.model_dump())
    return BrandRead.model_validate(brand)


@router.get("/{brand_id}", response_model=BrandRead)
def get_brand(
    brand_id: uuid.UUID,
    service: BrandService = Depends(get_brand_service),
    _user: OpsUser = Depends(require_role("VIEWER", "OPERATOR", "ADMIN")),
) -> BrandRead:
    return BrandRead.model_validate(service.get_brand(brand_id))


@router.patch("/{brand_id}", response_model=BrandRead)
def update_brand(
    brand_id: uuid.UUID,
    body: BrandUpdate,
    service: BrandService = Depends(get_brand_service),
    _user: OpsUser = Depends(require_role("OPERATOR", "ADMIN")),
) -> BrandRead:
    brand = service.update_brand(brand_id, body.model_dump(exclude_unset=True))
    return BrandRead.model_validate(brand)
