"""Domain enums used across SQLAlchemy models, services, and schemas."""

from __future__ import annotations

from enum import StrEnum


class PaymentMode(StrEnum):
    COD = "COD"
    PREPAID = "PREPAID"


class NDRReasonCode(StrEnum):
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"


class ShipmentStatus(StrEnum):
    NDR_OPEN = "NDR_OPEN"
    REATTEMPT_SCHEDULED = "REATTEMPT_SCHEDULED"
    ADDRESS_UPDATED = "ADDRESS_UPDATED"
    PREPAID_LINK_SENT = "PREPAID_LINK_SENT"
    RTO_MARKED = "RTO_MARKED"
    OPTED_OUT = "OPTED_OUT"
    ESCALATED = "ESCALATED"


class NDRProcessingStatus(StrEnum):
    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"
    OPTED_OUT = "OPTED_OUT"


class IngestionSource(StrEnum):
    POLL = "POLL"
    WEBHOOK = "WEBHOOK"
    MANUAL = "MANUAL"


class ConversationChannel(StrEnum):
    WHATSAPP = "WHATSAPP"
    SMS = "SMS"
    WEB = "WEB"
    VOICE = "VOICE"


class ConversationStatus(StrEnum):
    OPEN = "OPEN"
    WAITING_CUSTOMER = "WAITING_CUSTOMER"
    REMINDER_SENT = "REMINDER_SENT"
    HUMAN_TAKEOVER = "HUMAN_TAKEOVER"
    RESOLVED = "RESOLVED"
    OPTED_OUT = "OPTED_OUT"
    CLOSED = "CLOSED"


class MessageDirection(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"
    SYSTEM = "SYSTEM"


class MessageSenderType(StrEnum):
    CUSTOMER = "CUSTOMER"
    AI_AGENT = "AI_AGENT"
    HUMAN_AGENT = "HUMAN_AGENT"
    SYSTEM = "SYSTEM"


class TMSActionType(StrEnum):
    REATTEMPT = "REATTEMPT"
    ADDRESS_UPDATE = "ADDRESS_UPDATE"
    PREPAID_LINK = "PREPAID_LINK"
    MARK_RTO = "MARK_RTO"
    OPT_OUT = "OPT_OUT"


class TMSActionState(StrEnum):
    """Durable state machine for external TMS mutation requests."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class TimelineActor(StrEnum):
    SYSTEM = "SYSTEM"
    TMS = "TMS"
    CUSTOMER = "CUSTOMER"
    HUMAN_AGENT = "HUMAN_AGENT"
    AI_AGENT = "AI_AGENT"


class AgentState(StrEnum):
    """Deterministic persisted states for the multilingual NDR conversation engine."""

    INIT = "INIT"
    GREETED = "GREETED"
    COLLECTING_INFO = "COLLECTING_INFO"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING_ACTION = "EXECUTING_ACTION"
    RESOLVED = "RESOLVED"
    REMINDER_SENT = "REMINDER_SENT"
    ESCALATED = "ESCALATED"
    OPTED_OUT = "OPTED_OUT"
    CLOSED_POLITELY = "CLOSED_POLITELY"
    HUMAN_TAKEOVER = "HUMAN_TAKEOVER"


class ConversationIntent(StrEnum):
    """Structured customer intent classes extracted across en/hi/hinglish/ta."""

    REATTEMPT = "REATTEMPT"
    ADDRESS_UPDATE = "ADDRESS_UPDATE"
    PREPAID = "PREPAID"
    RTO = "RTO"
    CONFIRM = "CONFIRM"
    REJECT = "REJECT"
    OPT_OUT = "OPT_OUT"
    ABUSE = "ABUSE"
    NO_PROMISE_DEMAND = "NO_PROMISE_DEMAND"
    OFF_TOPIC = "OFF_TOPIC"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    UNKNOWN = "UNKNOWN"
