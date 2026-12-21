"""Automated NDR intake and single-reminder background workers."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError
from app.integrations.llm.contracts import LLMProvider
from app.integrations.tms.contracts import TMSClient
from app.models.conversation import Conversation
from app.models.enums import AgentState, ConversationChannel, NDRProcessingStatus
from app.models.ndr_event import NDREvent
from app.models.shipment import Shipment
from app.services.conversation_engine import ConversationEngine
from app.services.ndr_ingestion_service import NDRIngestionService
from app.services.tms_action_service import TMSActionService

logger = logging.getLogger(__name__)


@dataclass
class AutoIntakeSummary:
    events_created: int = 0
    events_skipped_duplicate: int = 0
    conversations_started: int = 0
    skipped_opted_out: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class ReminderWorkerSummary:
    checked: int = 0
    reminders_sent: int = 0
    escalated_no_reply: int = 0
    skipped_not_due: int = 0
    errors: list[str] = field(default_factory=list)


def run_auto_intake(
    db: Session,
    tms_client: TMSClient,
    llm_provider: LLMProvider,
    *,
    action_service: TMSActionService | None = None,
    timezone: str = "Asia/Kolkata",
    max_pages: int = 1,
    page_size: int = 50,
    start_conversations: bool = True,
) -> AutoIntakeSummary:
    """Poll TMS NDR events and automatically start outreach for open uncontacted NDRs."""
    summary = AutoIntakeSummary()
    ingestion = NDRIngestionService(db, tms_client)
    sync_res = ingestion.sync_all_pages(start_page=1, page_size=page_size, max_pages=max_pages)
    summary.events_created = sync_res.events_created
    summary.events_skipped_duplicate = sync_res.events_skipped_duplicate

    if not start_conversations:
        return summary

    engine = ConversationEngine(
        db,
        llm_provider,
        action_service=action_service,
        timezone=timezone,
    )
    open_events = db.scalars(
        select(NDREvent)
        .where(NDREvent.processing_status == NDRProcessingStatus.NEW.value)
        .order_by(NDREvent.attempted_at.desc())
        .limit(100)
    ).all()

    for ndr_evt in open_events:
        shipment = db.get(Shipment, ndr_evt.shipment_id)
        if shipment is None:
            continue
        if shipment.opted_out:
            summary.skipped_opted_out += 1
            continue
        existing = db.scalar(
            select(Conversation).where(
                Conversation.ndr_event_id == ndr_evt.id,
                Conversation.channel == ConversationChannel.WHATSAPP.value,
            )
        )
        if existing is not None:
            continue
        try:
            engine.start_conversation(ndr_id=ndr_evt.ndr_id, channel=ConversationChannel.WHATSAPP)
            summary.conversations_started += 1
        except ConflictError:
            summary.skipped_opted_out += 1
        except Exception as exc:
            logger.warning(
                "Auto-intake failed starting conversation",
                extra={"ndr_id": ndr_evt.ndr_id, "error_type": type(exc).__name__},
            )
            summary.errors.append(f"{ndr_evt.ndr_id}: {type(exc).__name__}")
    return summary


def run_due_reminders(
    db: Session,
    llm_provider: LLMProvider,
    *,
    action_service: TMSActionService | None = None,
    timezone: str = "Asia/Kolkata",
    delay_minutes: int = 120,
    now: datetime | None = None,
) -> ReminderWorkerSummary:
    """Send at most one reminder after delay_minutes of silence, then escalate to ops."""
    summary = ReminderWorkerSummary()
    ref_now = now or datetime.now(UTC)
    cutoff = ref_now - timedelta(minutes=delay_minutes)
    engine = ConversationEngine(
        db,
        llm_provider,
        action_service=action_service,
        timezone=timezone,
    )

    eligible_states = (
        AgentState.GREETED.value,
        AgentState.COLLECTING_INFO.value,
        AgentState.AWAITING_CONFIRMATION.value,
        AgentState.REMINDER_SENT.value,
    )
    conversations = db.scalars(
        select(Conversation).where(Conversation.agent_state.in_(eligible_states))
    ).all()

    for conv in conversations:
        summary.checked += 1
        last_activity = conv.last_customer_message_at or conv.first_contacted_at or conv.created_at
        if last_activity is None:
            summary.skipped_not_due += 1
            continue
        # Normalize naive SQLite datetimes as UTC for consistent comparison.
        if last_activity.tzinfo is None:
            last_activity = last_activity.replace(tzinfo=UTC)
        if conv.reminder_count >= 1 and conv.updated_at is not None:
            upd = conv.updated_at.replace(tzinfo=UTC) if conv.updated_at.tzinfo is None else conv.updated_at
            last_activity = max(last_activity, upd)
        if last_activity > cutoff:
            summary.skipped_not_due += 1
            continue
        try:
            res = engine.send_reminder(conv.id)
            if res.decision == "REMINDER_SENT":
                summary.reminders_sent += 1
            elif res.decision == "ESCALATED_NO_REPLY":
                summary.escalated_no_reply += 1
        except ConflictError:
            summary.skipped_not_due += 1
        except Exception as exc:
            logger.warning(
                "Reminder worker failed on conversation",
                extra={"conversation_id": str(conv.id), "error_type": type(exc).__name__},
            )
            summary.errors.append(f"{conv.id}: {type(exc).__name__}")
    return summary
