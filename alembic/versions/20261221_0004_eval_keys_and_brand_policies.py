"""Add encrypted per-conversation TMS key and per-brand policy columns.

Revision ID: 20261221_0004
Revises: 20261221_0003
Create Date: 2026-12-21 14:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261221_0004"
down_revision: str | None = "20261221_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("tms_api_key_encrypted", sa.Text(), nullable=True),
    )
    op.add_column(
        "brand_configurations",
        sa.Column(
            "tone",
            sa.String(length=24),
            nullable=False,
            server_default="polite",
        ),
    )
    op.add_column(
        "brand_configurations",
        sa.Column(
            "allowed_actions",
            sa.JSON(),
            nullable=False,
            server_default='["REATTEMPT","ADDRESS_UPDATE","PREPAID_LINK","MARK_RTO"]',
        ),
    )
    op.add_column(
        "brand_configurations",
        sa.Column(
            "allowed_languages",
            sa.JSON(),
            nullable=False,
            server_default='["en","hi","hinglish","ta"]',
        ),
    )


def downgrade() -> None:
    op.drop_column("brand_configurations", "allowed_languages")
    op.drop_column("brand_configurations", "allowed_actions")
    op.drop_column("brand_configurations", "tone")
    op.drop_column("conversations", "tms_api_key_encrypted")
