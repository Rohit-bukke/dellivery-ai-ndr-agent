"""Add ops_users table for operations console authentication and RBAC.

Revision ID: 20261221_0003
Revises: 20261221_0002
Create Date: 2026-12-21 04:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261221_0003"
down_revision: str | None = "20261221_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ops_users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column("full_name", sa.String(length=160), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('VIEWER', 'OPERATOR', 'ADMIN')", name="ck_ops_users_role"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ops_users_email", "ops_users", ["email"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_ops_users_email", table_name="ops_users")
    op.drop_table("ops_users")
