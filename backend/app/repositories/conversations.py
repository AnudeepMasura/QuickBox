"""Data access for conversations and their messages."""

import uuid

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

    async def add_message(
        self, conversation_id: uuid.UUID, *, sender: MessageSender, body: str
    ) -> None:
        self._session.add(Message(conversation_id=conversation_id, sender=sender, body=body))
        await self._session.flush()
