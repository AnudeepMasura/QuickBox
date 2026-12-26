"""The customer's side of a conversation (Phase 8): read it and write to it through
the signed chat link (app/security/chat_links.py).

This service only stores what the customer types. Answering is ConversationService's
job: the API runs its drain() in the background after each message, and the
worker's recover() answers anything that run missed.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, NdrCase
from app.models.enums import CaseStatus, ConversationHandler, MessageSender
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.chat import ChatConversationOut, ChatMessageOut, ChatStatus
from app.security.chat_links import ChatLinkSigner
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.outreach_templates import FALLBACK_LANGUAGE

logger = logging.getLogger(__name__)

# SYSTEM messages are desk notes: never shown to the customer.
CUSTOMER_VISIBLE_SENDERS = (MessageSender.CUSTOMER, MessageSender.BOT, MessageSender.DESK)
# Far more than a rescue takes; keeps a runaway conversation's answer small.
DEFAULT_MESSAGE_LIMIT = 200


class ChatLinkNotFoundError(Exception):
    """No link, one we did not sign, or one for no conversation: all look the same."""


class ChatLinkExpiredError(Exception):
    pass


class ChatRateLimitedError(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("too many chat messages")
        self.retry_after = retry_after


@dataclass(frozen=True)
class OpenChat:
    """A conversation the caller may write to: open() makes one after checking the
    chat link; EvaluatorService after finding an evaluator tenant's conversation."""

    conversation_id: uuid.UUID


class CustomerChatService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        links: ChatLinkSigner,
        link_ttl: timedelta,
        rate_limit: ChatRateLimit,
        message_limit: int = DEFAULT_MESSAGE_LIMIT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._links = links
        self._link_ttl = link_ttl
        self._rate_limit = rate_limit
        self._message_limit = message_limit
        self._clock = clock

    async def open(self, token: str | None) -> OpenChat:
        # The signature is checked before the database: a made-up link costs one HMAC.
        conversation_id = self._links.conversation_for(token) if token else None
        if conversation_id is None:
            raise ChatLinkNotFoundError
        async with self._sessions() as session:
            opened_at = await session.scalar(
                select(Conversation.created_at).where(Conversation.id == conversation_id)
            )
        if opened_at is None:
            raise ChatLinkNotFoundError
        if self._clock() >= opened_at + self._link_ttl:
            raise ChatLinkExpiredError
        return OpenChat(conversation_id)

    async def view(self, chat: OpenChat) -> ChatConversationOut:
        async with self._sessions() as session:
            query = (
                select(Conversation, NdrCase)
                .join(NdrCase, NdrCase.id == Conversation.case_id)
                .where(Conversation.id == chat.conversation_id)
            )
            conversation, case = (await session.execute(query)).one()
            suppressed = await SuppressionRepository(session).is_suppressed(
                case.customer_phone_hash
            )
            messages = await ConversationRepository(session).latest_messages(
                chat.conversation_id, senders=CUSTOMER_VISIBLE_SENDERS, limit=self._message_limit
            )
        return ChatConversationOut(
            language=conversation.language or FALLBACK_LANGUAGE,
            brand=case.brand,
            status=_status(conversation, case, suppressed=suppressed),
            messages=[
                ChatMessageOut(sender=m.sender.value, body=m.body, sent_at=m.created_at)
                for m in messages
            ],
        )

    async def send(self, chat: OpenChat, text: str) -> int:
        """Store the customer's message (already validated by ChatMessageIn); its id."""
        retry_after = await self._rate_limit.reserve(chat.conversation_id)
        if retry_after is not None:
            raise ChatRateLimitedError(retry_after)
        async with self._sessions.begin() as session:
            # Wait out a bot or desk answer being stored (they hold the row FOR UPDATE)
            # before taking a message id: a STOP then always sorts after an answer
            # decided without it. KEY SHARE: customer messages never wait on each other.
            await session.execute(
                select(Conversation.id)
                .where(Conversation.id == chat.conversation_id)
                .with_for_update(key_share=True)
            )
            message = await ConversationRepository(session).add_message(
                chat.conversation_id, sender=MessageSender.CUSTOMER, body=text
            )
            return message.id


async def answer_in_background(
    conversations: ConversationService, conversation_id: uuid.UUID
) -> None:
    """Runs after the response is sent: a failure here can only be logged. The
    message is stored already, so the worker's recover() answers it later."""
    try:
        await conversations.drain(conversation_id)
    except Exception:
        logger.exception(
            "answering a chat message failed; recovery will retry",
            extra={"conversation_id": str(conversation_id)},
        )


def _status(conversation: Conversation, case: NdrCase, *, suppressed: bool) -> ChatStatus:
    if case.status is CaseStatus.CLOSED or suppressed:
        return ChatStatus.CLOSED
    if conversation.handler is ConversationHandler.DESK or case.status is CaseStatus.HANDED_OFF:
        return ChatStatus.DESK
    return ChatStatus.BOT
