"""Data access for conversations and their messages."""

import uuid
from collections.abc import Collection

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseStatus, Language, MessageSender


class ConversationRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def open(self, case_id: uuid.UUID, *, language: Language) -> Conversation:
        """Start the case's conversation (one per case: unique). The opener is sent
        separately, through send_bot_message() like every bot message."""
        conversation = Conversation(case_id=case_id, language=language)
        self._session.add(conversation)
        await self._session.flush()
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

    async def unhandled_customer_texts(self, conversation_id: uuid.UUID) -> list[str]:
        """Every customer message after `last_handled_message_id`, oldest first."""
        handled = (
            select(Conversation.last_handled_message_id)
            .where(Conversation.id == conversation_id)
            .scalar_subquery()
        )
        query = (
            select(Message.body)
            .where(
                Message.conversation_id == conversation_id,
                Message.sender == MessageSender.CUSTOMER,
                Message.id > func.coalesce(handled, 0),
            )
            .order_by(Message.id)
        )
        return list((await self._session.scalars(query)).all())

    async def add_message(
        self,
        conversation_id: uuid.UUID,
        *,
        sender: MessageSender,
        body: str,
        author_id: uuid.UUID | None = None,
    ) -> Message:
        """Flushed, so the returned message has its id (its place in the conversation).

        `author_id`: the ops user behind a desk message or a note on a desk action.
        Also moves the conversation to the top of the desk list.
        """
        message = Message(
            conversation_id=conversation_id, sender=sender, body=body, author_id=author_id
        )
        self._session.add(message)
        await self._session.flush()
        # now() is the transaction's time, the same the message's created_at got.
        await self._session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_message_at=func.now())
        )
        return message

    async def latest_messages(
        self, conversation_id: uuid.UUID, *, senders: Collection[MessageSender], limit: int
    ) -> list[Message]:
        """The newest `limit` messages from `senders`, oldest first."""
        query = (
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.sender.in_(senders))
            .order_by(Message.id.desc())
            .limit(limit)
        )
        newest_first = list((await self._session.scalars(query)).all())
        return newest_first[::-1]

    async def for_awb(self, awb: str) -> list[tuple[uuid.UUID, CaseStatus]]:
        """Each conversation about the shipment (one per NDR), newest first."""
        query = (
            select(Conversation.id, NdrCase.status)
            .join(NdrCase, NdrCase.id == Conversation.case_id)
            .where(NdrCase.awb == awb)
            .order_by(Conversation.created_at.desc(), Conversation.id)
        )
        return [(row.id, row.status) for row in await self._session.execute(query)]
