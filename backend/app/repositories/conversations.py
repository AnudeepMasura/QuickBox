"""Data access for conversations and their messages."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message
from app.models.enums import Language, MessageSender


class ConversationRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def open(
        self, case_id: uuid.UUID, *, language: Language, first_message: str
    ) -> Conversation:
        """Start the case's conversation with our first message (one per case: unique)."""
        conversation = Conversation(case_id=case_id, language=language)
        self._session.add(conversation)
        await self._session.flush()
        await self.add_message(conversation.id, sender=MessageSender.BOT, body=first_message)
        return conversation

    async def next_unhandled_message(self, conversation_id: uuid.UUID) -> Message | None:
        """The oldest customer message after `last_handled_message_id`."""
        handled = (
            select(Conversation.last_handled_message_id)
            .where(Conversation.id == conversation_id)
            .scalar_subquery()
        )
        query = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.sender == MessageSender.CUSTOMER,
                Message.id > func.coalesce(handled, 0),
            )
            .order_by(Message.id)
            .limit(1)
        )
        return (await self._session.scalars(query)).one_or_none()

    async def add_message(
        self, conversation_id: uuid.UUID, *, sender: MessageSender, body: str
    ) -> Message:
        """Flushed, so the returned message has its id (its place in the conversation)."""
        message = Message(conversation_id=conversation_id, sender=sender, body=body)
        self._session.add(message)
        await self._session.flush()
        return message
