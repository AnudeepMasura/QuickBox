"""A burst of customer messages and desk actions at once (docs/08: database pool).

The API answers every chat message in a background task. An answer holds the
conversation's advisory lock (a connection) while the model thinks, and needs a
session meanwhile; one that writes (STOP) also takes the TMS write lock while it
holds the first. A desk action holds the lock and needs a session too. A burst
bigger than the pools must wait its turn: it must never stall them, lose answers
or hand customers to the desk.
"""

import asyncio
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import anyio
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.database import (
    DB_CONNECT_TIMEOUT_SECONDS,
    ENGINE_OPTIONS,
    LOCK_POOL_OPTIONS,
    POOL_OPTIONS,
)
from app.integrations.llm import LlmResult
from app.integrations.llm.base import OutputT
from app.models import CaseEvent, Conversation, Message, NdrCase, TmsAction
from app.models.enums import ConversationHandler, MessageSender
from app.models.ops_user import OpsUser
from app.models.suppression import Suppression
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.security.chat_links import ChatLinkSigner
from app.services.conversation import NOTE_BOT_FAILED, NOTE_BOT_FAILED_ON_STOP
from app.services.conversation_factory import build_conversation_service
from app.services.desk import DeskService
from app.services.ops_auth import OpsIdentity
from app.services.outreach import OutreachService
from tests import tms_payloads as fake
from tests.factories import make_new_case, make_ops_user
from tests.llm_fakes import FakeLlm
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

# More of each at once than either pool has connections.
ANSWERS = 20
STOPS = 25
TAKEOVERS = 20
# The model thinking, with the conversation lock held.
LLM_SECONDS = 0.3
# Production waits 30 s for a pooled connection; the test gives up sooner, same failure.
POOL_TIMEOUT_SECONDS = 2
OFF_TOPIC = "who won the cricket match yesterday"


class ThinkingLlm(FakeLlm):
    async def generate(
        self, *, instructions: str, prompt: str, schema: type[OutputT]
    ) -> LlmResult[OutputT]:
        await anyio.sleep(LLM_SECONDS)
        return await super().generate(instructions=instructions, prompt=prompt, schema=schema)


def is_the_windows_close_race(context: dict[str, Any]) -> bool:
    """asyncio's Windows proactor loop shutting down a socket Postgres already closed.

    CPython, not this code: reproduced with SQLAlchemy and asyncpg alone, at random,
    when a pool closes connections (an overflow one checked in, or at dispose).
    Production runs on Linux, where this loop is not used.
    """
    return (
        sys.platform == "win32"
        and isinstance(context.get("exception"), ConnectionResetError)
        and "_call_connection_lost" in repr(context.get("handle"))
    )


