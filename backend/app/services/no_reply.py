"""No reply: exactly one reminder, then the ops desk (R-04). Never spam.

Applies whenever the bot spoke last and waits for the customer: after the opener,
or after a question in the middle of a conversation. Not while a TMS write is
running (stage `submitting`) or once the bot is done. One reminder per
conversation: silence after it was used goes straight to the desk. Timings are
Q2's proposed defaults (30 + 30 minutes), configurable.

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
from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase
from app.models.enums import (
    CaseEventKind,
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    EscalationReason,
    Language,
    MessageSender,
)
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.case_events import CaseEventRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.case_events import CaseEventDetail
from app.services.bot_messages import send_bot_message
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


# Not waiting for the customer: the TMS has the next move, or nobody has.
_NOT_WAITING = (ConversationStage.SUBMITTING, ConversationStage.DONE)


def _last_message(column: ColumnElement[object]) -> ColumnElement[object]:
    """`column` of the conversation's latest message; desk notes do not count."""
    return (
        select(column)
        .where(Message.conversation_id == Conversation.id, Message.sender != MessageSender.SYSTEM)
        .order_by(Message.id.desc())
        .limit(1)
        .correlate(Conversation)
        .scalar_subquery()
    )


def _waiting_for_the_customer() -> Select[tuple[Conversation, NdrCase]]:
    return (
        select(Conversation, NdrCase)
        .join(NdrCase, NdrCase.id == Conversation.case_id)
        .where(
            NdrCase.status == CaseStatus.IN_PROGRESS,
            Conversation.handler == ConversationHandler.BOT,
            Conversation.stage.not_in(_NOT_WAITING),
            _last_message(Message.sender) == MessageSender.BOT,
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
        query = _waiting_for_the_customer()
        bot_spoke_at = _last_message(Message.created_at)
        if step is _Step.REMIND:
            return query.where(
                Conversation.reminder_sent_at.is_(None),
                bot_spoke_at <= now - self._remind_after,
            )
        # The reminder was used, maybe earlier in the conversation: the bot's last
        # message and the reminder must both be old enough.
        return query.where(
            Conversation.reminder_sent_at <= now - self._hand_off_after,
            bot_spoke_at <= now - self._hand_off_after,
        )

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
                await CaseEventRepository(session).add(
                    case.id,
                    CaseEventKind.ESCALATED,
                    CaseEventDetail(reason=EscalationReason.NO_REPLY),
                )
                return "handed_off"
            if await SuppressionRepository(session).is_suppressed(case.customer_phone_hash):
                await CaseRepository(session).close(case.id, CaseOutcome.SUPPRESSED)
                return "suppressed"
            language: Language = conversation.language or FALLBACK_LANGUAGE
            tone = (await BrandPolicyRepository(session).policy_for(case.brand)).tone
            sent = await send_bot_message(
                session,
                conversation,
                case,
                reminder(language, name=case.customer_name, brand=case.brand, tone=tone),
            )
            if sent is None:
                return "handed_off"  # blocked (K4): the send path gave it to the desk
            conversation.reminder_sent_at = now
            await CaseEventRepository(session).add(case.id, CaseEventKind.REMINDER_SENT)
            return "reminded"
