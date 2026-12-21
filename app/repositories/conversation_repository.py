"""Repository for Conversation and Message persistence."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.conversation import Conversation
from app.models.message import Message
from app.repositories.base import BaseRepository


class ConversationRepository(BaseRepository):
    def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        return self.session.get(Conversation, conversation_id)

    def get_by_ndr_and_channel(self, ndr_event_id: uuid.UUID, channel: str) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.ndr_event_id == ndr_event_id,
            Conversation.channel == channel,
        )
        return self.session.scalar(stmt)

    def list_conversations(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .order_by(Conversation.updated_at.desc())
            .offset(offset)
            .limit(limit)
        )
        if status is not None:
            stmt = stmt.where(Conversation.status == status)
        return list(self.session.scalars(stmt).all())

    def add_conversation(self, conversation: Conversation) -> Conversation:
        self.session.add(conversation)
        self.session.flush()
        return conversation

    def add_message(self, message: Message) -> Message:
        self.session.add(message)
        self.session.flush()
        return message

    def list_messages(self, conversation_id: uuid.UUID) -> list[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.sent_at.asc(), Message.created_at.asc())
        )
        return list(self.session.scalars(stmt).all())
