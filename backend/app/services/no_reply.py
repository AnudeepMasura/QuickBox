"""No reply: exactly one reminder, then the ops desk (R-04). Never spam.

Applies only while the customer has never written: silence in the middle of a
conversation belongs to the conversation flow (Phase 6). Timings are Q2's
proposed defaults (30 + 30 minutes), configurable.

The reminder is a send, so the opt-out list is checked again right before it
(K5). The hand-off sends the customer nothing; it leaves an internal note and
gives the conversation to the desk, so the bot stays silent from then on (R-31).
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    Language,
    MessageSender,
)
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.outreach_templates import FALLBACK_LANGUAGE, reminder

logger = logging.getLogger(__name__)

# Internal (sender "system"): shown to the desk, not a message to the customer.
HAND_OFF_NOTE = "No reply after one reminder: handed to the ops desk."
# Keeps one sweep short when the whole backlog falls due at once; the rest
# follow on the next sweep.
NO_REPLY_BATCH_SIZE = 200


class NoReplyResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    reminded: int = 0
    handed_off: int = 0
    suppressed: int = 0


class _Step(StrEnum):
    REMIND = "remind"
    HAND_OFF = "hand_off"


def _silent_bot_conversations() -> Select[tuple[Conversation, NdrCase]]:
    customer_wrote = exists().where(
        Message.conversation_id == Conversation.id, Message.sender == MessageSender.CUSTOMER
    )
    return (
        select(Conversation, NdrCase)
        .join(NdrCase, NdrCase.id == Conversation.case_id)
        .where(
            NdrCase.status == CaseStatus.IN_PROGRESS,
            Conversation.handler == ConversationHandler.BOT,
            ~customer_wrote,
        )
    )


class NoReplyService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        remind_after: timedelta,
        hand_off_after: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        batch_size: int = NO_REPLY_BATCH_SIZE,
    ) -> None:
        self._sessions = sessions
        self._remind_after = remind_after
        self._hand_off_after = hand_off_after
        self._clock = clock
        self._batch_size = batch_size

    async def sweep(self) -> NoReplyResult:
        now = self._clock()
        counts = {"reminded": 0, "handed_off": 0, "suppressed": 0}
        for step in _Step:
            for conversation_id in await self._due(step, now):
                try:
                    done = await self._apply(step, conversation_id, now)
                except Exception:
                    logger.exception(
                        "no-reply step failed",
                        extra={"conversation_id": str(conversation_id), "step": step.value},
                    )
                    continue
                if done is not None:
                    counts[done] += 1
        result = NoReplyResult(**counts)
        if result != NoReplyResult():
            logger.info("no-reply sweep", extra={f"no_reply_{k}": v for k, v in counts.items()})
        return result

    def _due_query(self, step: _Step, now: datetime) -> Select[tuple[Conversation, NdrCase]]:
        query = _silent_bot_conversations()
        if step is _Step.REMIND:
            return query.where(
                Conversation.reminder_sent_at.is_(None),
                Conversation.created_at <= now - self._remind_after,
            )
        return query.where(Conversation.reminder_sent_at <= now - self._hand_off_after)

    async def _due(self, step: _Step, now: datetime) -> list[uuid.UUID]:
        query = (
            self._due_query(step, now)
            .with_only_columns(Conversation.id)
            .order_by(Conversation.created_at)
            .limit(self._batch_size)
        )
        async with self._sessions() as session:
            return list((await session.scalars(query)).all())

    async def _apply(self, step: _Step, conversation_id: uuid.UUID, now: datetime) -> str | None:
        async with self._sessions.begin() as session:
            # Re-checked under row locks: the customer may have written meanwhile.
            row = (
                await session.execute(
                    self._due_query(step, now)
                    .where(Conversation.id == conversation_id)
                    .with_for_update(skip_locked=True)
                )
            ).one_or_none()
            if row is None:
                return None
            conversation, case = row
            if step is _Step.HAND_OFF:
                await ConversationRepository(session).add_message(
                    conversation.id, sender=MessageSender.SYSTEM, body=HAND_OFF_NOTE
                )
                conversation.handler = ConversationHandler.DESK
                case.status = CaseStatus.HANDED_OFF
                return "handed_off"
            if await SuppressionRepository(session).is_suppressed(case.customer_phone_hash):
                await CaseRepository(session).close(case.id, CaseOutcome.SUPPRESSED)
                return "suppressed"
            language: Language = conversation.language or FALLBACK_LANGUAGE
            await ConversationRepository(session).add_message(
                conversation.id,
                sender=MessageSender.BOT,
                body=reminder(language, name=case.customer_name, brand=case.brand),
            )
            conversation.reminder_sent_at = now
            return "reminded"
