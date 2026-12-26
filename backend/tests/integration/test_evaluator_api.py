"""The evaluator API (Phase 15, docs/13-evaluator-api.md): the challenge's exact contract.

    POST /api/eval/conversations                 {"awb", "tms_api_key"}
         -> {"conversation_id", "messages": [{"text"}]}
    POST /api/eval/conversations/{id}/messages   {"text"}
         -> {"messages": [{"text"}]}

End to end over HTTP against the real database and Redis, the real ConversationService
and TmsWriteService, with a fake TMS sandbox behind them that keeps one scripted fake
TMS per tenant key (unknown key: 401, like the real one) and a fake LLM. The server's own
feed TMS is a separate fake that must never be called. The app's own dependencies build
the services from app.state, set here as the lifespan would.
"""

import logging
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import anyio
import httpx
import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.core.config import Settings
from app.integrations.tms.schemas import TmsNdr
from app.main import create_app
from app.models import CaseEvent, Conversation, EvalTenant, Message, NdrCase, TmsAction
from app.models.enums import (
    CaseStatus,
    ConversationHandler,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from app.repositories.suppressions import SuppressionRepository
from app.security.pii import evaluation_phone_domain, hash_phone
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.evaluator import (
    EVAL_MESSAGES_KEY_PREFIX,
    EVAL_STARTS_KEY_PREFIX,
    UNVERIFIED_STARTS_SUBJECT,
)
from app.services.ndr_ingestion import NdrIngestionService
from app.services.outreach import OutreachService
from app.services.tms_writes import TmsWriteService
from tests import tms_payloads as fake
from tests.llm_fakes import FakeLlm
from tests.tenant_fakes import eval_tenants, new_tenant_key
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, err, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

# Wednesday 23 December 2026, 10:00 IST: what the bot thinks "now" is.
NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
OPS_CONTACT = "the Test ops desk"
START = "/api/eval/conversations"
AWB = fake.SYNTHETIC_AWB
SHIPMENT = f"/v1/shipments/{AWB}"
FIND_NDR = "GET /v1/ndr"
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TAMIL = re.compile(r"[\u0B80-\u0BFF]")


class SandboxTms:
    """The TMS sandbox: each key has its own tenant (own fake TMS); others get a 401."""

    def __init__(self) -> None:
        self.tenants: dict[str, FakeTms] = {}

    def tenant(self) -> tuple[SecretStr, FakeTms]:
        key = new_tenant_key()
        tms = FakeTms()
        self.tenants[f"Bearer {key.get_secret_value()}"] = tms
        return key, tms

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        tms = self.tenants.get(request.headers.get("Authorization", ""))
        if tms is None:
            return err(401, "UNAUTHORIZED")
        return tms(request)


class Evaluator:
    def __init__(
        self, sessions: Sessions, engine: AsyncEngine, redis: Redis, settings: Settings
    ) -> None:
        self.sessions = sessions
        self.engine = engine
        self.redis = redis
        self.settings = settings.model_copy(
            update={
                "enable_eval_endpoints": True,
                "tms_api_key": SecretStr("synthetic-feed-key"),
                "eval_max_starts_per_minute": 1000,
            }
        )
        self.feed_tms = FakeTms()  # the server's own key: an evaluator must never reach it
        self.sandbox = SandboxTms()
        self.llm = FakeLlm()  # no answers: every message here is settled by the rules
        self.tenants = eval_tenants(
            sessions,
            redis,
            self.settings,
            httpx2.MockTransport(self.sandbox),
            secret=self.settings.secret_key,
        )
        self.app = create_app(self.settings)
        self.conversations = self.conversation_service()
        # What the lifespan sets (httpx's ASGI transport does not run it).
        self.app.state.db_sessions = sessions
        self.app.state.db_lock_engine = engine
        self.app.state.redis = redis
        self.app.state.eval_tenants = self.tenants
        self.app.state.conversations = self.conversations
        # No Authorization header: the contract has no token of its own.
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test"
        )
        self.conversation_ids: list[str] = []

    def conversation_service(self) -> ConversationService:
        feed = make_client(self.feed_tms, FakeLimiter(), Recorder(), max_attempts=1)
        return ConversationService(
            self.sessions,
            agent=UnderstandingAgent(self.llm),
            tms=feed,
            writes=TmsWriteService(
                self.sessions,
                feed,
                lock_engine=self.engine,
                clock=lambda: NOW,
                tenants=self.tenants,
            ),
            lock_engine=self.engine,
            ops_contact=OPS_CONTACT,
            llm_call_limit=2,
            clock=lambda: NOW,
            tenants=self.tenants,
        )

    def tenant(self, *, awb: str = AWB, **ndr: Any) -> tuple[SecretStr, FakeTms]:
        """A new sandbox tenant whose TMS will answer one `?awb=` lookup with this NDR."""
        key, tms = self.sandbox.tenant()
        tms.script.append(ok(fake.ndr_page([fake.ndr(awb=awb, **ndr)])))
        return key, tms

    async def start(self, key: SecretStr, awb: str = AWB) -> httpx.Response:
        response = await self.http.post(
            START, json={"awb": awb, "tms_api_key": key.get_secret_value()}
        )
        if response.status_code == 200:
            self.conversation_ids.append(response.json()["conversation_id"])
        return response

    async def started(self, key: SecretStr, awb: str = AWB) -> str:
        response = await self.start(key, awb)
        assert response.status_code == 200, response.text
        return str(response.json()["conversation_id"])

    async def say(self, conversation_id: str, text_: str) -> httpx.Response:
        return await self.http.post(f"{START}/{conversation_id}/messages", json={"text": text_})

    async def replies(self, conversation_id: str, text_: str) -> list[str]:
        response = await self.say(conversation_id, text_)
        assert response.status_code == 200, response.text
        return [m["text"] for m in response.json()["messages"]]

    async def case_of(self, conversation_id: str) -> NdrCase:
        async with self.sessions() as session:
            query = (
                select(NdrCase)
                .join(Conversation, Conversation.case_id == NdrCase.id)
                .where(Conversation.id == uuid.UUID(conversation_id))
                .execution_options(populate_existing=True)
            )
            return (await session.scalars(query)).one()

    async def actions_of(self, conversation_id: str) -> list[TmsAction]:
        case = await self.case_of(conversation_id)
        async with self.sessions() as session:
            query = select(TmsAction).where(TmsAction.case_id == case.id)
            return list((await session.scalars(query)).all())

    async def bot_messages(self, conversation_id: str) -> list[str]:
        async with self.sessions() as session:
            query = (
                select(Message.body)
                .where(
                    Message.conversation_id == uuid.UUID(conversation_id),
                    Message.sender == MessageSender.BOT,
                )
                .order_by(Message.id)
            )
            return list((await session.scalars(query)).all())

    async def count(self, model: type[Any]) -> int:
        async with self.sessions() as session:
            return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def _close(e: Evaluator, redis: Redis) -> None:
    for conversation_id in e.conversation_ids:
        key = ChatRateLimit.key_for(uuid.UUID(conversation_id), prefix=EVAL_MESSAGES_KEY_PREFIX)
        await redis.delete(key)
    await e.http.aclose()


