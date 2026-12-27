"""Synthetic demo cases: added for a local demo or the browser tests, removed after.

They must open conversations for themselves only (never for a pending case the feed
brought in) and `remove` must take exactly them, with every row hanging off them.
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli.demo_data import DEMO_BRAND, DEMO_CASES, DEMO_NDR_PREFIX, create_demo, remove_demo
from app.models import CaseEvent, Conversation, Message, NdrCase, TmsAction
from app.models.enums import CaseStatus, MessageSender, TmsActionStatus, TmsActionType
from app.models.suppression import Suppression
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.workflows.brand_policy import DEFAULT_BRAND_POLICY, BrandPolicy, Tone
from tests.factories import TEST_PII_KEY, make_new_case

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)


async def add_pending_case(sessions: Sessions) -> uuid.UUID:
    """A case the feed brought in, not contacted yet."""
    async with sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(make_new_case())
        return case.id


async def demo_case_ids(sessions: Sessions) -> list[uuid.UUID]:
    async with sessions() as session:
        query = select(NdrCase.id).where(NdrCase.tms_ndr_id.startswith(DEMO_NDR_PREFIX))
        return list((await session.scalars(query)).all())


async def count(sessions: Sessions, model: type, *where: object) -> int:
    async with sessions() as session:
        return int(await session.scalar(select(func.count()).select_from(model).where(*where)))


async def test_create_adds_synthetic_cases_and_opens_only_their_conversations(
    db_sessions: Sessions,
) -> None:
    other = await add_pending_case(db_sessions)

    awbs = await create_demo(db_sessions, pii_hash_key=TEST_PII_KEY, now=NOW)

    assert len(awbs) == len(DEMO_CASES)
    async with db_sessions() as session:
        demo = (
            await session.scalars(
                select(NdrCase).where(NdrCase.tms_ndr_id.startswith(DEMO_NDR_PREFIX))
            )
        ).all()
        assert sorted(case.awb for case in demo) == sorted(awbs)
        assert {case.status for case in demo} == {CaseStatus.IN_PROGRESS}
        openers = (
            await session.scalars(
                select(Conversation.case_id)
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Message.sender == MessageSender.BOT)
            )
        ).all()
        assert sorted(openers) == sorted(case.id for case in demo)
        left_alone = await session.get(NdrCase, other)
        assert left_alone is not None
        assert left_alone.status is CaseStatus.PENDING


async def test_creating_twice_adds_nothing_new(db_sessions: Sessions) -> None:
    await create_demo(db_sessions, pii_hash_key=TEST_PII_KEY, now=NOW)
    await create_demo(db_sessions, pii_hash_key=TEST_PII_KEY, now=NOW)

    assert len(await demo_case_ids(db_sessions)) == len(DEMO_CASES)
    assert await count(db_sessions, Message) == len(DEMO_CASES)  # one opener each


async def test_remove_takes_the_demo_cases_with_everything_on_them_and_nothing_else(
    db_sessions: Sessions,
) -> None:
    other = await add_pending_case(db_sessions)
    await create_demo(db_sessions, pii_hash_key=TEST_PII_KEY, now=NOW)
    first = (await demo_case_ids(db_sessions))[0]
    # What a demo leaves behind: a customer message, a TMS write, an opt-out.
    async with db_sessions.begin() as session:
        conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.case_id == first)
        )
        assert conversation_id is not None
        await ConversationRepository(session).add_message(
            conversation_id, sender=MessageSender.CUSTOMER, body="STOP"
        )
        session.add(
            TmsAction(
                case_id=first,
                action_type=TmsActionType.OPT_OUT,
                idempotency_key="demo-remove-test",
                payload={},
                status=TmsActionStatus.SUCCEEDED,
            )
        )
        case = await session.get(NdrCase, first)
        assert case is not None
        await SuppressionRepository(session).add(case.customer_phone_hash, source_case_id=first)

    events_of_other = await count(db_sessions, CaseEvent, CaseEvent.case_id == other)

    removed = await remove_demo(db_sessions)

    assert removed == len(DEMO_CASES)
    assert await demo_case_ids(db_sessions) == []
    assert await count(db_sessions, Message) == 0
    assert await count(db_sessions, TmsAction) == 0
    assert await count(db_sessions, Suppression) == 0
    assert await count(db_sessions, NdrCase, NdrCase.id == other) == 1
    assert await count(db_sessions, CaseEvent, CaseEvent.case_id != other) == 0
    assert await count(db_sessions, CaseEvent, CaseEvent.case_id == other) == events_of_other > 0


async def test_remove_also_resets_the_demo_brand_s_policy(db_sessions: Sessions) -> None:
    # Phase 20: a policy set during a demo (or a browser test) goes with the demo; a real
    # brand's policy stays.
    formal = BrandPolicy(tone=Tone.FORMAL)
    await create_demo(db_sessions, pii_hash_key=TEST_PII_KEY, now=NOW)
    async with db_sessions.begin() as session:
        repository = BrandPolicyRepository(session)
        await repository.save(DEMO_BRAND, formal, author_id=None)
        await repository.save("Real Test Brand", formal, author_id=None)

    await remove_demo(db_sessions)

    async with db_sessions() as session:
        repository = BrandPolicyRepository(session)
        assert await repository.policy_for(DEMO_BRAND) == DEFAULT_BRAND_POLICY
        assert not await repository.knows(DEMO_BRAND)
        assert await repository.policy_for("Real Test Brand") == formal