@pytest.fixture
async def windows_close_race_ignored() -> AsyncIterator[None]:
    """Every other error the loop reports still fails the test."""
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()

    def handler(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        if is_the_windows_close_race(context):
            return
        if previous is None:
            loop.default_exception_handler(context)
        else:
            previous(loop, context)

    loop.set_exception_handler(handler)
    yield
    loop.set_exception_handler(previous)


def pooled_engine(settings: Settings, schema: str, pool: dict[str, Any]) -> AsyncEngine:
    """A production pool in the test schema (the usual test engine has no pool)."""
    return create_async_engine(
        settings.database_url.get_secret_value(),
        connect_args={
            "timeout": DB_CONNECT_TIMEOUT_SECONDS,
            "server_settings": {"search_path": schema},
        },
        pool_timeout=POOL_TIMEOUT_SECONDS,
        **ENGINE_OPTIONS,
        **pool,
    )


@pytest.fixture
async def engines(
    live_settings: Settings, migrated_schema: str
) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    """(sessions, locks): the two pools every process opens."""
    db = pooled_engine(live_settings, migrated_schema, POOL_OPTIONS)
    locks = pooled_engine(live_settings, migrated_schema, LOCK_POOL_OPTIONS)
    yield db, locks
    await db.dispose()
    await locks.dispose()


async def open_conversations(sessions: Sessions, count: int) -> tuple[list[uuid.UUID], ...]:
    """`count` committed cases with an open conversation: (case ids, conversation ids)."""
    async with sessions.begin() as session:
        cases = CaseRepository(session)
        case_ids = [(await cases.add_if_new(make_new_case()))[0].id for _ in range(count)]
    await OutreachService(sessions).open_conversations()
    async with sessions() as session:
        query = select(Conversation.id).where(Conversation.case_id.in_(case_ids))
        return case_ids, list((await session.scalars(query)).all())


# Requested before the engines, so it is still in place while they are disposed.
@pytest.mark.usefixtures("windows_close_race_ignored")
async def test_a_burst_bigger_than_the_pools_is_served_without_stalling(
    live_settings: Settings, engines: tuple[AsyncEngine, AsyncEngine]
) -> None:
    db, locks = engines
    sessions = async_sessionmaker(db, expire_on_commit=False)
    tms = FakeTms(*[ok(fake.shipment_state(opted_out=True))] * STOPS)
    conversations = build_conversation_service(
        live_settings,
        sessions=sessions,
        lock_engine=locks,
        tms=make_client(tms, FakeLimiter(), Recorder(), max_attempts=1),
        llm=ThinkingLlm(*[{"intent": "off_topic"}] * ANSWERS),
    )
    desk = DeskService(
        sessions,
        lock_engine=locks,
        links=ChatLinkSigner(SecretStr("load-test-only-not-a-real-secret-0123456789")),
        frontend_url="http://localhost:3000",
        link_ttl=timedelta(days=1),
    )
    case_ids: list[uuid.UUID] = []
    agent = make_ops_user()
    try:
        # Committed rows on real connections: concurrency needs them. Removed at the end.
        async with sessions.begin() as session:
            session.add(agent)
        user = OpsIdentity(id=agent.id, username=agent.username, role=agent.role)
        answer_cases, answering = await open_conversations(sessions, ANSWERS)
        stop_cases, stopping = await open_conversations(sessions, STOPS)
        desk_cases, taken = await open_conversations(sessions, TAKEOVERS)
        case_ids = answer_cases + stop_cases + desk_cases
        async with sessions.begin() as session:
            messages = ConversationRepository(session)
            for conversation_id in answering:
                await messages.add_message(
                    conversation_id, sender=MessageSender.CUSTOMER, body=OFF_TOPIC
                )
            for conversation_id in stopping:
                await messages.add_message(
                    conversation_id, sender=MessageSender.CUSTOMER, body="STOP"
                )
        assert (len(answering), len(stopping), len(taken)) == (ANSWERS, STOPS, TAKEOVERS)

        failures: list[str] = []

        async def safely(work: Any, conversation_id: uuid.UUID, *args: Any) -> None:
            try:
                await work(conversation_id, *args)
            except Exception as error:
                # In production: logged by the background task, the answer lost.
                failures.append(type(error).__name__)

        async with anyio.create_task_group() as tasks:
            for conversation_id in answering + stopping:
                tasks.start_soon(safely, conversations.drain, conversation_id)
            for conversation_id in taken:
                tasks.start_soon(safely, desk.take_over, conversation_id, user)

        assert failures == []
        customer = aliased(Message)
        async with sessions() as session:
            handlers = dict(
                (
                    await session.execute(
                        select(Conversation.id, Conversation.handler).where(
                            Conversation.id.in_(answering + taken)
                        )
                    )
                ).all()
            )
            # A bot message after the customer's: the answer, not the opener.
            answered = (
                await session.scalars(
                    select(Message.conversation_id).where(
                        Message.conversation_id.in_(answering),
                        Message.sender == MessageSender.BOT,
                        exists().where(
                            customer.conversation_id == Message.conversation_id,
                            customer.sender == MessageSender.CUSTOMER,
                            customer.id < Message.id,
                        ),
                    )
                )
            ).all()
            failed_notes = (
                await session.scalars(
                    select(Message.id).where(
                        Message.sender == MessageSender.SYSTEM,
                        Message.body.in_([NOTE_BOT_FAILED, NOTE_BOT_FAILED_ON_STOP]),
                        Message.conversation_id.in_(answering + stopping),
                    )
                )
            ).all()
        assert {handlers[c] for c in answering} == {ConversationHandler.BOT}
        assert {handlers[c] for c in taken} == {ConversationHandler.DESK}
        assert set(answered) == set(answering)
        assert failed_notes == []
        opt_outs = [call for call in tms.calls() if call.endswith("/opt-out")]
        assert len(opt_outs) == STOPS  # every STOP reached the TMS at once, none left to retry
    finally:
        async with sessions.begin() as session:
            conversations_of = select(Conversation.id).where(Conversation.case_id.in_(case_ids))
            await session.execute(
                delete(Message).where(Message.conversation_id.in_(conversations_of))
            )
            await session.execute(delete(Conversation).where(Conversation.case_id.in_(case_ids)))
            await session.execute(delete(TmsAction).where(TmsAction.case_id.in_(case_ids)))
            await session.execute(delete(CaseEvent).where(CaseEvent.case_id.in_(case_ids)))
            await session.execute(
                delete(Suppression).where(Suppression.source_case_id.in_(case_ids))
            )
            await session.execute(delete(NdrCase).where(NdrCase.id.in_(case_ids)))
            await session.execute(delete(OpsUser).where(OpsUser.id == agent.id))


def test_the_filter_lets_every_other_loop_error_through() -> None:
    other_callback = "<Handle _ProactorReadPipeTransport._loop_reading()>"
    assert not is_the_windows_close_race({"exception": RuntimeError("a real bug")})
    assert not is_the_windows_close_race(
        {"exception": ConnectionResetError(), "handle": other_callback}
    )
