"""Outreach: the first message to every new NDR customer (R-01: within 30 minutes).

A pending case gets a conversation and a templated opener in its opening
language, and moves to in_progress. Newest failed attempts go first (A7), so a
fresh NDR is never stuck behind a days-old backlog. The opt-out list is checked
right at the send (K5): a suppressed customer's case is closed, never messaged.
"""

import logging
import uuid
from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import NdrCase
from app.models.enums import CaseEventKind, CaseOutcome, CaseStatus
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.case_events import CaseEventRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.bot_messages import send_bot_message
from app.services.outreach_templates import opener, opening_language

logger = logging.getLogger(__name__)

# Openers are DB rows, not network calls, so a batch is cheap; the cap only keeps
# one tick short when the 2,000-NDR backlog lands at once.
OUTREACH_BATCH_SIZE = 100


class OutreachResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    opened: int = 0
    suppressed: int = 0


class _Contact(StrEnum):
    OPENED = "opened"
    SUPPRESSED = "suppressed"
    SKIPPED = "skipped"  # no longer pending: another worker got there first


class OutreachService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        batch_size: int = OUTREACH_BATCH_SIZE,
    ) -> None:
        self._sessions = sessions
        self._batch_size = batch_size

    async def open_conversations(self) -> OutreachResult:
        async with self._sessions() as session:
            query = (
                select(NdrCase.id)
                .where(NdrCase.status == CaseStatus.PENDING)
                .order_by(NdrCase.attempted_at.desc(), NdrCase.attempt_no.desc())
                .limit(self._batch_size)
            )
            case_ids = list((await session.scalars(query)).all())
        return await self.open_for(case_ids)

    async def open_for(self, case_ids: Sequence[uuid.UUID]) -> OutreachResult:
        """Contact these cases if they are still pending (a demo opens only its own)."""
        done = {contact: 0 for contact in _Contact}
        for case_id in case_ids:
            # One transaction per case: one bad case must not hold back the rest.
            try:
                done[await self._contact(case_id)] += 1
            except Exception:
                logger.exception("could not contact a case", extra={"case_id": str(case_id)})
        result = OutreachResult(opened=done[_Contact.OPENED], suppressed=done[_Contact.SUPPRESSED])
        if case_ids:
            logger.info(
                "outreach",
                extra={"outreach_opened": result.opened, "outreach_suppressed": result.suppressed},
            )
        return result

    async def _contact(self, case_id: uuid.UUID) -> _Contact:
        async with self._sessions.begin() as session:
            # Re-checked under a row lock: the status read above may be stale.
            case = await session.scalar(
                select(NdrCase)
                .where(NdrCase.id == case_id, NdrCase.status == CaseStatus.PENDING)
                .with_for_update(skip_locked=True)
            )
            if case is None:
                return _Contact.SKIPPED
            if await SuppressionRepository(session).is_suppressed(case.customer_phone_hash):
                await CaseRepository(session).close(case.id, CaseOutcome.SUPPRESSED)
                return _Contact.SUPPRESSED
            brand = await BrandPolicyRepository(session).policy_for(case.brand)
            language = opening_language(case.preferred_language, case.city, offered=brand.languages)
            conversation = await ConversationRepository(session).open(case.id, language=language)
            # Before the send: a blocked opener hands the case to the desk, and that sticks.
            case.status = CaseStatus.IN_PROGRESS
            sent = await send_bot_message(
                session,
                conversation,
                case,
                opener(
                    language,
                    case.reason_code,
                    name=case.customer_name,
                    brand=case.brand,
                    tone=brand.tone,
                ),
            )
            if sent is not None:
                await CaseEventRepository(session).add(case.id, CaseEventKind.CONTACTED)
            return _Contact.OPENED