@pytest.fixture
async def evaluator(
    db_sessions: Sessions, db_engine: AsyncEngine, redis: Redis, live_settings: Settings
) -> AsyncIterator[Evaluator]:
    e = Evaluator(db_sessions, db_engine, redis, live_settings)
    yield e
    await _close(e, redis)


@pytest.fixture
async def concurrent_evaluator(
    db_engine: AsyncEngine, redis: Redis, live_settings: Settings
) -> AsyncIterator[Evaluator]:
    """Real connections and committed rows: db_sessions shares one connection, which two
    requests at once cannot use. Everything it stored is deleted afterwards."""
    e = Evaluator(
        async_sessionmaker(db_engine, expire_on_commit=False), db_engine, redis, live_settings
    )
    try:
        yield e
    finally:
        await _close(e, redis)
        cases = select(NdrCase.id).where(NdrCase.eval_tenant_id.is_not(None))
        conversations = select(Conversation.id).where(Conversation.case_id.in_(cases))
        async with e.sessions.begin() as session:
            await session.execute(delete(TmsAction).where(TmsAction.case_id.in_(cases)))
            await session.execute(delete(Message).where(Message.conversation_id.in_(conversations)))
            await session.execute(delete(Conversation).where(Conversation.case_id.in_(cases)))
            await session.execute(delete(CaseEvent).where(CaseEvent.case_id.in_(cases)))
            await session.execute(delete(NdrCase).where(NdrCase.eval_tenant_id.is_not(None)))
            await session.execute(delete(EvalTenant))


