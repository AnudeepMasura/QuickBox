"""The customer chat API (Phase 8): the signed link opens one conversation; messages
go in through it and the bot answers in the background.

End to end over HTTP against the real database and Redis, with the scripted fake
TMS and fake LLM behind the real ConversationService.
"""

import logging
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import httpx
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.api.deps import get_conversation_service, get_customer_chat_service
from app.core.config import Settings
from app.main import create_app
from app.models import CaseEvent, Conversation, Message, NdrCase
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
from app.schemas.chat import MAX_CHAT_MESSAGE_CHARS
from app.security.chat_links import ChatLinkSigner
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.customer_chat import CustomerChatService, OpenChat
from app.services.outreach import OutreachService
from app.services.tms_writes import TmsWriteService
from tests import tms_payloads as fake
from tests.factories import make_new_case
from tests.llm_fakes import FakeLlm
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

# Wednesday 23 December 2026, 10:00 IST: what the bot thinks "now" is.
NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
LINK_TTL = timedelta(days=7)
MAX_MESSAGES_PER_MINUTE = 4
MESSAGE_LIMIT = 50
LINK_HEADER = "X-Chat-Token"
OPS_CONTACT = "the Test ops desk"
SHIPMENT = f"/v1/shipments/{fake.SYNTHETIC_AWB}"
OPENER_START = "Hi "
# Long enough for a send to reach Postgres and take its message id, if nothing stops it.
SEND_REACHES_THE_DATABASE_SECONDS = 0.3


class World:
    def __init__(
        self, sessions: Sessions, engine: AsyncEngine, redis: Redis, settings: Settings
    ) -> None:
        self.sessions = sessions
        self.engine = engine
        self.tms = FakeTms()
        self.llm = FakeLlm()
        self.conversations: ConversationService | None = self.conversation_service()
        self.links = ChatLinkSigner(settings.secret_key)
        self.chat = CustomerChatService(
            sessions,
            links=self.links,
            link_ttl=LINK_TTL,
            rate_limit=ChatRateLimit(redis, max_messages=MAX_MESSAGES_PER_MINUTE),
            message_limit=MESSAGE_LIMIT,
        )
        self.app = create_app(settings)
        self.app.dependency_overrides[get_customer_chat_service] = lambda: self.chat
        self.app.dependency_overrides[get_conversation_service] = lambda: self.conversations
        # In the test's own event loop: the session factory's connection belongs to it.
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test"
        )
        self.case_id: uuid.UUID
        self.conversation_id: uuid.UUID
        self.token: str

    def conversation_service(
        self, kind: type[ConversationService] = ConversationService
    ) -> ConversationService:
        client = make_client(self.tms, FakeLimiter(), Recorder(), max_attempts=1)
        return kind(
            self.sessions,
            agent=UnderstandingAgent(self.llm),
            tms=client,
            writes=TmsWriteService(
                self.sessions, client, lock_engine=self.engine, clock=lambda: NOW
            ),
            lock_engine=self.engine,
            ops_contact=OPS_CONTACT,
            llm_call_limit=2,
            clock=lambda: NOW,
        )

    async def start(self, **case: Any) -> None:
        values = {"awb": fake.SYNTHETIC_AWB, "preferred_language": Language.EN} | case
        async with self.sessions.begin() as session:
            new_case, _ = await CaseRepository(session).add_if_new(make_new_case(**values))
            self.case_id = new_case.id
        await OutreachService(self.sessions).open_conversations()
        async with self.sessions() as session:
            query = select(Conversation.id).where(Conversation.case_id == self.case_id)
            self.conversation_id = (await session.scalars(query)).one()
        self.token = self.links.token_for(self.conversation_id)

    async def view(self, token: str | None = None) -> httpx.Response:
        return await self.http.get(
            "/api/v1/chat/conversation", headers={LINK_HEADER: token or self.token}
        )

    async def say(self, text: str, token: str | None = None) -> httpx.Response:
        return await self.http.post(
            "/api/v1/chat/messages",
            json={"text": text},
            headers={LINK_HEADER: token or self.token},
        )

    async def shown(self) -> list[tuple[str, str]]:
        response = await self.view()
        assert response.status_code == 200
        return [(m["sender"], m["body"]) for m in response.json()["messages"]]

    async def stored(self, sender: MessageSender) -> list[str]:
        async with self.sessions() as session:
            query = (
                select(Message.body)
                .where(Message.conversation_id == self.conversation_id, Message.sender == sender)
                .order_by(Message.id)
            )
            return list((await session.scalars(query)).all())

    async def age_link_by(self, age: timedelta) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == self.conversation_id)
                .values(created_at=datetime.now(UTC) - age)
            )

    async def note(self, body: str) -> None:
        async with self.sessions.begin() as session:
            await ConversationRepository(session).add_message(
                self.conversation_id, sender=MessageSender.SYSTEM, body=body
            )

    async def case(self) -> NdrCase:
        async with self.sessions() as session:
            found = await session.get(NdrCase, self.case_id, populate_existing=True)
            assert found is not None
            return found


