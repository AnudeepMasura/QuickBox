"""NoReplyService: exactly one reminder, then the ops desk (R-04). Never spam."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseEventKind as Event
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    Language,
    MessageSender,
    Tone,
)
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.bot_messages import NOTE_PROMISE_BLOCKED
from app.services.no_reply import HAND_OFF_NOTE, NoReplyResult, NoReplyService
from app.services.outreach import OutreachService
from app.services.outreach_templates import reminder
from app.workflows.brand_policy import BrandPolicy
from tests.factories import make_new_case
from tests.timeline import timeline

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
        await self._add(MessageSender.CUSTOMER, text)

    async def bot_says(self, text: str) -> None:
        await self._add(MessageSender.BOT, text)

    async def desk_note(self, text: str) -> None:
        await self._add(MessageSender.SYSTEM, text)

    async def _add(self, sender: MessageSender, text: str) -> None:
        _, conversation, _ = await self.state()
        async with self.sessions.begin() as session:
            await ConversationRepository(session).add_message(
                conversation.id, sender=sender, body=text
            )

    async def backdate(self, by: timedelta, *, reminder_used: bool = False) -> None:
        """Everything so far happened `by` earlier (the database clock is not ours)."""
        _, conversation, _ = await self.state()
        async with self.sessions.begin() as session:
            await session.execute(
                update(Message)
                .where(Message.conversation_id == conversation.id)
                .values(created_at=Message.created_at - by)
            )
            values = {"created_at": Conversation.created_at - by}
            if reminder_used:
                values["reminder_sent_at"] = self.clock.now - by
            await session.execute(
                update(Conversation).where(Conversation.id == conversation.id).values(values)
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


# ---------- silence in the middle of a conversation (Phase 6) ----------


async def test_silence_after_a_bot_question_gets_the_one_reminder(world: World) -> None:
    await world.customer_says("kal")
    await world.bot_says("What time suits you: morning, afternoon or evening?")

    result = await world.sweep_after(REMIND_AFTER + MARGIN)

    assert result == NoReplyResult(reminded=1)


async def test_silence_after_the_reminder_was_used_goes_straight_to_the_desk(
    world: World,
) -> None:
    await world.sweep_after(REMIND_AFTER + MARGIN)  # the reminder after the opener
    await world.customer_says("kal")
    await world.bot_says("What time suits you: morning, afternoon or evening?")

    result = await world.sweep_after(HAND_OFF_AFTER + MARGIN)

    # Exactly one reminder per conversation (R-04): never a second one.
    assert result == NoReplyResult(handed_off=1)
    _, _, messages = await world.state()
    assert [sender for sender, _ in messages].count(MessageSender.BOT) == 3


async def test_a_conversation_waiting_for_the_tms_is_left_alone(world: World) -> None:
    await world.customer_says("haan")
    await world.bot_says("We are confirming this with the courier.")
    _, conversation, _ = await world.state()
    async with world.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation.id)
            .values(stage=ConversationStage.SUBMITTING)
        )

    result = await world.sweep_after(REMIND_AFTER + HAND_OFF_AFTER + MARGIN)

    assert result == NoReplyResult()


async def test_a_fresh_bot_question_in_an_old_conversation_is_not_reminded_yet(
    world: World,
) -> None:
    await world.backdate(timedelta(hours=2))
    await world.customer_says("kal")
    await world.bot_says("What time suits you: morning, afternoon or evening?")

    assert await world.sweep_after(MARGIN) == NoReplyResult()


async def test_a_fresh_bot_question_after_an_old_reminder_is_not_handed_off_yet(
    world: World,
) -> None:
    await world.backdate(timedelta(hours=2), reminder_used=True)
    await world.customer_says("kal")
    await world.bot_says("What time suits you: morning, afternoon or evening?")

    assert await world.sweep_after(MARGIN) == NoReplyResult()


async def test_a_desk_note_after_the_bot_question_still_counts_as_silence(world: World) -> None:
    await world.customer_says("kal")
    await world.bot_says("What time suits you: morning, afternoon or evening?")
    await world.desk_note("Internal note for the desk.")

    assert await world.sweep_after(REMIND_AFTER + MARGIN) == NoReplyResult(reminded=1)


async def test_a_reminder_that_reads_as_a_promise_goes_to_the_desk_instead(world: World) -> None:
    # The brand is filled into the reminder; this synthetic one trips the K4 guard.
    async with world.sessions.begin() as session:
        await session.execute(
            update(NdrCase).where(NdrCase.id == world.case_id).values(brand="Free Ride Mart")
        )

    result = await world.sweep_after(REMIND_AFTER + MARGIN)

    assert result == NoReplyResult(handed_off=1)
    case, conversation, messages = await world.state()
    assert messages[1:] == [(MessageSender.SYSTEM, NOTE_PROMISE_BLOCKED)]
    assert conversation.reminder_sent_at is None  # no reminder reached the customer
    assert (case.status, conversation.handler) == (CaseStatus.HANDED_OFF, ConversationHandler.DESK)


async def test_the_reminder_and_the_hand_off_are_on_the_timeline(world: World) -> None:
    await world.sweep_after(REMIND_AFTER + MARGIN)
    await world.sweep_after(HAND_OFF_AFTER + MARGIN)

    assert await timeline(world.sessions, world.case_id) == [
        (Event.NDR_RECEIVED, {}),
        (Event.CONTACTED, {}),
        (Event.REMINDER_SENT, {}),
        (Event.ESCALATED, {"reason": "no_reply"}),
    ]


async def test_a_formal_brand_s_reminder_is_formal(db_sessions: Sessions) -> None:
    # Phase 20: the brand's tone reaches the reminder too, not only the opener.
    async with db_sessions.begin() as session:
        await BrandPolicyRepository(session).save(
            "B", BrandPolicy(tone=Tone.FORMAL), author_id=None
        )
    world = World(db_sessions)
    await world.contact_a_customer()

    await world.sweep_after(REMIND_AFTER + MARGIN)

    _, _, messages = await world.state()
    assert messages[1] == (
        MessageSender.BOT,
        reminder(Language.HI, name="Asha", brand="B", tone=Tone.FORMAL),
    )
