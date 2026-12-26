"""The ops desk (Phase 9): see every conversation, take one over, reply, close it.

Against the real database, with the real ConversationService (fake TMS and LLM)
where the bot's side matters: a takeover must silence it and stop its writes.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.core.config import Settings
from app.core.locks import LockNamespace, advisory_lock
from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseEventKind as Event
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    Language,
    MessageSender,
    OpsRole,
    ReasonCode,
)
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.ops import ConversationView, DeskFilters, PageCursor
from app.security.chat_links import ChatLinkSigner, chat_link_url
from app.services.conversation import ConversationService
from app.services.desk import (
    NOTE_CLOSED,
    NOTE_PICKED_UP,
    NOTE_TAKEN_OVER,
    CaseClosedError,
    ConversationBusyError,
    ConversationNotFoundError,
    CustomerOptedOutError,
    DeskService,
    NotYourConversationError,
)
from app.services.ops_auth import OpsIdentity
from app.services.outreach import OutreachService
from app.services.tms_writes import TmsWriteService
from tests.factories import make_new_case, make_ops_user
from tests.llm_fakes import FakeLlm
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
FRONTEND_URL = "https://desk.example.test/"
LINK_TTL = timedelta(days=7)
MESSAGE_LIMIT = 50
# "abuse": the bot ended it politely (closed, no write-back); R-34 still wants a person to look.
STATES = ("bot", "queue", "mine", "colleague", "closed", "abuse")


class DeskWorld:
    def __init__(self, sessions: Sessions, engine: AsyncEngine, settings: Settings) -> None:
        self.sessions = sessions
        self.engine = engine
        self.tms = FakeTms()
        self.links = ChatLinkSigner(settings.secret_key)
        client = make_client(self.tms, FakeLimiter(), Recorder(), max_attempts=1)
        self.conversations = ConversationService(
            sessions,
            agent=UnderstandingAgent(FakeLlm()),
            tms=client,
            writes=TmsWriteService(sessions, client, lock_engine=engine, clock=lambda: NOW),
            lock_engine=engine,
            ops_contact="the Test ops desk",
            llm_call_limit=2,
            clock=lambda: NOW,
        )
        self.desk = DeskService(
            sessions,
            lock_engine=engine,
            links=self.links,
            frontend_url=FRONTEND_URL,
            link_ttl=LINK_TTL,
            message_limit=MESSAGE_LIMIT,
        )
        self.me: OpsIdentity
        self.colleague: OpsIdentity

    async def add_users(self) -> None:
        async with self.sessions.begin() as session:
            me = make_ops_user(username="asha")
            colleague = make_ops_user(username="bharat")
            session.add_all([me, colleague])
        self.me = OpsIdentity(id=me.id, username="asha", role=OpsRole.DESK)
        self.colleague = OpsIdentity(id=colleague.id, username="bharat", role=OpsRole.DESK)

    async def conversation(self, state: str = "bot", **case: Any) -> uuid.UUID:
        """A conversation (opener sent by outreach), then put into `state`."""
        values = {"preferred_language": Language.EN} | case
        async with self.sessions.begin() as session:
            new_case, _ = await CaseRepository(session).add_if_new(make_new_case(**values))
        await OutreachService(self.sessions).open_conversations()
        async with self.sessions.begin() as session:
            query = select(Conversation.id).where(Conversation.case_id == new_case.id)
            conversation_id = (await session.scalars(query)).one()
            holder = {"mine": self.me.id, "colleague": self.colleague.id}.get(state)
            if state in ("queue", "mine", "colleague"):
                await session.execute(
                    update(NdrCase)
                    .where(NdrCase.id == new_case.id)
                    .values(status=CaseStatus.HANDED_OFF)
                )
                await session.execute(
                    update(Conversation)
                    .where(Conversation.id == conversation_id)
                    .values(handler=ConversationHandler.DESK, desk_user_id=holder)
                )
            elif state == "closed":
                await CaseRepository(session).close(new_case.id, CaseOutcome.REATTEMPT_BOOKED)
            elif state == "abuse":
                await CaseRepository(session).close(new_case.id, CaseOutcome.ENDED_POLITELY)
        return conversation_id

    async def set_activity(self, conversation_id: uuid.UUID, at: datetime) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(last_message_at=at)
            )

    async def row(self, conversation_id: uuid.UUID) -> tuple[Conversation, NdrCase]:
        async with self.sessions() as session:
            conversation = await session.get(Conversation, conversation_id, populate_existing=True)
            assert conversation is not None
            case = await session.get(NdrCase, conversation.case_id, populate_existing=True)
            assert case is not None
            return conversation, case

    async def messages(self, conversation_id: uuid.UUID, sender: MessageSender) -> list[Message]:
        async with self.sessions() as session:
            query = (
                select(Message)
                .where(Message.conversation_id == conversation_id, Message.sender == sender)
                .order_by(Message.id)
            )
            return list((await session.scalars(query)).all())

    async def suppress(self, conversation_id: uuid.UUID) -> None:
        _, case = await self.row(conversation_id)
        async with self.sessions.begin() as session:
            await SuppressionRepository(session).add(case.customer_phone_hash)

    async def store(self, conversation_id: uuid.UUID, text: str) -> None:
        """A customer message nobody has handled yet: it arrived while the desk held the lock."""
        async with self.sessions.begin() as session:
            await ConversationRepository(session).add_message(
                conversation_id, sender=MessageSender.CUSTOMER, body=text
            )

    async def say(self, conversation_id: uuid.UUID, text: str) -> None:
        async with self.sessions.begin() as session:
            await ConversationRepository(session).add_message(
                conversation_id, sender=MessageSender.CUSTOMER, body=text
            )
        await self.conversations.drain(conversation_id)


@pytest.fixture
async def world(
    db_sessions: Sessions, db_engine: AsyncEngine, live_settings: Settings
) -> AsyncIterator[DeskWorld]:
    w = DeskWorld(db_sessions, db_engine, live_settings)
    await w.add_users()
    yield w


async def _ids(world: DeskWorld, view: ConversationView, **kwargs: Any) -> set[uuid.UUID]:
    page = await world.desk.page(view=view, user_id=world.me.id, **kwargs)
    return {item.conversation_id for item in page.items}


# ---------- the list ----------


@pytest.mark.parametrize(
    ("view", "expected"),
    [
        (ConversationView.QUEUE, {"queue", "abuse"}),
        (ConversationView.MINE, {"mine"}),
        (ConversationView.BOT, {"bot"}),
        (ConversationView.CLOSED, {"closed", "abuse"}),
        (ConversationView.ALL, set(STATES)),
    ],
)
async def test_each_tab_holds_its_own_conversations(
    world: DeskWorld, view: ConversationView, expected: set[str]
) -> None:
    ids = {state: await world.conversation(state) for state in STATES}

    assert await _ids(world, view) == {ids[state] for state in expected}


async def test_the_tab_counts_add_up(world: DeskWorld) -> None:
    for state in (*STATES, "queue", "bot"):
        await world.conversation(state)

    page = await world.desk.page(view=ConversationView.QUEUE, user_id=world.me.id)

    counts = page.counts.model_dump()
    assert counts == {"queue": 3, "mine": 1, "bot": 2, "closed": 2, "all": 8}


async def test_a_closed_case_i_held_is_not_mine_any_more(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")
    await world.desk.close(conversation_id, world.me)

    assert await _ids(world, ConversationView.MINE) == set()
    assert await _ids(world, ConversationView.CLOSED) == {conversation_id}


async def test_the_newest_activity_comes_first_and_pages_follow_on(world: DeskWorld) -> None:
    oldest, middle, newest = [await world.conversation() for _ in range(3)]
    for hours, conversation_id in enumerate((oldest, middle, newest)):
        await world.set_activity(conversation_id, NOW + timedelta(hours=hours))

    first = await world.desk.page(view=ConversationView.ALL, user_id=world.me.id, limit=2)
    assert [item.conversation_id for item in first.items] == [newest, middle]
    assert first.next_cursor is not None

    second = await world.desk.page(
        view=ConversationView.ALL,
        user_id=world.me.id,
        limit=2,
        cursor=PageCursor.decode(first.next_cursor),
    )
    assert [item.conversation_id for item in second.items] == [oldest]
    assert second.next_cursor is None


async def test_pages_neither_skip_nor_repeat_conversations_with_the_same_time(
    world: DeskWorld,
) -> None:
    created = [await world.conversation() for _ in range(5)]
    for conversation_id in created:
        await world.set_activity(conversation_id, NOW)
    # On a small table Postgres walks the (last_message_at, id) index and returns ties
    # in id order for free. With a bigger table or another filter it may sort instead,
    # and ties come back in any order: force that, so this checks our ORDER BY.
    async with world.sessions.begin() as session:
        for statement in (
            "SET LOCAL enable_indexscan = off",
            "SET LOCAL enable_indexonlyscan = off",
            "SET LOCAL enable_bitmapscan = off",
        ):
            await session.execute(text(statement))

    seen: list[uuid.UUID] = []
    cursor = None
    while True:
        page = await world.desk.page(
            view=ConversationView.ALL, user_id=world.me.id, limit=2, cursor=cursor
        )
        seen += [item.conversation_id for item in page.items]
        if page.next_cursor is None:
            break
        cursor = PageCursor.decode(page.next_cursor)

    assert sorted(seen) == sorted(created)


async def test_an_awb_finds_its_conversation(world: DeskWorld) -> None:
    wanted = await world.conversation(awb="AWBDESK000001")
    await world.conversation(awb="AWBDESK000002")

    assert await _ids(world, ConversationView.ALL, awb="AWBDESK000001") == {wanted}


async def test_a_summary_names_who_holds_the_conversation(world: DeskWorld) -> None:
    await world.conversation("colleague")

    page = await world.desk.page(view=ConversationView.ALL, user_id=world.me.id)

    (item,) = page.items
    assert item.desk_user == "bharat"
    assert item.handler is ConversationHandler.DESK
    assert item.case_status is CaseStatus.HANDED_OFF


# ---------- one conversation ----------


async def test_the_detail_shows_every_message_with_its_author(world: DeskWorld) -> None:
    conversation_id = await world.conversation()
    await world.desk.take_over(conversation_id, world.me)
    await world.desk.reply(conversation_id, world.me, "Hello, this is Asha from the desk.")

    detail = await world.desk.detail(conversation_id)

    shown = [(m.sender, m.author, m.body) for m in detail.messages]
    assert shown[0][0] is MessageSender.BOT  # the opener
    assert shown[1:] == [
        (MessageSender.SYSTEM, "asha", NOTE_TAKEN_OVER),
        (MessageSender.DESK, "asha", "Hello, this is Asha from the desk."),
    ]


async def test_the_detail_carries_the_customers_chat_link(world: DeskWorld) -> None:
    conversation_id = await world.conversation()
    started = NOW - timedelta(days=2)  # unlike its latest activity: the link counts from here
    async with world.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(created_at=started)
        )

    detail = await world.desk.detail(conversation_id)

    token = world.links.token_for(conversation_id)
    assert detail.chat_url == chat_link_url(FRONTEND_URL, token)
    assert detail.chat_link_expires_at == started + LINK_TTL


async def test_the_detail_says_when_the_customer_opted_out(world: DeskWorld) -> None:
    conversation_id = await world.conversation()
    assert (await world.desk.detail(conversation_id)).customer_opted_out is False

    await world.suppress(conversation_id)

    assert (await world.desk.detail(conversation_id)).customer_opted_out is True


async def test_an_unknown_conversation_is_not_found(world: DeskWorld) -> None:
    with pytest.raises(ConversationNotFoundError):
        await world.desk.detail(uuid.uuid4())
    with pytest.raises(ConversationNotFoundError):
        await world.desk.take_over(uuid.uuid4(), world.me)


# ---------- taking over ----------


async def test_taking_over_silences_the_bot(world: DeskWorld) -> None:
    conversation_id = await world.conversation()

    await world.desk.take_over(conversation_id, world.me)
    await world.say(conversation_id, "Tomorrow evening please")

    conversation, case = await world.row(conversation_id)
    assert conversation.handler is ConversationHandler.DESK
    assert conversation.desk_user_id == world.me.id
    assert case.status is CaseStatus.HANDED_OFF
    assert len(await world.messages(conversation_id, MessageSender.BOT)) == 1  # opener only


async def test_a_takeover_stops_a_write_the_bot_had_decided(world: DeskWorld) -> None:
    # docs/07: writes are sent under the conversation lock, which the takeover takes.
    conversation_id = await world.conversation()
    async with world.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                stage=ConversationStage.SUBMITTING,
                draft={
                    "action": "reattempt",
                    "date": "2026-12-24",
                    "slot": "evening",
                    "intent_id": "msg-1",
                    "submitted_at": NOW.isoformat(),
                },
            )
        )

    await world.desk.take_over(conversation_id, world.me)
    await world.conversations.recover()

    assert world.tms.calls() == []
    conversation, _ = await world.row(conversation_id)
    assert conversation.stage is not ConversationStage.SUBMITTING


async def test_taking_over_a_queued_conversation_claims_it(world: DeskWorld) -> None:
    conversation_id = await world.conversation("queue")

    await world.desk.take_over(conversation_id, world.me)

    conversation, _ = await world.row(conversation_id)
    assert conversation.desk_user_id == world.me.id
    assert await _ids(world, ConversationView.QUEUE) == set()
    assert await _ids(world, ConversationView.MINE) == {conversation_id}


async def test_taking_over_from_a_colleague_says_from_whom(world: DeskWorld) -> None:
    conversation_id = await world.conversation("colleague")

    await world.desk.take_over(conversation_id, world.me)

    (note,) = await world.messages(conversation_id, MessageSender.SYSTEM)
    assert note.body == "Took over from bharat."
    assert note.author_id == world.me.id
    conversation, _ = await world.row(conversation_id)
    assert conversation.desk_user_id == world.me.id


async def test_taking_over_twice_changes_nothing(world: DeskWorld) -> None:
    conversation_id = await world.conversation()

    await world.desk.take_over(conversation_id, world.me)
    await world.desk.take_over(conversation_id, world.me)

    assert len(await world.messages(conversation_id, MessageSender.SYSTEM)) == 1


async def test_a_closed_case_cannot_be_taken_over(world: DeskWorld) -> None:
    conversation_id = await world.conversation("closed")

    with pytest.raises(CaseClosedError):
        await world.desk.take_over(conversation_id, world.me)

    conversation, _ = await world.row(conversation_id)
    assert conversation.handler is ConversationHandler.BOT


async def test_picking_up_an_abuse_case_takes_it_off_the_queue(world: DeskWorld) -> None:
    conversation_id = await world.conversation("abuse")

    await world.desk.take_over(conversation_id, world.me)

    assert await _ids(world, ConversationView.QUEUE) == set()
    conversation, case = await world.row(conversation_id)
    # Still closed as the bot left it: picking it up only says who looked.
    assert (case.status, case.outcome) == (CaseStatus.CLOSED, CaseOutcome.ENDED_POLITELY)
    assert conversation.desk_user_id == world.me.id
    note = (await world.desk.detail(conversation_id)).messages[-1]
    assert (note.sender, note.body, note.author) == (MessageSender.SYSTEM, NOTE_PICKED_UP, "asha")


async def test_an_abuse_case_takes_no_reply_even_once_picked_up(world: DeskWorld) -> None:
    conversation_id = await world.conversation("abuse")
    await world.desk.take_over(conversation_id, world.me)

    with pytest.raises(CaseClosedError):
        await world.desk.reply(conversation_id, world.me, "Hello again")


async def test_an_abuse_case_is_picked_up_once(world: DeskWorld) -> None:
    conversation_id = await world.conversation("abuse")
    await world.desk.take_over(conversation_id, world.me)

    with pytest.raises(CaseClosedError):
        await world.desk.take_over(conversation_id, world.colleague)

    conversation, _ = await world.row(conversation_id)
    assert conversation.desk_user_id == world.me.id


@pytest.mark.parametrize("action", ["take_over", "reply", "close"])
async def test_every_desk_action_waits_while_the_bot_works(world: DeskWorld, action: str) -> None:
    conversation_id = await world.conversation("mine")
    before = await world.desk.detail(conversation_id)

    async with advisory_lock(
        world.engine, LockNamespace.CONVERSATION, str(conversation_id)
    ) as held:
        assert held
        with pytest.raises(ConversationBusyError):
            if action == "reply":
                await world.desk.reply(conversation_id, world.me, "Hello")
            elif action == "close":
                await world.desk.close(conversation_id, world.me)
            else:
                await world.desk.take_over(conversation_id, world.colleague)

    assert await world.desk.detail(conversation_id) == before


# ---------- replying ----------


async def test_a_reply_is_stored_as_the_desk_with_its_author(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")

    await world.desk.reply(conversation_id, world.me, "We will call you at 6.")

    (message,) = await world.messages(conversation_id, MessageSender.DESK)
    assert (message.body, message.author_id) == ("We will call you at 6.", world.me.id)


@pytest.mark.parametrize("state", ["bot", "queue", "colleague"])
async def test_only_the_person_holding_it_may_reply(world: DeskWorld, state: str) -> None:
    conversation_id = await world.conversation(state)

    with pytest.raises(NotYourConversationError):
        await world.desk.reply(conversation_id, world.me, "Hello")

    assert await world.messages(conversation_id, MessageSender.DESK) == []


async def test_an_opted_out_customer_is_never_messaged(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")
    await world.suppress(conversation_id)

    with pytest.raises(CustomerOptedOutError):
        await world.desk.reply(conversation_id, world.me, "Hello")

    assert await world.messages(conversation_id, MessageSender.DESK) == []


@pytest.mark.parametrize("stop", ["STOP", "message band karo", "मैसेज मत भेजो"])
async def test_a_stop_not_yet_handled_blocks_a_reply(world: DeskWorld, stop: str) -> None:
    # Not on the opt-out list yet: the bot handles it once the desk lets go of the lock.
    conversation_id = await world.conversation("mine")
    await world.store(conversation_id, stop)

    with pytest.raises(CustomerOptedOutError):
        await world.desk.reply(conversation_id, world.me, "Hello")

    assert await world.messages(conversation_id, MessageSender.DESK) == []


async def test_a_waiting_message_that_is_not_a_stop_lets_the_reply_through(
    world: DeskWorld,
) -> None:
    conversation_id = await world.conversation("mine")
    await world.store(conversation_id, "Please call me after 6")

    await world.desk.reply(conversation_id, world.me, "We will call you at 6.")

    assert len(await world.messages(conversation_id, MessageSender.DESK)) == 1


async def test_a_closed_case_takes_no_reply(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")
    await world.desk.close(conversation_id, world.me)

    with pytest.raises(CaseClosedError):
        await world.desk.reply(conversation_id, world.me, "Hello")


# ---------- closing ----------


async def test_closing_ends_the_case_as_closed_by_the_desk(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")

    await world.desk.close(conversation_id, world.me)

    _, case = await world.row(conversation_id)
    assert (case.status, case.outcome) == (CaseStatus.CLOSED, CaseOutcome.CLOSED_BY_DESK)
    (note,) = await world.messages(conversation_id, MessageSender.SYSTEM)
    assert (note.body, note.author_id) == (NOTE_CLOSED, world.me.id)


@pytest.mark.parametrize("state", ["bot", "queue", "colleague"])
async def test_only_the_person_holding_it_may_close_it(world: DeskWorld, state: str) -> None:
    conversation_id = await world.conversation(state)

    with pytest.raises(NotYourConversationError):
        await world.desk.close(conversation_id, world.me)

    _, case = await world.row(conversation_id)
    assert case.status is not CaseStatus.CLOSED


async def test_a_closed_case_cannot_be_closed_again(world: DeskWorld) -> None:
    conversation_id = await world.conversation("mine")
    await world.desk.close(conversation_id, world.me)

    with pytest.raises(CaseClosedError):
        await world.desk.close(conversation_id, world.me)


# ---------- the timeline (Phase 17) ----------


async def test_a_takeover_and_a_desk_close_are_on_the_timeline_with_who(
    world: DeskWorld,
) -> None:
    conversation_id = await world.conversation()

    await world.desk.take_over(conversation_id, world.me)
    await world.desk.close(conversation_id, world.me)

    events = (await world.desk.detail(conversation_id)).timeline
    assert [(e.kind, e.actor) for e in events] == [
        (Event.NDR_RECEIVED, None),
        (Event.CONTACTED, None),
        (Event.TAKEN_OVER, "asha"),
        (Event.RESOLVED, "asha"),
    ]
    assert events[-1].detail.outcome is CaseOutcome.CLOSED_BY_DESK


async def test_picking_up_an_abuse_case_is_on_the_timeline(world: DeskWorld) -> None:
    conversation_id = await world.conversation("abuse")

    await world.desk.take_over(conversation_id, world.me)

    last = (await world.desk.detail(conversation_id)).timeline[-1]
    assert (last.kind, last.actor) == (Event.TAKEN_OVER, "asha")


# ---------- filters (Phase 17) ----------


async def test_each_filter_narrows_the_list(world: DeskWorld) -> None:
    hindi = await world.conversation(
        brand="Alpha", reason_code=ReasonCode.ADDRESS_ISSUE, preferred_language=Language.HI
    )
    tamil = await world.conversation(
        brand="Beta", reason_code=ReasonCode.COD_NOT_READY, preferred_language=Language.TA
    )
    queued = await world.conversation("queue", brand="Beta")
    view = ConversationView.ALL

    assert await _ids(world, view, filters=DeskFilters(brand="Beta")) == {tamil, queued}
    assert await _ids(world, view, filters=DeskFilters(reason_code=ReasonCode.ADDRESS_ISSUE)) == {
        hindi
    }
    assert await _ids(world, view, filters=DeskFilters(language=Language.TA)) == {tamil}
    assert await _ids(world, view, filters=DeskFilters(case_status=CaseStatus.HANDED_OFF)) == {
        queued
    }
    assert await _ids(world, view, filters=DeskFilters(brand="Beta", language=Language.TA)) == {
        tamil
    }


async def test_the_tab_counts_follow_the_filters(world: DeskWorld) -> None:
    await world.conversation("queue", brand="Alpha")
    await world.conversation("queue", brand="Beta")
    await world.conversation("bot", brand="Beta")

    page = await world.desk.page(
        view=ConversationView.QUEUE, user_id=world.me.id, filters=DeskFilters(brand="Beta")
    )

    assert (page.counts.queue, page.counts.bot, page.counts.all) == (1, 1, 2)


async def test_the_brands_are_listed_once_each_in_order(world: DeskWorld) -> None:
    for brand in ("Gamma", "Alpha", "Gamma", "Beta"):
        await world.conversation(brand=brand)

    assert await world.desk.brands() == ["Alpha", "Beta", "Gamma"]
