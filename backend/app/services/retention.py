"""Retention: personal data leaves a case some time after it closed (docs/05).

A worker job. A case closed longer than `retain_for` loses the customer's name, the
courier's remark, the text of every customer, bot and desk message, the conversation
draft and the body of every finished write (an address write holds the address).

Kept: the phone hash (the opt-out list must keep recognising the customer), outcomes,
timestamps and counters (the ops head's numbers), system notes (the desk's audit
trail: fixed texts and staff names, never customer text), and a write still pending
(its retry must send the same body). Expired ops sessions are deleted too.

One case per transaction, so one bad case never blocks the rest; counts are logged,
nothing else.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase, TmsAction
from app.models.enums import CaseStatus, MessageSender, TmsActionStatus
from app.repositories.ops_users import OpsSessionRepository

logger = logging.getLogger(__name__)

# What a removed name, remark or message reads as on the desk.
PERSONAL_DATA_REMOVED = "(removed)"
# Cases per run. The job runs again within the hour, so a backlog (the first run on
# an old database) drains over a few runs instead of in one long one.
BATCH_SIZE = 200


@dataclass(frozen=True)
class RetentionResult:
    cases: int
    sessions: int


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RetentionService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        retain_for: timedelta,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._sessions = sessions
        self._retain_for = retain_for
        self._clock = clock

    async def purge(self) -> RetentionResult:
        now = self._clock()
        cutoff = now - self._retain_for
        removed = 0
        for case_id in await self._due(cutoff):
            try:
                removed += await self._remove(case_id, cutoff=cutoff, now=now)
            except Exception:
                logger.exception("removing personal data failed", extra={"case_id": str(case_id)})
        async with self._sessions.begin() as session:
            expired = await OpsSessionRepository(session).remove_every_expired(now=now)
        logger.info(
            "retention ran", extra={"retention_cases": removed, "retention_sessions": expired}
        )
        return RetentionResult(cases=removed, sessions=expired)

    async def _due(self, cutoff: datetime) -> list[uuid.UUID]:
        async with self._sessions() as session:
            query = (
                select(NdrCase.id)
                .where(*_due(cutoff))
                .order_by(NdrCase.closed_at)
                .limit(BATCH_SIZE)
            )
            return list((await session.scalars(query)).all())

    async def _remove(self, case_id: uuid.UUID, *, cutoff: datetime, now: datetime) -> bool:
        async with self._sessions.begin() as session:
            # Checked again under the row lock: another run may have taken it meanwhile.
            locked = await session.scalar(
                select(NdrCase.id)
                .where(NdrCase.id == case_id, *_due(cutoff))
                .with_for_update(skip_locked=True)
            )
            if locked is None:
                return False
            conversations = select(Conversation.id).where(Conversation.case_id == case_id)
            await session.execute(
                update(Message)
                .where(
                    Message.conversation_id.in_(conversations),
                    Message.sender != MessageSender.SYSTEM,
                )
                .values(body=PERSONAL_DATA_REMOVED)
            )
            await session.execute(
                update(Conversation).where(Conversation.case_id == case_id).values(draft={})
            )
            await session.execute(
                update(TmsAction)
                .where(TmsAction.case_id == case_id, TmsAction.status != TmsActionStatus.PENDING)
                .values(payload={})
            )
            await session.execute(
                update(NdrCase)
                .where(NdrCase.id == case_id)
                .values(
                    customer_name=PERSONAL_DATA_REMOVED,
                    courier_remark=PERSONAL_DATA_REMOVED,
                    personal_data_removed_at=now,
                )
            )
        return True


def _due(cutoff: datetime) -> tuple[Any, ...]:
    return (
        NdrCase.status == CaseStatus.CLOSED,
        NdrCase.closed_at < cutoff,
        NdrCase.personal_data_removed_at.is_(None),
    )