@pytest.fixture
async def world(
    db_sessions: Sessions, db_engine: AsyncEngine, redis: Redis, live_settings: Settings
) -> AsyncIterator[World]:
    w = World(db_sessions, db_engine, redis, live_settings)
    await w.start()
    yield w
    await redis.delete(ChatRateLimit.key_for(w.conversation_id))
    await w.http.aclose()


def error_code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


# ---------- reading the conversation ----------


async def test_the_link_opens_the_conversation_with_the_opener(world: World) -> None:
    response = await world.view()

    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "en"
    assert body["brand"] == (await world.case()).brand
    assert body["status"] == "bot"
    ((sender, opener),) = await world.shown()
    assert sender == "bot" and opener.startswith(OPENER_START)
    assert set(body["messages"][0]) == {"sender", "body", "sent_at"}


async def test_desk_notes_are_never_shown_to_the_customer(world: World) -> None:
    note = f"internal note {secrets.token_hex(4)}"
    await world.note(note)

    assert note not in str(await world.shown())


async def test_only_the_latest_messages_are_shown_oldest_first(world: World) -> None:
    async with world.sessions.begin() as session:
        repository = ConversationRepository(session)
        for n in range(MESSAGE_LIMIT + 5):
            await repository.add_message(
                world.conversation_id, sender=MessageSender.CUSTOMER, body=f"line {n}"
            )

    shown = await world.shown()

    assert len(shown) == MESSAGE_LIMIT
    assert shown[0][1] == "line 5" and shown[-1][1] == f"line {MESSAGE_LIMIT + 4}"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {LINK_HEADER: ""},
        {LINK_HEADER: "not-a-chat-link"},
        {LINK_HEADER: "A" * 43},
    ],
)
async def test_no_link_or_a_made_up_one_is_a_404(world: World, headers: dict[str, str]) -> None:
    response = await world.http.get("/api/v1/chat/conversation", headers=headers)

    assert response.status_code == 404
    assert error_code(response) == "not_found"


async def test_a_signed_link_to_no_conversation_is_a_404(world: World) -> None:
    response = await world.view(world.links.token_for(uuid.uuid4()))

    assert response.status_code == 404


async def test_a_link_signed_with_another_key_is_a_404(world: World) -> None:
    forged = ChatLinkSigner(SecretStr(secrets.token_urlsafe(32))).token_for(world.conversation_id)

    response = await world.view(forged)

    assert response.status_code == 404


async def test_an_expired_link_is_gone(world: World) -> None:
    await world.age_link_by(LINK_TTL + timedelta(minutes=1))

    response = await world.view()

    assert response.status_code == 410
    assert error_code(response) == "gone"


async def test_a_link_works_until_it_expires(world: World) -> None:
    await world.age_link_by(LINK_TTL - timedelta(minutes=1))

    assert (await world.view()).status_code == 200


async def test_the_status_follows_who_is_answering(world: World) -> None:
    async with world.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == world.conversation_id)
            .values(handler=ConversationHandler.DESK)
        )
        await session.execute(
            update(NdrCase).where(NdrCase.id == world.case_id).values(status=CaseStatus.HANDED_OFF)
        )
    assert (await world.view()).json()["status"] == "desk"

    async with world.sessions.begin() as session:
        await CaseRepository(session).close(world.case_id, CaseOutcome.SUPPRESSED)
    assert (await world.view()).json()["status"] == "closed"


