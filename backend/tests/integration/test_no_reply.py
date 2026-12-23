"""NoReplyService: exactly one reminder, then the ops desk (R-04). Never spam."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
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
from app.services.no_reply import HAND_OFF_NOTE, NoReplyResult, NoReplyService
from app.services.outreach import OutreachService
from app.services.outreach_templates import reminder
from tests.factories import make_new_case

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

REMIND_AFTER = timedelta(minutes=30)
HAND_OFF_AFTER = timedelta(minutes=30)
MARGIN = timedelta(minutes=2)  # app clock vs database clock


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


class World:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.clock = Clock()
        self.service = NoReplyService(
            sessions, remind_after=REMIND_AFTER, hand_off_after=HAND_OFF_AFTER, clock=self.clock
        )
        self.case_id: uuid.UUID

    async def contact_a_customer(self) -> None:
        async with self.sessions.begin() as session:
            case, _ = await CaseRepository(session).add_if_new(
                make_new_case(preferred_language=Language.HI, customer_name="Asha", brand="B")
            )
            self.case_id = case.id
        await OutreachService(self.sessions).open_conversations()

    async def sweep_after(self, elapsed: timedelta) -> NoReplyResult:
        self.clock.now += elapsed
        return await self.service.sweep()

    async def state(self) -> tuple[NdrCase, Conversation, list[tuple[str, str]]]:
        async with self.sessions() as session:
            case = await session.get(NdrCase, self.case_id)
            conversation = await session.scalar(
                select(Conversation).where(Conversation.case_id == self.case_id)
            )
            assert case is not None and conversation is not None
            query = (
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.id)
            )
            messages = [(m.sender, m.body) for m in (await session.scalars(query)).all()]
            return case, conversation, messages

    async def customer_says(self, text: str) -> None:
        _, conversation, _ = await self.state()
        async with self.sessions.begin() as session:
            await ConversationRepository(session).add_message(
                conversation.id, sender=MessageSender.CUSTOMER, body=text
            )


@pytest.fixture
async def world(db_sessions: Sessions) -> World:
    w = World(db_sessions)
    await w.contact_a_customer()
    return w


async def test_nothing_happens_before_the_reminder_is_due(world: World) -> None:
    result = await world.sweep_after(REMIND_AFTER - MARGIN)

    assert result == NoReplyResult()
    _, conversation, messages = await world.state()
    assert (conversation.reminder_sent_at, len(messages)) == (None, 1)


async def test_silence_gets_exactly_one_reminder_in_the_conversation_language(
    world: World,
) -> None:
    first = await world.sweep_after(REMIND_AFTER + MARGIN)
    again = await world.sweep_after(timedelta(minutes=5))

    assert (first, again) == (NoReplyResult(reminded=1), NoReplyResult())
    case, conversation, messages = await world.state()
    assert messages[1:] == [(MessageSender.BOT, reminder(Language.HI, name="Asha", brand="B"))]
    assert conversation.reminder_sent_at is not None
    assert case.status is CaseStatus.IN_PROGRESS


async def test_silence_after_the_reminder_goes_to_the_ops_desk(world: World) -> None:
    await world.sweep_after(REMIND_AFTER + MARGIN)
    early = await world.sweep_after(HAND_OFF_AFTER - MARGIN)
    due = await world.sweep_after(2 * MARGIN)
    after = await world.sweep_after(timedelta(hours=3))

    assert (early, due, after) == (NoReplyResult(), NoReplyResult(handed_off=1), NoReplyResult())
    case, conversation, messages = await world.state()
    assert (case.status, conversation.handler) == (CaseStatus.HANDED_OFF, ConversationHandler.DESK)
    # The customer hears nothing more: only an internal note for the desk.
    assert [sender for sender, _ in messages] == [
        MessageSender.BOT,
        MessageSender.BOT,
        MessageSender.SYSTEM,
    ]
    assert messages[-1][1] == HAND_OFF_NOTE


async def test_a_customer_reply_stops_the_no_reply_flow(world: World) -> None:
    await world.customer_says("kal subah")

    results = [await world.sweep_after(REMIND_AFTER + MARGIN) for _ in range(3)]

    assert results == [NoReplyResult()] * 3
    _, conversation, messages = await world.state()
    assert (conversation.reminder_sent_at, len(messages)) == (None, 2)


async def test_a_reply_after_the_reminder_prevents_the_hand_off(world: World) -> None:
    await world.sweep_after(REMIND_AFTER + MARGIN)
    await world.customer_says("haan")

    assert await world.sweep_after(HAND_OFF_AFTER + MARGIN) == NoReplyResult()
    case, _, _ = await world.state()
    assert case.status is CaseStatus.IN_PROGRESS


async def test_a_conversation_the_desk_took_over_is_left_alone(world: World) -> None:
    _, conversation, _ = await world.state()
    async with world.sessions.begin() as session:
        taken = await session.get(Conversation, conversation.id)
        assert taken is not None
        taken.handler = ConversationHandler.DESK

    assert await world.sweep_after(REMIND_AFTER + MARGIN) == NoReplyResult()


async def test_a_customer_who_opted_out_meanwhile_gets_no_reminder(world: World) -> None:
    case, _, _ = await world.state()
    async with world.sessions.begin() as session:
        await SuppressionRepository(session).add(case.customer_phone_hash)

    result = await world.sweep_after(REMIND_AFTER + MARGIN)

    assert result == NoReplyResult(suppressed=1)
    closed, _, messages = await world.state()
    assert (closed.status, closed.outcome) == (CaseStatus.CLOSED, CaseOutcome.SUPPRESSED)
    assert len(messages) == 1


async def test_a_closed_case_is_left_alone(world: World) -> None:
    async with world.sessions.begin() as session:
        await CaseRepository(session).close(world.case_id, CaseOutcome.OPTED_OUT)

    assert await world.sweep_after(REMIND_AFTER + HAND_OFF_AFTER + MARGIN) == NoReplyResult()
