"""Shipment read service and conversation persistence foundation (no AI chatbot yet)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.exceptions import CustomerOptedOutError, NotFoundError
from app.models.conversation import Conversation
from app.models.enums import (
    ConversationChannel,
    MessageDirection,
    MessageSenderType,
    TimelineActor,
)
from app.models.message import Message
from app.models.shipment import Shipment
from app.models.timeline_event import ShipmentTimelineEvent
from app.models.tms_action import TMSAction
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.ndr_repository import NDREventRepository
from app.repositories.shipment_repository import ShipmentRepository
from app.repositories.timeline_repository import TimelineRepository
from app.repositories.tms_action_repository import TMSActionRepository
from app.security.pii import default_pii_redactor


class ShipmentService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.shipments = ShipmentRepository(session)
        self.timeline = TimelineRepository(session)
        self.actions = TMSActionRepository(session)
        self.ndr_events = NDREventRepository(session)
        self.conversations = ConversationRepository(session)

    def get_by_awb(self, awb: str) -> Shipment:
        shipment = self.shipments.get_by_awb(awb)
        if shipment is None:
            raise NotFoundError(f"Shipment '{awb}' not found.")
        return shipment

    def list_shipments(
        self,
        *,
        status: str | None = None,
        opted_out: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Shipment]:
        return self.shipments.list_shipments(
            status=status,
            opted_out=opted_out,
            limit=limit,
            offset=offset,
        )

    def get_timeline(self, awb: str) -> list[ShipmentTimelineEvent]:
        shipment = self.get_by_awb(awb)
        return self.timeline.list_for_shipment(shipment.id)

    def get_actions(self, awb: str) -> list[TMSAction]:
        shipment = self.get_by_awb(awb)
        return self.actions.list_for_shipment(shipment.id)

    def create_or_get_conversation(
        self,
        *,
        ndr_id: str,
        channel: ConversationChannel = ConversationChannel.WHATSAPP,
    ) -> Conversation:
        ndr_event = self.ndr_events.get_by_ndr_id(ndr_id)
        if ndr_event is None:
            raise NotFoundError(f"NDR event '{ndr_id}' not found.")
        existing = self.conversations.get_by_ndr_and_channel(ndr_event.id, channel.value)
        if existing is not None:
            return existing
        conversation = Conversation(
            shipment_id=ndr_event.shipment_id,
            ndr_event_id=ndr_event.id,
            channel=channel.value,
        )
        self.conversations.add_conversation(conversation)
        self.timeline.record(
            shipment_id=ndr_event.shipment_id,
            ndr_event_id=ndr_event.id,
            event_type="CONVERSATION_CREATED",
            actor=TimelineActor.SYSTEM,
            summary=f"Created {channel.value} conversation record.",
            details={"conversation_id": str(conversation.id), "channel": channel.value},
        )
        self.session.commit()
        return conversation

    def append_message(
        self,
        *,
        conversation_id: uuid.UUID,
        direction: MessageDirection,
        sender_type: MessageSenderType,
        content: str,
        detected_language: str | None = None,
        external_message_id: str | None = None,
    ) -> Message:
        conversation = self.conversations.get_by_id(conversation_id)
        if conversation is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found.")
        shipment = self.shipments.get_by_id(conversation.shipment_id)
        if shipment is None:
            raise NotFoundError("Associated shipment not found.")
        # Enforce legal STOP rule: block outbound non-system messages to opted-out customers.
        if (
            shipment.opted_out
            and direction == MessageDirection.OUTBOUND
            and sender_type != MessageSenderType.SYSTEM
        ):
            raise CustomerOptedOutError(
                "Cannot send outbound message: customer has opted out (STOP).",
                details={"awb": shipment.awb},
            )
        content_redacted = default_pii_redactor.redact_customer_context(
            name=shipment.customer_name,
            phone=shipment.customer_phone,
            address_line1=shipment.address_line1,
            landmark=shipment.address_landmark,
            text=content,
        )
        message = Message(
            conversation_id=conversation.id,
            direction=direction.value,
            sender_type=sender_type.value,
            content_redacted=content_redacted,
            detected_language=detected_language,
            external_message_id=external_message_id,
            sent_at=datetime.now(UTC),
        )
        self.conversations.add_message(message)
        if direction == MessageDirection.INBOUND:
            conversation.last_customer_message_at = message.sent_at
            if detected_language:
                conversation.detected_language = detected_language
        self.session.commit()
        return message