async def test_a_customer_on_the_opt_out_list_sees_a_closed_chat(world: World) -> None:
    case = await world.case()
    async with world.sessions.begin() as session:
        await SuppressionRepository(session).add(case.customer_phone_hash)

    assert (await world.view()).json()["status"] == "closed"


async def test_the_conversation_follows_the_customers_language(world: World) -> None:
    async with world.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == world.conversation_id)
            .values(language=Language.TA)
        )

    assert (await world.view()).json()["language"] == "ta"


# ---------- sending a message ----------


async def test_a_message_is_stored_and_the_bot_answers_it(world: World) -> None:
    response = await world.say("Please come tomorrow evening")

    assert response.status_code == 202
    shown = await world.shown()
    assert shown[1] == ("customer", "Please come tomorrow evening")
    sender, read_back = shown[2]
    assert sender == "bot" and "Thursday 24 December" in read_back
    assert world.tms.calls() == []  # read back first, nothing written yet


async def test_stop_through_the_chat_opts_the_customer_out(world: World) -> None:
    world.tms.script.append(ok(fake.shipment_state(opted_out=True)))

    assert (await world.say("STOP")).status_code == 202

    assert world.tms.calls() == [f"POST {SHIPMENT}/opt-out"]
    case = await world.case()
    assert (case.status, case.outcome) == (CaseStatus.CLOSED, CaseOutcome.OPTED_OUT)
    assert (await world.view()).json()["status"] == "closed"


async def test_a_message_sent_while_the_bot_stores_an_answer_comes_after_that_answer(
    db_engine: AsyncEngine, redis: Redis, live_settings: Settings
) -> None:
    # The bot stores each answer under the conversation's row lock. A message sent
    # meanwhile must sort after it: a STOP must never sit before an answer that was
    # decided without it (R-20). Messages are ordered by id.
    # Real connections and committed rows: db_sessions shares one connection, and a
    # row lock never blocks the connection that holds it.
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    links = ChatLinkSigner(live_settings.secret_key)
    service = CustomerChatService(
        sessions,
        links=links,
        link_ttl=LINK_TTL,
        rate_limit=ChatRateLimit(redis, max_messages=MAX_MESSAGES_PER_MINUTE),
        message_limit=MESSAGE_LIMIT,
    )
    async with sessions.begin() as session:
        case, _ = await CaseRepository(session).add_if_new(make_new_case())
        conversation = await ConversationRepository(session).open(case.id, language=Language.EN)
        case_id, conversation_id = case.id, conversation.id
    try:
        chat = await service.open(links.token_for(conversation_id))
        async with anyio.create_task_group() as tasks:
            async with sessions.begin() as session:
                await session.execute(
                    select(Conversation.id)
                    .where(Conversation.id == conversation_id)
                    .with_for_update()
                )
                tasks.start_soon(service.send, chat, "STOP")
                await anyio.sleep(SEND_REACHES_THE_DATABASE_SECONDS)
                answer = await ConversationRepository(session).add_message(
                    conversation_id, sender=MessageSender.BOT, body="An answer."
                )
                answer_id = answer.id

        async with sessions() as session:
            stop_id = await session.scalar(
                select(Message.id).where(
                    Message.conversation_id == conversation_id,
                    Message.sender == MessageSender.CUSTOMER,
                )
            )
        assert stop_id is not None and stop_id > answer_id
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Message).where(Message.conversation_id == conversation_id))
            await session.execute(delete(Conversation).where(Conversation.id == conversation_id))
            await session.execute(delete(CaseEvent).where(CaseEvent.case_id == case_id))
            await session.execute(delete(NdrCase).where(NdrCase.id == case_id))
        await redis.delete(ChatRateLimit.key_for(conversation_id))


async def test_sending_returns_the_stored_messages_id(world: World) -> None:
    # Phase 15: the evaluator API returns the answers that come after its message.
    message_id = await world.chat.send(OpenChat(world.conversation_id), "hello")

    async with world.sessions() as session:
        stored = await session.scalar(
            select(Message.id).where(
                Message.conversation_id == world.conversation_id,
                Message.sender == MessageSender.CUSTOMER,
            )
        )
    assert message_id == stored


