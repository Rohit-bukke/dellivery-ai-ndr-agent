"""Initial Phase 2 schema for shipments, NDRs, conversations, TMS actions, and brand configs.

Revision ID: 20261221_0001
Revises:
Create Date: 2026-12-21 04:05:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261221_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "brand_configurations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("default_language", sa.String(length=16), nullable=False),
        sa.Column("allow_prepaid_switch", sa.Boolean(), nullable=False),
        sa.Column("allow_discounts", sa.Boolean(), nullable=False),
        sa.Column("allow_refund_promises", sa.Boolean(), nullable=False),
        sa.Column("max_reattempt_days", sa.Integer(), nullable=False),
        sa.Column("no_sunday_delivery", sa.Boolean(), nullable=False),
        sa.Column("allowed_slots", JSON_TYPE, nullable=False),
        sa.Column("max_reminders", sa.Integer(), nullable=False),
        sa.Column("cost_alert_threshold_inr", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("metadata_json", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "max_reattempt_days >= 1 AND max_reattempt_days <= 3",
            name="ck_brand_max_reattempt_days",
        ),
        sa.CheckConstraint(
            "max_reminders >= 0 AND max_reminders <= 3",
            name="ck_brand_max_reminders",
        ),
        sa.CheckConstraint(
            "cost_alert_threshold_inr >= 0",
            name="ck_brand_cost_threshold_nonneg",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_brand_configurations_brand_name",
        "brand_configurations",
        ["brand_name"],
        unique=True,
    )
    op.create_index("ix_brand_configurations_slug", "brand_configurations", ["slug"], unique=True)

    op.create_table(
        "shipments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("payment_mode", sa.String(length=16), nullable=False),
        sa.Column("cod_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("current_status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("customer_name", sa.String(length=160), nullable=False),
        sa.Column("customer_phone_hash", sa.String(length=64), nullable=False),
        sa.Column("customer_phone", sa.String(length=32), nullable=False),
        sa.Column("preferred_language", sa.String(length=16), nullable=True),
        sa.Column("opted_out", sa.Boolean(), nullable=False),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("address_line1", sa.String(length=300), nullable=False),
        sa.Column("address_landmark", sa.String(length=200), nullable=True),
        sa.Column("address_city", sa.String(length=100), nullable=False),
        sa.Column("address_pincode", sa.String(length=12), nullable=False),
        sa.Column("items_json", JSON_TYPE, nullable=False),
        sa.Column("latest_ndr_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("cod_amount >= 0", name="ck_shipment_cod_amount_nonneg"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_shipment_attempt_count_nonneg"),
        sa.CheckConstraint("payment_mode IN ('COD', 'PREPAID')", name="ck_shipment_payment_mode"),
        sa.CheckConstraint(
            "current_status IN ('NDR_OPEN', 'REATTEMPT_SCHEDULED', 'ADDRESS_UPDATED', "
            "'PREPAID_LINK_SENT', 'RTO_MARKED', 'OPTED_OUT', 'ESCALATED')",
            name="ck_shipment_status",
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["brand_configurations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shipments_awb", "shipments", ["awb"], unique=True)
    op.create_index("ix_shipments_brand_id", "shipments", ["brand_id"], unique=False)
    op.create_index("ix_shipments_current_status", "shipments", ["current_status"], unique=False)
    op.create_index(
        "ix_shipments_customer_phone_hash", "shipments", ["customer_phone_hash"], unique=False
    )
    op.create_index("ix_shipments_opted_out", "shipments", ["opted_out"], unique=False)
    op.create_index("ix_shipments_address_city", "shipments", ["address_city"], unique=False)
    op.create_index("ix_shipments_address_pincode", "shipments", ["address_pincode"], unique=False)
    op.create_index("ix_shipments_latest_ndr_at", "shipments", ["latest_ndr_at"], unique=False)
    op.create_index(
        "ix_shipments_brand_status", "shipments", ["brand_id", "current_status"], unique=False
    )
    op.create_index(
        "ix_shipments_opted_out_status",
        "shipments",
        ["opted_out", "current_status"],
        unique=False,
    )

    op.create_table(
        "ndr_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ndr_id", sa.String(length=64), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("reason_code", sa.String(length=48), nullable=False),
        sa.Column("courier_remark", sa.Text(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingestion_source", sa.String(length=16), nullable=False),
        sa.Column("processing_status", sa.String(length=24), nullable=False),
        sa.Column("raw_payload_redacted", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("attempt_no >= 1", name="ck_ndr_attempt_no_pos"),
        sa.CheckConstraint(
            "reason_code IN ('CUSTOMER_NOT_REACHABLE', 'ADDRESS_ISSUE', "
            "'FUTURE_DELIVERY_REQUESTED', 'CUSTOMER_REFUSED', 'COD_NOT_READY')",
            name="ck_ndr_reason_code",
        ),
        sa.CheckConstraint(
            "processing_status IN ('NEW', 'IN_PROGRESS', 'RESOLVED', 'ESCALATED', 'OPTED_OUT')",
            name="ck_ndr_processing_status",
        ),
        sa.CheckConstraint(
            "ingestion_source IN ('POLL', 'WEBHOOK', 'MANUAL')",
            name="ck_ndr_ingestion_source",
        ),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ndr_events_ndr_id", "ndr_events", ["ndr_id"], unique=True)
    op.create_index("ix_ndr_events_shipment_id", "ndr_events", ["shipment_id"], unique=False)
    op.create_index("ix_ndr_events_reason_code", "ndr_events", ["reason_code"], unique=False)
    op.create_index("ix_ndr_events_attempted_at", "ndr_events", ["attempted_at"], unique=False)
    op.create_index(
        "ix_ndr_events_processing_status", "ndr_events", ["processing_status"], unique=False
    )
    op.create_index(
        "ix_ndr_events_status_attempted_at",
        "ndr_events",
        ["processing_status", "attempted_at"],
        unique=False,
    )
    op.create_index(
        "ix_ndr_events_shipment_attempt",
        "ndr_events",
        ["shipment_id", "attempt_no"],
        unique=False,
    )

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("ndr_event_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("reminder_count", sa.Integer(), nullable=False),
        sa.Column("taken_over_by", sa.String(length=120), nullable=True),
        sa.Column("taken_over_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_cost_inr", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("resolved_outcome", sa.String(length=48), nullable=True),
        sa.Column("last_customer_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("reminder_count >= 0", name="ck_conversation_reminder_count_nonneg"),
        sa.CheckConstraint("total_cost_inr >= 0", name="ck_conversation_cost_nonneg"),
        sa.CheckConstraint(
            "channel IN ('WHATSAPP', 'SMS', 'WEB', 'VOICE')",
            name="ck_conversation_channel",
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'WAITING_CUSTOMER', 'REMINDER_SENT', "
            "'HUMAN_TAKEOVER', 'RESOLVED', 'OPTED_OUT', 'CLOSED')",
            name="ck_conversation_status",
        ),
        sa.ForeignKeyConstraint(["ndr_event_id"], ["ndr_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ndr_event_id", "channel", name="uq_conversations_ndr_channel"),
    )
    op.create_index("ix_conversations_shipment_id", "conversations", ["shipment_id"], unique=False)
    op.create_index(
        "ix_conversations_ndr_event_id", "conversations", ["ndr_event_id"], unique=False
    )
    op.create_index("ix_conversations_status", "conversations", ["status"], unique=False)
    op.create_index(
        "ix_conversations_status_updated",
        "conversations",
        ["status", "updated_at"],
        unique=False,
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("sender_type", sa.String(length=24), nullable=False),
        sa.Column("content_redacted", sa.Text(), nullable=False),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("external_message_id", sa.String(length=120), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("cost_inr", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("metadata_json", JSON_TYPE, nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "direction IN ('INBOUND', 'OUTBOUND', 'SYSTEM')",
            name="ck_message_direction",
        ),
        sa.CheckConstraint(
            "sender_type IN ('CUSTOMER', 'AI_AGENT', 'HUMAN_AGENT', 'SYSTEM')",
            name="ck_message_sender_type",
        ),
        sa.CheckConstraint("token_count >= 0", name="ck_message_token_count_nonneg"),
        sa.CheckConstraint("cost_inr >= 0", name="ck_message_cost_nonneg"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_message_id", name="uq_messages_external_message_id"),
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"], unique=False)
    op.create_index(
        "ix_messages_conversation_sent_at",
        "messages",
        ["conversation_id", "sent_at"],
        unique=False,
    )

    op.create_table(
        "tms_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("ndr_event_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("request_payload_redacted", JSON_TYPE, nullable=False),
        sa.Column("response_payload_redacted", JSON_TYPE, nullable=True),
        sa.Column("external_action_id", sa.String(length=128), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_http_status", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action_type IN ('REATTEMPT', 'ADDRESS_UPDATE', 'PREPAID_LINK', "
            "'MARK_RTO', 'OPT_OUT')",
            name="ck_tms_action_type",
        ),
        sa.CheckConstraint(
            "state IN ('PENDING', 'CONFIRMED', 'FAILED', 'UNKNOWN')",
            name="ck_tms_action_state",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_tms_action_attempt_count_nonneg"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ndr_event_id"], ["ndr_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tms_actions_shipment_id", "tms_actions", ["shipment_id"], unique=False)
    op.create_index("ix_tms_actions_ndr_event_id", "tms_actions", ["ndr_event_id"], unique=False)
    op.create_index(
        "ix_tms_actions_conversation_id", "tms_actions", ["conversation_id"], unique=False
    )
    op.create_index("ix_tms_actions_action_type", "tms_actions", ["action_type"], unique=False)
    op.create_index("ix_tms_actions_state", "tms_actions", ["state"], unique=False)
    op.create_index(
        "ix_tms_actions_idempotency_key", "tms_actions", ["idempotency_key"], unique=True
    )
    op.create_index(
        "ix_tms_actions_external_action_id",
        "tms_actions",
        ["external_action_id"],
        unique=False,
    )
    op.create_index(
        "ix_tms_actions_state_next_retry",
        "tms_actions",
        ["state", "next_retry_at"],
        unique=False,
    )
    op.create_index(
        "ix_tms_actions_shipment_type_state",
        "tms_actions",
        ["shipment_id", "action_type", "state"],
        unique=False,
    )

    op.create_table(
        "shipment_timeline_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("ndr_event_id", sa.Uuid(), nullable=True),
        sa.Column("tms_action_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", JSON_TYPE, nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actor IN ('SYSTEM', 'TMS', 'CUSTOMER', 'HUMAN_AGENT', 'AI_AGENT')",
            name="ck_timeline_actor",
        ),
        sa.ForeignKeyConstraint(["ndr_event_id"], ["ndr_events.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tms_action_id"], ["tms_actions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_shipment_timeline_events_shipment_id",
        "shipment_timeline_events",
        ["shipment_id"],
        unique=False,
    )
    op.create_index(
        "ix_shipment_timeline_events_ndr_event_id",
        "shipment_timeline_events",
        ["ndr_event_id"],
        unique=False,
    )
    op.create_index(
        "ix_shipment_timeline_events_tms_action_id",
        "shipment_timeline_events",
        ["tms_action_id"],
        unique=False,
    )
    op.create_index(
        "ix_shipment_timeline_events_event_type",
        "shipment_timeline_events",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        "ix_shipment_timeline_events_occurred_at",
        "shipment_timeline_events",
        ["occurred_at"],
        unique=False,
    )
    op.create_index(
        "ix_timeline_shipment_occurred",
        "shipment_timeline_events",
        ["shipment_id", "occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("shipment_timeline_events")
    op.drop_table("tms_actions")
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("ndr_events")
    op.drop_table("shipments")
    op.drop_table("brand_configurations")
