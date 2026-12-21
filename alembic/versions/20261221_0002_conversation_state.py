"""Add conversation state-machine, validation, escalation, and optimistic-locking columns.

Revision ID: 20261221_0002
Revises: 20261221_0001
Create Date: 2026-12-21 04:20:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261221_0002"
down_revision: str | None = "20261221_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(
            sa.Column("agent_state", sa.String(length=40), nullable=False, server_default="INIT")
        )
        batch_op.add_column(
            sa.Column("pending_action_type", sa.String(length=32), nullable=True)
        )
        batch_op.add_column(sa.Column("pending_payload_json", JSON_TYPE, nullable=True))
        batch_op.add_column(
            sa.Column(
                "validation_errors_json",
                JSON_TYPE,
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch_op.add_column(sa.Column("last_intent", sa.String(length=48), nullable=True))
        batch_op.add_column(sa.Column("last_decision", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("escalation_reason", sa.String(length=160), nullable=True))
        batch_op.add_column(sa.Column("ai_provider", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("state_version", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("first_contacted_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            "ck_conversation_state_version_pos",
            "state_version >= 1",
        )
        batch_op.create_check_constraint(
            "ck_conversation_agent_state",
            "agent_state IN ('INIT', 'GREETED', 'COLLECTING_INFO', 'AWAITING_CONFIRMATION', "
            "'EXECUTING_ACTION', 'RESOLVED', 'REMINDER_SENT', 'ESCALATED', "
            "'OPTED_OUT', 'CLOSED_POLITELY', 'HUMAN_TAKEOVER')",
        )
        batch_op.create_index("ix_conversations_agent_state", ["agent_state"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_index("ix_conversations_agent_state")
        batch_op.drop_constraint("ck_conversation_agent_state", type_="check")
        batch_op.drop_constraint("ck_conversation_state_version_pos", type_="check")
        batch_op.drop_column("resolved_at")
        batch_op.drop_column("first_contacted_at")
        batch_op.drop_column("state_version")
        batch_op.drop_column("ai_provider")
        batch_op.drop_column("escalation_reason")
        batch_op.drop_column("last_decision")
        batch_op.drop_column("last_intent")
        batch_op.drop_column("validation_errors_json")
        batch_op.drop_column("pending_payload_json")
        batch_op.drop_column("pending_action_type")
        batch_op.drop_column("agent_state")