async def test_the_text_is_stored_without_surrounding_space(world: World) -> None:
    await world.say("  Please come tomorrow evening \n")

    assert (await world.stored(MessageSender.CUSTOMER)) == ["Please come tomorrow evening"]


async def test_without_a_conversation_service_the_message_waits_for_the_worker(
    world: World,
) -> None:
    world.conversations = None  # no TMS key in this process: recover() answers it later

    response = await world.say("Please come tomorrow evening")

    assert response.status_code == 202
    assert (await world.stored(MessageSender.CUSTOMER)) == ["Please come tomorrow evening"]
    assert len(await world.stored(MessageSender.BOT)) == 1  # the opener only


async def test_a_failure_while_answering_is_logged_and_the_message_kept(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(ConversationService):
        async def drain(self, conversation_id: uuid.UUID) -> bool:
            raise RuntimeError("database went away")

    world.conversations = world.conversation_service(Broken)
    caplog.set_level(logging.ERROR)

    response = await world.say("Please come tomorrow evening")

    assert response.status_code == 202
    assert (await world.stored(MessageSender.CUSTOMER)) == ["Please come tomorrow evening"]
    assert "answering a chat message failed" in caplog.text
    assert "tomorrow evening" not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        {"text": ""},
        {"text": "   \n\t "},
        {"text": "x" * (MAX_CHAT_MESSAGE_CHARS + 1)},
        {"text": "come at 5\x00pm"},
        {"text": 42},
        {},
        {"text": "hello", "sender": "bot"},
    ],
)
async def test_a_bad_message_is_refused_and_nothing_stored(
    world: World, body: dict[str, Any]
) -> None:
    response = await world.http.post(
        "/api/v1/chat/messages", json=body, headers={LINK_HEADER: world.token}
    )

    assert response.status_code == 422
    details = response.json()["error"]["details"]
    assert details and all(set(detail) == {"loc", "msg", "type"} for detail in details)
    assert (await world.stored(MessageSender.CUSTOMER)) == []


async def test_a_lone_surrogate_is_refused_not_a_500(world: World) -> None:
    # Legal in JSON, but it has no UTF-8 form: the database would fail on it.
    response = await world.http.post(
        "/api/v1/chat/messages",
        content=b'{"text": "come at \\ud800 5pm"}',
        headers={LINK_HEADER: world.token, "Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert (await world.stored(MessageSender.CUSTOMER)) == []


async def test_the_longest_message_allowed_is_accepted(world: World) -> None:
    world.conversations = None

    response = await world.say("x" * MAX_CHAT_MESSAGE_CHARS)

    assert response.status_code == 202


async def test_a_refused_message_does_not_echo_what_was_typed(world: World) -> None:
    secret = "9" * 10 + " " + "y" * MAX_CHAT_MESSAGE_CHARS

    response = await world.say(secret)

    assert response.status_code == 422
    assert "9999999999" not in response.text


async def test_a_made_up_link_is_a_404_even_with_a_bad_body(world: World) -> None:
    # The link is checked before the body: a stranger learns nothing about the API.
    response = await world.http.post(
        "/api/v1/chat/messages", json={"wrong": True}, headers={LINK_HEADER: "A" * 43}
    )

    assert response.status_code == 404


async def test_sending_to_an_expired_link_is_gone_and_nothing_is_stored(world: World) -> None:
    await world.age_link_by(LINK_TTL + timedelta(minutes=1))

    response = await world.say("Please come tomorrow evening")

    assert response.status_code == 410
    assert (await world.stored(MessageSender.CUSTOMER)) == []


async def test_messages_past_the_rate_limit_are_refused_and_not_stored(world: World) -> None:
    world.conversations = None
    for n in range(MAX_MESSAGES_PER_MINUTE):
        assert (await world.say(f"message {n}")).status_code == 202

    refused = await world.say("one too many")

    assert refused.status_code == 429
    assert error_code(refused) == "too_many_requests"
    assert 1 <= int(refused.headers["retry-after"]) <= 60
    assert "one too many" not in await world.stored(MessageSender.CUSTOMER)


async def test_what_the_customer_types_never_reaches_the_logs(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    typed = f"Flat {secrets.randbelow(900) + 100}, Rose Villa, Kadamba Road"

    await world.say(typed)
    await world.view()

    assert typed not in caplog.text
    assert world.token not in caplog.text
