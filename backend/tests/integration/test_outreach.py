"""OutreachService: every pending case gets one opener, newest first (R-01, A7, K5)."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseEventKind as Event
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    Language,
    MessageSender,
    ReasonCode,
    Tone,
)
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.cases import CaseRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.bot_messages import NOTE_PROMISE_BLOCKED
from app.services.outreach import OutreachResult, OutreachService
from app.services.outreach_templates import opener
from app.workflows.brand_policy import BrandPolicy
from tests.factories import FIXED_ATTEMPT_TIME, make_new_case
from tests.timeline import kinds, timeline

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]


async def add_case(sessions: Sessions, **overrides: Any) -> NdrCase:
    async with sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(make_new_case(**overrides))
        return case


async def load(sessions: Sessions, case_id: uuid.UUID) -> NdrCase:
    async with sessions() as session:
        case = await session.get(NdrCase, case_id)
        assert case is not None
        return case


async def conversations(sessions: Sessions) -> dict[uuid.UUID, Conversation]:
    async with sessions() as session:
        return {c.case_id: c for c in (await session.scalars(select(Conversation))).all()}


async def messages(sessions: Sessions, conversation_id: uuid.UUID) -> list[tuple[str, str]]:
    async with sessions() as session:
        query = (
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
        return [(m.sender, m.body) for m in (await session.scalars(query)).all()]


async def test_a_pending_case_gets_one_opener_in_its_language(db_sessions: Sessions) -> None:
    case = await add_case(
        db_sessions,
        preferred_language=None,
        city="Chennai",
        reason_code=ReasonCode.ADDRESS_ISSUE,
        customer_name="Test Customer",
        brand="Test Brand",
    )

    result = await OutreachService(db_sessions).open_conversations()

    assert result == OutreachResult(opened=1, suppressed=0)
    conversation = (await conversations(db_sessions))[case.id]
    assert (conversation.language, conversation.handler, conversation.reminder_sent_at) == (
        Language.TA,
        ConversationHandler.BOT,
        None,
    )
    assert await messages(db_sessions, conversation.id) == [
        (
            MessageSender.BOT,
            opener(Language.TA, ReasonCode.ADDRESS_ISSUE, name="Test Customer", brand="Test Brand"),
        )
    ]
    assert (await load(db_sessions, case.id)).status is CaseStatus.IN_PROGRESS


async def test_the_newest_failed_attempts_are_contacted_first(db_sessions: Sessions) -> None:
    oldest, middle, newest = [
        await add_case(db_sessions, attempted_at=FIXED_ATTEMPT_TIME + timedelta(hours=h))
        for h in (0, 1, 2)
    ]
    service = OutreachService(db_sessions, batch_size=2)

    await service.open_conversations()
    assert set(await conversations(db_sessions)) == {middle.id, newest.id}

    await service.open_conversations()
    assert oldest.id in await conversations(db_sessions)


async def test_a_suppressed_customer_is_never_messaged(db_sessions: Sessions) -> None:
    case = await add_case(db_sessions)
    async with db_sessions.begin() as session:
        await SuppressionRepository(session).add(case.customer_phone_hash)

    result = await OutreachService(db_sessions).open_conversations()

    assert result == OutreachResult(opened=0, suppressed=1)
    assert await conversations(db_sessions) == {}
    closed = await load(db_sessions, case.id)
    assert (closed.status, closed.outcome) == (CaseStatus.CLOSED, CaseOutcome.SUPPRESSED)
    assert closed.closed_at is not None


async def test_an_opener_that_reads_as_a_promise_is_not_sent(db_sessions: Sessions) -> None:
    # The brand comes from the TMS: a name like this would make the opener read as
    # a promise of free delivery (K4), so a person contacts the customer instead.
    case = await add_case(db_sessions, brand="Free Delivery Mart")

    await OutreachService(db_sessions).open_conversations()

    conversation = (await conversations(db_sessions))[case.id]
    assert await messages(db_sessions, conversation.id) == [
        (MessageSender.SYSTEM, NOTE_PROMISE_BLOCKED)
    ]
    assert conversation.handler is ConversationHandler.DESK
    assert (await load(db_sessions, case.id)).status is CaseStatus.HANDED_OFF


async def test_only_pending_cases_are_contacted_and_only_once(db_sessions: Sessions) -> None:
    pending = await add_case(db_sessions)
    already_handled = await add_case(db_sessions)
    async with db_sessions.begin() as session:
        handled = await session.get(NdrCase, already_handled.id)
        assert handled is not None
        handled.status = CaseStatus.HANDED_OFF
    service = OutreachService(db_sessions)

    first = await service.open_conversations()
    second = await service.open_conversations()

    assert (first.opened, second.opened) == (1, 0)
    assert set(await conversations(db_sessions)) == {pending.id}


async def test_contact_suppression_and_a_blocked_opener_are_on_the_timeline(
    db_sessions: Sessions,
) -> None:
    contacted = await add_case(db_sessions)
    suppressed = await add_case(db_sessions)
    blocked = await add_case(db_sessions, brand="Free Delivery Mart")
    async with db_sessions.begin() as session:
        await SuppressionRepository(session).add(suppressed.customer_phone_hash)

    await OutreachService(db_sessions).open_conversations()

    assert await kinds(db_sessions, contacted.id) == [Event.NDR_RECEIVED, Event.CONTACTED]
    assert await timeline(db_sessions, suppressed.id) == [
        (Event.NDR_RECEIVED, {}),
        (Event.RESOLVED, {"outcome": "suppressed"}),
    ]
    assert await timeline(db_sessions, blocked.id) == [
        (Event.NDR_RECEIVED, {}),
        (Event.ESCALATED, {"reason": "promise_blocked"}),
    ]


# ---------- brand policies (Phase 20) ----------


async def the_brand_sets(sessions: Sessions, brand: str, policy: BrandPolicy) -> None:
    async with sessions.begin() as session:
        await BrandPolicyRepository(session).save(brand, policy, author_id=None)


async def test_a_formal_brand_s_customers_are_greeted_formally(db_sessions: Sessions) -> None:
    await the_brand_sets(db_sessions, "Formal Brand", BrandPolicy(tone=Tone.FORMAL))
    case = await add_case(
        db_sessions,
        brand="Formal Brand",
        customer_name="Test Customer",
        preferred_language=Language.EN,
    )

    await OutreachService(db_sessions).open_conversations()

    conversation = (await conversations(db_sessions))[case.id]
    ((_, body),) = await messages(db_sessions, conversation.id)
    assert body == opener(
        Language.EN,
        case.reason_code,
        name="Test Customer",
        brand="Formal Brand",
        tone=Tone.FORMAL,
    )
    assert body.startswith("Dear Test Customer,")


async def test_the_opener_is_in_a_language_the_brand_offers(db_sessions: Sessions) -> None:
    await the_brand_sets(
        db_sessions,
        "North Brand",
        BrandPolicy(languages=frozenset({Language.HI, Language.HINGLISH})),
    )
    case = await add_case(db_sessions, brand="North Brand", preferred_language=Language.TA)

    await OutreachService(db_sessions).open_conversations()

    assert (await conversations(db_sessions))[case.id].language is Language.HI
