"""OpsUser model for role-based authentication to the Dellivery NDR operations console."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class OpsUser(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Authenticated operations desk user (VIEWER, OPERATOR, or ADMIN)."""

    __tablename__ = "ops_users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('VIEWER', 'OPERATOR', 'ADMIN')",
            name="ck_ops_users_role",
        ),
    )

    email: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="OPERATOR")
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