def error_code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


def posts(tms: FakeTms) -> list[str]:
    return [call for call in tms.calls() if call.startswith("POST")]


# ---------- the exact contract ----------


async def test_a_conversation_starts_with_its_id_and_the_opener(evaluator: Evaluator) -> None:
    key, tms = evaluator.tenant()

    response = await evaluator.start(key)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"conversation_id", "messages"}
    uuid.UUID(body["conversation_id"])  # an opaque id we made, never the AWB
    assert [set(m) for m in body["messages"]] == [{"text"}]
    assert body["messages"][0]["text"].startswith("Hi ")
    # The NDR was read from the evaluator's own tenant, with their key.
    [lookup] = tms.requests
    assert (lookup.method, lookup.url.path, dict(lookup.url.params)) == (
        "GET",
        "/v1/ndr",
        {"awb": AWB},
    )
    assert lookup.headers["Authorization"] == f"Bearer {key.get_secret_value()}"
    assert evaluator.feed_tms.requests == []


async def test_a_reply_returns_only_the_agents_answer(evaluator: Evaluator) -> None:
    key, _ = evaluator.tenant()
    conversation_id = await evaluator.started(key)

    response = await evaluator.say(conversation_id, "Please deliver tomorrow morning")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"messages"}
    [answer] = body["messages"]
    assert set(answer) == {"text"}
    assert "Thursday 24 December" in answer["text"]  # the read-back, nothing older
    assert "Hi " not in answer["text"]


async def test_a_reschedule_is_written_before_the_confirmation_is_returned(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    await evaluator.replies(conversation_id, "Please deliver tomorrow morning")
    tms.script.extend([ok(fake.shipment()), ok(fake.scheduled("2026-12-24", "morning"))])

    [confirmation] = await evaluator.replies(conversation_id, "yes")

    # By the time the confirmation came back, the TMS had the booking: no later step.
    assert tms.calls()[-2:] == [f"GET {SHIPMENT}", f"POST {SHIPMENT}/reattempt"]
    assert tms.requests[-1].headers["Authorization"] == f"Bearer {key.get_secret_value()}"
    assert "24 December" in confirmation
    [action] = await evaluator.actions_of(conversation_id)
    assert (action.action_type, action.status) == (
        TmsActionType.REATTEMPT,
        TmsActionStatus.SUCCEEDED,
    )
    assert evaluator.feed_tms.requests == []


async def test_the_routes_take_no_token_of_their_own(evaluator: Evaluator) -> None:
    # Anyone holding a sandbox key may start; the key itself is the credential.
    key, _ = evaluator.tenant()

    response = await evaluator.http.post(
        START,
        json={"awb": AWB, "tms_api_key": key.get_secret_value()},
        headers={"Authorization": "Bearer something-else"},
    )

    assert response.status_code == 200


async def test_extra_fields_in_a_request_are_ignored(evaluator: Evaluator) -> None:
    key, _ = evaluator.tenant()
    response = await evaluator.http.post(
        START, json={"awb": AWB, "tms_api_key": key.get_secret_value(), "ndr": {"x": 1}}
    )
    conversation_id = response.json()["conversation_id"]
    evaluator.conversation_ids.append(conversation_id)

    reply = await evaluator.http.post(
        f"{START}/{conversation_id}/messages", json={"text": "STOP", "sender": "customer"}
    )

    assert (response.status_code, reply.status_code) == (200, 200)


# ---------- tenants ----------


async def test_two_evaluators_at_once_each_use_only_their_own_tenant(
    concurrent_evaluator: Evaluator,
) -> None:
    evaluator = concurrent_evaluator
    # The same AWB in two tenants: each sandbox has its own shipment behind it.
    first_key, first_tms = evaluator.tenant()
    second_key, second_tms = evaluator.tenant()
    for tms in (first_tms, second_tms):
        tms.script.extend([ok(fake.shipment()), ok(fake.scheduled("2026-12-24", "morning"))])
    results: dict[str, list[str]] = {}

    async def run(name: str, key: SecretStr) -> None:
        conversation_id = await evaluator.started(key)
        await evaluator.replies(conversation_id, "Please deliver tomorrow morning")
        results[name] = await evaluator.replies(conversation_id, "yes")
        results[f"{name}-id"] = [conversation_id]

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(run, "first", first_key)
        tasks.start_soon(run, "second", second_key)

    assert results["first-id"] != results["second-id"]
    assert all("24 December" in results[name][0] for name in ("first", "second"))
    for key, tms in ((first_key, first_tms), (second_key, second_tms)):
        assert {r.headers["Authorization"] for r in tms.requests} == {
            f"Bearer {key.get_secret_value()}"
        }
        assert posts(tms) == [f"POST {SHIPMENT}/reattempt"]
    assert evaluator.feed_tms.requests == []


async def test_one_evaluators_stop_does_not_silence_the_same_customer_for_another(
    evaluator: Evaluator,
) -> None:
    # Every tenant gets a copy of the same seed customers (same phones).
    first_key, first_tms = evaluator.tenant()
    first = await evaluator.started(first_key)
    first_tms.script.append(ok(fake.shipment_state(opted_out=True)))
    await evaluator.replies(first, "STOP")

    second_key, _ = evaluator.tenant()
    response = await evaluator.start(second_key)

    assert response.status_code == 200
    assert len(response.json()["messages"]) == 1  # contacted


async def test_a_conversation_is_reached_by_its_id_only(evaluator: Evaluator) -> None:
    # A feed customer's conversation, a made-up id and a malformed one look the same.
    ingestion = NdrIngestionService(
        evaluator.sessions, pii_hash_key=evaluator.settings.pii_hash_key
    )
    await ingestion.ingest(
        [TmsNdr.model_validate(fake.ndr(awb="TSTFEED00001", ndr_id="TSNFEED0001"))]
    )
    await OutreachService(evaluator.sessions).open_conversations()
    async with evaluator.sessions() as session:
        feed_conversation = (
            await session.scalars(
                select(Conversation.id)
                .join(NdrCase, NdrCase.id == Conversation.case_id)
                .where(NdrCase.awb == "TSTFEED00001")
            )
        ).one()

    for conversation_id in (str(feed_conversation), str(uuid.uuid4()), "not-a-uuid", AWB):
        response = await evaluator.say(conversation_id, "yes")
        assert (response.status_code, error_code(response)) == (404, "conversation_not_found")
    assert evaluator.feed_tms.requests == []


# ---------- lost answers and retries ----------


async def test_a_write_whose_answer_was_lost_is_retried_with_the_same_key(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    await evaluator.replies(conversation_id, "Please deliver tomorrow morning")
    # The booking lands, but its answer is lost (500); the retry replays it.
    tms.script.extend([ok(fake.shipment()), err(500), ok(fake.scheduled("2026-12-24", "morning"))])

    [confirmation] = await evaluator.replies(conversation_id, "yes")

    assert "24 December" in confirmation
    sent = [r for r in tms.requests if r.method == "POST"]
    assert len(sent) == 2
    assert len({r.headers["Idempotency-Key"] for r in sent}) == 1  # one booking, replayed


async def test_a_write_left_pending_is_finished_once_never_booked_twice(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    await evaluator.replies(conversation_id, "Please deliver tomorrow morning")
    # Every answer lost: the write stays pending, and no success is claimed.
    tms.script.extend([ok(fake.shipment()), err(500), err(500), err(500)])
    answer = await evaluator.replies(conversation_id, "yes")
    assert not any("booked" in text_.lower() for text_ in answer)
    [pending] = await evaluator.actions_of(conversation_id)
    assert pending.status is TmsActionStatus.PENDING

    # The worker's recovery finds our booking landed; the same key replays it.
    tms.script.extend(
        [
            ok(
                fake.shipment(
                    status="REATTEMPT_SCHEDULED",
                    next_attempt={"date": "2026-12-24", "slot": "morning"},
                )
            ),
            ok(fake.scheduled("2026-12-24", "morning")),
        ]
    )
    await evaluator.conversations.recover()
    # The evaluator says "yes" again: nothing is waiting for a yes, so nothing is written.
    await evaluator.replies(conversation_id, "yes")

    sent = [r for r in tms.requests if r.method == "POST"]
    assert len({r.headers["Idempotency-Key"] for r in sent}) == 1
    [done] = await evaluator.actions_of(conversation_id)
    assert done.status is TmsActionStatus.SUCCEEDED


async def test_a_retried_start_returns_the_same_conversation(evaluator: Evaluator) -> None:
    key, tms = evaluator.tenant()
    first = (await evaluator.start(key)).json()
    tms.script.append(ok(fake.ndr_page([fake.ndr()])))

    again = (await evaluator.start(key)).json()

    assert again == first  # same id, same opener
    assert len(await evaluator.bot_messages(first["conversation_id"])) == 1


async def test_a_shipment_whose_conversation_ended_can_be_started_again(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    first = await evaluator.started(key)
    await evaluator.replies(first, "Please deliver tomorrow morning")
    tms.script.extend([ok(fake.shipment()), ok(fake.scheduled("2026-12-24", "morning"))])
    await evaluator.replies(first, "yes")
    assert (await evaluator.case_of(first)).status is CaseStatus.CLOSED
    tms.script.append(ok(fake.ndr_page([fake.ndr()])))

    second = await evaluator.started(key)

    assert second != first


# ---------- languages ----------


@pytest.mark.parametrize(
    ("preferred", "request_text", "yes", "script"),
    [
        ("en", "Please deliver tomorrow morning", "yes", "latin"),
        ("hi", "कल शाम को भेज दीजिए।", "हाँ, सही है", "devanagari"),
        ("hi", "kal subah bhej dena", "haan sahi hai", "latin"),  # Hinglish
        ("ta", "நாளை காலை வாருங்கள்.", "ஆம், சரி", "tamil"),
    ],
    ids=["english", "hindi", "hinglish", "tamil"],
)
async def test_every_language_reschedules_end_to_end(
    evaluator: Evaluator, preferred: str, request_text: str, yes: str, script: str
) -> None:
    key, tms = evaluator.tenant(
        customer={
            "name": "Test Name",
            "phone": fake.SYNTHETIC_PHONE,
            "preferred_language": preferred,
        }
    )
    conversation_id = await evaluator.started(key)

    [read_back] = await evaluator.replies(conversation_id, request_text)
    tms.script.extend([ok(fake.shipment()), ok(fake.scheduled("2026-12-24", "morning"))])
    [confirmation] = await evaluator.replies(conversation_id, yes)

    for answer in (read_back, confirmation):
        if script == "devanagari":
            assert DEVANAGARI.search(answer)
        elif script == "tamil":
            assert TAMIL.search(answer)
        else:
            assert not DEVANAGARI.search(answer) and not TAMIL.search(answer)
    assert posts(tms) == [f"POST {SHIPMENT}/reattempt"]


# ---------- STOP, opt-out, the desk ----------


async def test_stop_opts_out_in_the_tenant_and_ends_the_conversation(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    tms.script.append(ok(fake.shipment_state(opted_out=True)))

    stop_answer = await evaluator.replies(conversation_id, "STOP")
    after = await evaluator.replies(conversation_id, "hello?")

    assert len(stop_answer) == 1  # confirmed once
    assert after == []  # never messaged again
    assert posts(tms) == [f"POST {SHIPMENT}/opt-out"]
    assert tms.requests[-1].headers["Authorization"] == f"Bearer {key.get_secret_value()}"


async def test_a_customer_on_the_tenants_opt_out_list_is_not_contacted(
    evaluator: Evaluator,
) -> None:
    key, _ = evaluator.tenant()
    tenant_id = await evaluator.tenants.register(key)
    phone_hash = hash_phone(
        fake.SYNTHETIC_PHONE,
        evaluator.settings.pii_hash_key,
        domain=evaluation_phone_domain(tenant_id),
    )
    async with evaluator.sessions.begin() as session:
        await SuppressionRepository(session).add(phone_hash)

    response = await evaluator.start(key)

    assert (response.status_code, error_code(response)) == (409, "customer_opted_out")


async def test_a_real_customers_opt_out_is_neither_shown_nor_used(evaluator: Evaluator) -> None:
    async with evaluator.sessions.begin() as session:
        await SuppressionRepository(session).add(
            hash_phone(fake.SYNTHETIC_PHONE, evaluator.settings.pii_hash_key)
        )
    key, _ = evaluator.tenant()

    response = await evaluator.start(key)

    assert response.status_code == 200


async def test_once_the_desk_holds_the_conversation_the_agent_returns_nothing(
    evaluator: Evaluator,
) -> None:
    key, tms = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    async with evaluator.sessions.begin() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == uuid.UUID(conversation_id))
            .values(handler=ConversationHandler.DESK)
        )

    answer = await evaluator.replies(conversation_id, "Please deliver tomorrow morning")

    assert answer == []  # the person answers; nothing is written
    assert posts(tms) == []


# ---------- concurrency ----------


async def test_two_messages_at_once_each_get_their_own_answer(
    concurrent_evaluator: Evaluator,
) -> None:
    evaluator = concurrent_evaluator
    key, _ = evaluator.tenant()
    conversation_id = await evaluator.started(key)
    answers: dict[str, list[str]] = {}

    async def say(name: str, text_: str) -> None:
        answers[name] = await evaluator.replies(conversation_id, text_)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(say, "reschedule", "Please deliver tomorrow morning")
        tasks.start_soon(say, "question", "who is this?")

    # Turns are taken one at a time: no answer is returned twice, none is lost.
    returned = answers["reschedule"] + answers["question"]
    stored = (await evaluator.bot_messages(conversation_id))[1:]
    assert sorted(returned) == sorted(stored)


# ---------- refusals ----------


async def test_a_key_the_tms_refuses_is_401_and_nothing_is_stored(evaluator: Evaluator) -> None:
    response = await evaluator.start(SecretStr("not-a-sandbox-key-0000000000"))

    assert (response.status_code, error_code(response)) == (401, "tms_key_rejected")
    assert (await evaluator.count(EvalTenant), await evaluator.count(NdrCase)) == (0, 0)


async def test_a_shipment_the_tenant_does_not_have_is_404(evaluator: Evaluator) -> None:
    key, tms = evaluator.sandbox.tenant()
    tms.script.append(ok(fake.ndr_page([])))

    response = await evaluator.start(key)

    assert (response.status_code, error_code(response)) == (404, "shipment_not_found")
    assert await evaluator.count(NdrCase) == 0


async def test_an_ndr_that_cannot_become_a_case_is_422(evaluator: Evaluator) -> None:
    key, _ = evaluator.tenant(
        customer={"name": "Test Name", "phone": "12345", "preferred_language": None}
    )

    response = await evaluator.start(key)

    assert (response.status_code, error_code(response)) == (422, "ndr_not_accepted")
    assert "12345" not in response.text


@pytest.mark.parametrize("awb", ["", "TST/../v1", "TST 1", "x" * 65])
async def test_a_malformed_awb_never_reaches_the_tms(evaluator: Evaluator, awb: str) -> None:
    key, tms = evaluator.sandbox.tenant()

    response = await evaluator.start(key, awb)

    assert response.status_code == 422
    assert tms.requests == []


async def test_a_tms_that_stays_down_is_503(evaluator: Evaluator) -> None:
    key, tms = evaluator.sandbox.tenant()
    tms.script.extend([err(500), err(500), err(500)])

    response = await evaluator.start(key)

    assert (response.status_code, error_code(response)) == (503, "tms_unavailable")


async def test_messages_are_rate_limited_per_conversation(evaluator: Evaluator) -> None:
    evaluator.app.state.settings = evaluator.settings.model_copy(
        update={"eval_max_messages_per_minute": 2}
    )
    key, _ = evaluator.tenant()
    conversation_id = await evaluator.started(key)

    statuses = [(await evaluator.say(conversation_id, "hmm")).status_code for _ in range(2)]
    third = await evaluator.say(conversation_id, "hmm")

    assert statuses == [200, 200]
    assert third.status_code == 429
    assert int(third.headers["Retry-After"]) >= 1


async def _forget_unverified_starts(e: Evaluator) -> None:
    await e.redis.delete(
        ChatRateLimit.key_for(UNVERIFIED_STARTS_SUBJECT, prefix=EVAL_STARTS_KEY_PREFIX)
    )


@pytest.fixture
async def few_starts(evaluator: Evaluator) -> AsyncIterator[Evaluator]:
    """Two starts a minute, from a clean count for keys the TMS has not accepted yet."""
    await _forget_unverified_starts(evaluator)
    evaluator.app.state.settings = evaluator.settings.model_copy(
        update={"eval_max_starts_per_minute": 2}
    )
    yield evaluator
    await _forget_unverified_starts(evaluator)


async def test_new_keys_share_one_start_budget(few_starts: Evaluator) -> None:
    first, _ = few_starts.tenant()
    second, _ = few_starts.tenant()
    third, third_tms = few_starts.tenant()

    statuses = [(await few_starts.start(key)).status_code for key in (first, second, third)]

    assert statuses == [200, 200, 429]
    assert third_tms.requests == []  # refused before the TMS is asked


async def test_a_known_evaluator_has_a_start_budget_of_their_own(few_starts: Evaluator) -> None:
    key, tms = few_starts.tenant()
    assert (await few_starts.start(key)).status_code == 200  # a new key: the shared count
    tms.script.extend([ok(fake.ndr_page([fake.ndr()])), ok(fake.ndr_page([fake.ndr()]))])

    statuses = [(await few_starts.start(key)).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]


async def test_refused_keys_cannot_use_up_a_known_evaluators_starts(few_starts: Evaluator) -> None:
    key, tms = few_starts.tenant()
    assert (await few_starts.start(key)).status_code == 200
    refused = [
        (await few_starts.start(SecretStr(f"not-a-sandbox-key-{n:010d}"))).status_code
        for n in range(3)
    ]
    tms.script.append(ok(fake.ndr_page([fake.ndr()])))

    response = await few_starts.start(key)

    assert refused == [401, 429, 429]
    assert response.status_code == 200


# ---------- secrets ----------


async def test_the_key_never_appears_in_logs_responses_or_stored_rows(
    evaluator: Evaluator, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    key, tms = evaluator.tenant()
    secret = key.get_secret_value()
    bodies = []

    started = await evaluator.start(key)
    bodies.append(started.text)
    conversation_id = started.json()["conversation_id"]
    tms.script.extend([err(500), err(500), err(500)])  # a failure path logs too
    bodies.append(
        (await evaluator.say(conversation_id, "Flat 9, Rose Villa, near City Mall, 799034")).text
    )
    # A malformed request echoes nothing back either.
    bodies.append(
        (await evaluator.http.post(START, json={"awb": "bad awb!", "tms_api_key": secret})).text
    )
    bodies.append(
        (await evaluator.http.post(START, json={"awb": AWB, "tms_api_key": [secret]})).text
    )

    assert all(secret not in body for body in bodies)
    assert secret not in caplog.text
    async with evaluator.sessions() as session:
        dump = (await session.execute(text("SELECT * FROM eval_tenants"))).all()
    assert secret not in repr(dump)
    assert secret.encode() not in b"".join(bytes(row.key_ciphertext) for row in dump)


# ---------- the switch ----------


async def test_the_routes_do_not_exist_when_the_switch_is_off(
    db_sessions: Sessions, live_settings: Settings
) -> None:
    app = create_app(live_settings.model_copy(update={"enable_eval_endpoints": False}))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        start = await http.post(START, json={"awb": AWB, "tms_api_key": "x"})
        reply = await http.post(f"{START}/{uuid.uuid4()}/messages", json={"text": "yes"})

    assert (start.status_code, reply.status_code) == (404, 404)
