"""The evaluator endpoints (Phase 10, docs/13-evaluator-api.md): a test NDR goes through
the real ingestion, outreach, chat storage and ConversationService, and comes back as
what a customer and the ops head would see.

End to end over HTTP against the real database and Redis, with the scripted fake TMS
and fake LLM behind the real ConversationService. The app's own dependencies build the
services from app.state, set here as the lifespan would.
"""

import logging
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.api.deps import get_conversation_service
from app.core.config import Settings
from app.integrations.tms.schemas import TmsNdr
from app.main import create_app
from app.models import Conversation, Message, NdrCase
from app.models.enums import MessageSender
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.chat import MAX_CHAT_MESSAGE_CHARS
from app.schemas.ops import OpsMetrics
from app.security.pii import EVALUATION_PHONE_DOMAIN, hash_phone
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.ndr_ingestion import NdrIngestionService
from app.services.ops_metrics import LlmPrices, OpsMetricsService
from app.services.outreach import OutreachService
from app.services.tms_writes import TmsWriteService
from tests import tms_payloads as fake
from tests.llm_fakes import FakeLlm
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

# Wednesday 23 December 2026, 10:00 IST: what the bot thinks "now" is.
NOW = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
EVAL_KEY = "synthetic-eval-key-for-tests-0123456789"  # made up
OPS_CONTACT = "the Test ops desk"
SHIPMENT = f"/v1/shipments/{fake.SYNTHETIC_AWB}"
OPENER_START = "Hi "
CASE_FIELDS = {
    "case_id",
    "ndr_id",
    "awb",
    "case_status",
    "outcome",
    "customer_opted_out",
    "conversation_id",
    "language",
    "handler",
    "stage",
    "pending_customer_messages",
    "llm_calls",
    "messages",
    "tms_writes",
}


class BrokenAnswers(ConversationService):
    """Answers nothing: the stored message waits for recover()."""

    async def drain(self, conversation_id: uuid.UUID) -> bool:
        raise RuntimeError("database went away")


class Evaluator:
    def __init__(
        self, sessions: Sessions, engine: AsyncEngine, redis: Redis, settings: Settings
    ) -> None:
        self.sessions = sessions
        self.redis = redis
        self.settings = settings.model_copy(
            update={
                "enable_eval_endpoints": True,
                "eval_api_key": SecretStr(EVAL_KEY),
                "tms_api_key": SecretStr("synthetic-tms-key"),
            }
        )
        self.engine = engine
        self.tms = FakeTms()
        self.llm = FakeLlm()  # no answers: every message here is settled by the rules
        self.app = create_app(self.settings)
        # What the lifespan sets (httpx's ASGI transport does not run it).
        self.app.state.db_sessions = sessions
        self.app.state.db_lock_engine = engine
        self.app.state.redis = redis
        self.app.state.conversations = self.conversation_service()
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {EVAL_KEY}"},
        )
        self.conversation_ids: list[uuid.UUID] = []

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

    async def submit(self, **ndr: Any) -> httpx.Response:
        response = await self.http.post("/api/v1/eval/ndr-events", json=fake.ndr(**ndr))
        if response.status_code in (200, 201) and response.json()["conversation_id"]:
            self.conversation_ids.append(uuid.UUID(response.json()["conversation_id"]))
        return response

    async def started(self, **ndr: Any) -> str:
        response = await self.submit(**ndr)
        assert response.status_code == 201
        return str(response.json()["case_id"])

    async def say(self, case_id: str, text: str) -> httpx.Response:
        return await self.http.post(f"/api/v1/eval/cases/{case_id}/messages", json={"text": text})

    async def read(self, case_id: str) -> httpx.Response:
        return await self.http.get(f"/api/v1/eval/cases/{case_id}")

    async def suppress(self, phone: str, *, domain: bytes = EVALUATION_PHONE_DOMAIN) -> None:
        """An opt-out entry: by default an evaluation customer's, else a real customer's."""
        key = self.settings.pii_hash_key
        async with self.sessions.begin() as session:
            await SuppressionRepository(session).add(hash_phone(phone, key, domain=domain))

    async def from_the_feed(self, **ndr: Any) -> uuid.UUID:
        """A case the TMS feed brought in, contacted by outreach: not the evaluator's."""
        values = fake.ndr(**ndr)
        ingestion = NdrIngestionService(self.sessions, pii_hash_key=self.settings.pii_hash_key)
        await ingestion.ingest([TmsNdr.model_validate(values)])
        async with self.sessions() as session:
            query = select(NdrCase.id).where(NdrCase.tms_ndr_id == values["ndr_id"])
            case_id = (await session.scalars(query)).one()
        await OutreachService(self.sessions).open_for([case_id])
        return case_id

    async def case_row(self, case_id: uuid.UUID | str) -> NdrCase:
        async with self.sessions() as session:
            found = await session.get(NdrCase, uuid.UUID(str(case_id)), populate_existing=True)
            assert found is not None
            return found

    async def message_count(self, case_id: uuid.UUID) -> int:
        async with self.sessions() as session:
            query = (
                select(Message.id)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(Conversation.case_id == case_id)
            )
            return len((await session.scalars(query)).all())

    async def conversation_of(self, case_id: str) -> uuid.UUID:
        async with self.sessions() as session:
            query = select(Conversation.id).where(Conversation.case_id == uuid.UUID(case_id))
            return (await session.scalars(query)).one()


@pytest.fixture
async def evaluator(
    db_sessions: Sessions, db_engine: AsyncEngine, redis: Redis, live_settings: Settings
) -> AsyncIterator[Evaluator]:
    e = Evaluator(db_sessions, db_engine, redis, live_settings)
    yield e
    for conversation_id in e.conversation_ids:
        await redis.delete(ChatRateLimit.key_for(conversation_id))
    await e.http.aclose()


def error_code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


def thread(body: dict[str, Any]) -> list[tuple[str, str]]:
    return [(m["sender"], m["body"]) for m in body["messages"]]


# ---------- submitting an NDR ----------


async def test_a_new_ndr_becomes_a_case_with_the_opener(evaluator: Evaluator) -> None:
    response = await evaluator.submit()

    assert response.status_code == 201
    body = response.json()
    assert set(body) == CASE_FIELDS
    assert (body["ndr_id"], body["awb"]) == (fake.SYNTHETIC_NDR_ID, fake.SYNTHETIC_AWB)
    assert (body["case_status"], body["outcome"]) == ("in_progress", None)
    assert (body["handler"], body["stage"], body["language"]) == ("bot", "open", "en")
    assert body["pending_customer_messages"] == 0
    ((sender, opener),) = thread(body)
    assert sender == "bot" and opener.startswith(OPENER_START)
    assert set(body["messages"][0]) == {"id", "sender", "body", "sent_at"}
    assert body["tms_writes"] == []
    assert evaluator.tms.calls() == []  # opening a conversation needs no TMS call


async def test_the_same_ndr_again_returns_the_same_case_without_a_second_opener(
    evaluator: Evaluator,
) -> None:
    first = (await evaluator.submit()).json()

    again = await evaluator.submit()

    assert again.status_code == 200
    assert again.json()["case_id"] == first["case_id"]
    assert len(again.json()["messages"]) == 1


async def test_a_customer_on_the_opt_out_list_is_never_contacted(evaluator: Evaluator) -> None:
    await evaluator.suppress(fake.SYNTHETIC_PHONE)

    response = await evaluator.submit()

    assert response.status_code == 201
    body = response.json()
    assert (body["case_status"], body["outcome"]) == ("closed", "suppressed")
    assert body["customer_opted_out"] is True
    assert (body["conversation_id"], body["messages"]) == (None, [])


async def test_a_real_customers_opt_out_is_neither_shown_nor_used(evaluator: Evaluator) -> None:
    # Otherwise the key would tell whether a phone number belongs to an opted-out customer.
    await evaluator.suppress(fake.SYNTHETIC_PHONE, domain=b"")

    response = await evaluator.submit()

    body = response.json()
    assert (response.status_code, body["case_status"]) == (201, "in_progress")
    assert body["customer_opted_out"] is False
    assert len(body["messages"]) == 1  # contacted


async def test_an_evaluator_stop_never_opts_out_a_real_customer(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()
    evaluator.tms.script.append(ok(fake.shipment_state(opted_out=True)))
    assert (await evaluator.say(case_id, "STOP")).json()["outcome"] == "opted_out"

    feed = await evaluator.from_the_feed(ndr_id="TSN0A0000002", awb=fake.OTHER_AWB)  # same phone

    assert (await evaluator.case_row(feed)).status.value == "in_progress"  # still contacted


async def test_an_ndr_that_cannot_become_a_case_is_refused(evaluator: Evaluator) -> None:
    phone = "12345"  # not a 10-digit Indian number

    response = await evaluator.submit(
        customer={"name": fake.SYNTHETIC_NAME, "phone": phone, "preferred_language": None}
    )

    assert response.status_code == 422
    assert error_code(response) == "ndr_not_accepted"
    assert phone not in response.text


async def test_a_malformed_ndr_is_refused_without_quoting_it(evaluator: Evaluator) -> None:
    response = await evaluator.http.post(
        "/api/v1/eval/ndr-events",
        json=fake.ndr(attempted_at="not a time"),
    )

    assert response.status_code == 422
    assert error_code(response) == "validation_error"
    assert fake.SYNTHETIC_PHONE not in response.text
    assert fake.SYNTHETIC_LINE1 not in response.text


# ---------- only the evaluator's own cases ----------


async def test_the_evaluators_cases_are_marked_and_the_feeds_are_not(
    evaluator: Evaluator,
) -> None:
    own = await evaluator.started()
    feed = await evaluator.from_the_feed(ndr_id="TSN0A0000002", awb=fake.OTHER_AWB)

    assert (await evaluator.case_row(own)).is_evaluation is True
    assert (await evaluator.case_row(feed)).is_evaluation is False


async def test_an_ndr_id_the_feed_brought_in_stays_the_feeds(evaluator: Evaluator) -> None:
    feed = await evaluator.from_the_feed()

    response = await evaluator.submit(awb=fake.OTHER_AWB)  # same NDR id, another AWB

    assert response.status_code == 201  # a case of the evaluator's own
    body = response.json()
    assert body["case_id"] != str(feed)
    assert body["ndr_id"] == fake.SYNTHETIC_NDR_ID  # shown as sent
    assert await evaluator.message_count(feed) == 1  # the feed's opener only


async def test_an_evaluator_ndr_id_never_blocks_the_feed(evaluator: Evaluator) -> None:
    # Claiming an NDR id before the feed delivers it must not make the real one "known".
    await evaluator.started(awb=fake.OTHER_AWB)

    feed = await evaluator.from_the_feed()  # the same NDR id, from the TMS

    case = await evaluator.case_row(feed)
    assert (case.is_evaluation, case.status.value) == (False, "in_progress")  # contacted


async def test_a_feed_ndr_id_that_looks_like_an_evaluators_is_refused(
    evaluator: Evaluator,
) -> None:
    # The namespace prefix is ours, but the feed could in theory send such an id.
    await evaluator.from_the_feed(ndr_id="eval:TSN0A0000009", awb=fake.OTHER_AWB)

    response = await evaluator.submit(ndr_id="TSN0A0000009")

    assert response.status_code == 409
    assert error_code(response) == "ndr_not_available"


async def test_a_shipment_with_a_case_from_the_feed_is_refused(evaluator: Evaluator) -> None:
    await evaluator.from_the_feed()

    response = await evaluator.submit(ndr_id="TSN0A0000002")  # new NDR id, same AWB

    assert response.status_code == 409
    assert error_code(response) == "ndr_not_available"
    async with evaluator.sessions() as session:
        stored = await session.scalar(
            select(NdrCase.id).where(
                NdrCase.awb == fake.SYNTHETIC_AWB, NdrCase.is_evaluation.is_(True)
            )
        )
    assert stored is None  # refused before anything is stored


async def test_a_shipment_the_feed_brings_in_later_is_no_longer_the_evaluators(
    evaluator: Evaluator,
) -> None:
    # The feed may bring a case for the same AWB after the submit (or while it runs).
    case_id = await evaluator.started()
    await evaluator.from_the_feed(ndr_id="TSN0A0000002")  # same AWB

    response = await evaluator.say(case_id, "Please come on Monday evening")

    assert response.status_code == 409
    assert error_code(response) == "ndr_not_available"
    assert await evaluator.message_count(uuid.UUID(case_id)) == 1  # nothing stored
    assert evaluator.tms.calls() == []


async def test_a_yes_answered_after_the_feed_brings_the_shipment_in_writes_nothing(
    evaluator: Evaluator,
) -> None:
    # The "yes" passed the AWB check, but its answer came later (here: recover() after a
    # failed answer), when the feed had a case for the shipment. The write checks again.
    case_id = await evaluator.started()
    await evaluator.say(case_id, "Please come tomorrow evening")
    working = evaluator.app.state.conversations
    evaluator.app.state.conversations = evaluator.conversation_service(BrokenAnswers)
    waiting = (await evaluator.say(case_id, "Yes, correct")).json()
    assert waiting["pending_customer_messages"] == 1
    await evaluator.from_the_feed(ndr_id="TSN0A0000002")  # same AWB
    evaluator.tms.script.append(ok(fake.shipment()))

    await working.drain(await evaluator.conversation_of(case_id))

    body = (await evaluator.read(case_id)).json()
    assert [call for call in evaluator.tms.calls() if call.startswith("POST")] == []
    ((write),) = body["tms_writes"]
    assert (write["status"], write["last_error_code"]) == ("failed", "GUARD_FEED_SHIPMENT")
    assert body["outcome"] != "reattempt_booked"


async def test_a_case_from_the_feed_cannot_be_read(evaluator: Evaluator) -> None:
    feed = await evaluator.from_the_feed()

    response = await evaluator.read(str(feed))

    assert response.status_code == 404
    assert error_code(response) == "case_not_found"


async def test_a_case_from_the_feed_cannot_be_written_to(evaluator: Evaluator) -> None:
    feed = await evaluator.from_the_feed()

    response = await evaluator.say(str(feed), "STOP")

    assert response.status_code == 404
    assert error_code(response) == "case_not_found"
    assert await evaluator.message_count(feed) == 1  # nothing stored
    assert evaluator.tms.calls() == []


# ---------- talking as the customer ----------


async def test_a_message_is_answered_before_the_response(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()

    response = await evaluator.say(case_id, "Please come tomorrow evening")

    assert response.status_code == 200
    body = response.json()
    assert thread(body)[1] == ("customer", "Please come tomorrow evening")
    sender, read_back = thread(body)[2]
    assert sender == "bot" and "Thursday 24 December" in read_back
    assert body["pending_customer_messages"] == 0
    assert body["tms_writes"] == []  # read back first, nothing written yet


async def test_a_confirmed_reattempt_shows_the_write_and_the_outcome(
    evaluator: Evaluator,
) -> None:
    case_id = await evaluator.started()
    await evaluator.say(case_id, "Please come tomorrow evening")
    evaluator.tms.script += [ok(fake.shipment()), ok(fake.scheduled("2026-12-24", "evening"))]

    body = (await evaluator.say(case_id, "Yes, correct")).json()

    assert evaluator.tms.calls() == [f"GET {SHIPMENT}", f"POST {SHIPMENT}/reattempt"]
    assert (body["case_status"], body["outcome"]) == ("closed", "reattempt_booked")
    ((write),) = body["tms_writes"]
    assert set(write) == {
        "action_type",
        "status",
        "attempts",
        "last_error_code",
        "created_at",
        "completed_at",
    }
    assert (write["action_type"], write["status"], write["attempts"]) == (
        "reattempt",
        "succeeded",
        1,
    )
    assert thread(body)[-1][0] == "bot" and thread(body)[-1][1].startswith("Done.")


async def test_stop_opts_the_customer_out(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()
    evaluator.tms.script.append(ok(fake.shipment_state(opted_out=True)))

    body = (await evaluator.say(case_id, "STOP")).json()

    assert evaluator.tms.calls() == [f"POST {SHIPMENT}/opt-out"]
    assert (body["case_status"], body["outcome"]) == ("closed", "opted_out")
    assert body["customer_opted_out"] is True


async def test_a_message_to_a_case_never_contacted_is_a_conflict(evaluator: Evaluator) -> None:
    await evaluator.suppress(fake.SYNTHETIC_PHONE)
    case_id = (await evaluator.submit()).json()["case_id"]

    response = await evaluator.say(case_id, "hello")

    assert response.status_code == 409
    assert error_code(response) == "no_conversation"


async def test_a_message_to_an_unknown_case_is_a_404(evaluator: Evaluator) -> None:
    response = await evaluator.say(str(uuid.uuid4()), "hello")

    assert response.status_code == 404
    assert error_code(response) == "case_not_found"


async def test_messages_follow_the_customer_chat_rules(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()

    blank = await evaluator.say(case_id, "   ")
    too_long = await evaluator.say(case_id, "a" * (MAX_CHAT_MESSAGE_CHARS + 1))

    assert (blank.status_code, too_long.status_code) == (422, 422)
    assert len((await evaluator.read(case_id)).json()["messages"]) == 1  # the opener only


async def test_messages_share_the_customer_chat_rate_limit(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()
    allowed = evaluator.settings.chat_max_messages_per_minute
    # The rules settle it without the TMS: each one is read back again.
    for _ in range(allowed):
        assert (await evaluator.say(case_id, "Please come tomorrow evening")).status_code == 200

    limited = await evaluator.say(case_id, "one more")

    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0


async def test_an_answer_that_fails_leaves_the_message_waiting(
    evaluator: Evaluator, caplog: pytest.LogCaptureFixture
) -> None:
    case_id = await evaluator.started()
    evaluator.app.state.conversations = evaluator.conversation_service(BrokenAnswers)
    caplog.set_level(logging.ERROR)

    response = await evaluator.say(case_id, "Please come tomorrow evening")

    assert response.status_code == 200
    assert response.json()["pending_customer_messages"] == 1  # recover() answers it later
    assert "answering a chat message failed" in caplog.text
    assert "tomorrow evening" not in caplog.text


# ---------- reading ----------


async def test_a_case_reads_back_as_it_stands(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()
    await evaluator.say(case_id, "Please come tomorrow evening")

    response = await evaluator.read(case_id)

    assert response.status_code == 200
    assert response.json()["case_id"] == case_id
    assert [sender for sender, _ in thread(response.json())] == ["bot", "customer", "bot"]


async def test_desk_notes_are_not_shown(evaluator: Evaluator) -> None:
    case_id = await evaluator.started()
    note = f"internal note {secrets.token_hex(4)}"
    async with evaluator.sessions.begin() as session:
        await ConversationRepository(session).add_message(
            await evaluator.conversation_of(case_id), sender=MessageSender.SYSTEM, body=note
        )

    assert note not in (await evaluator.read(case_id)).text


async def test_an_unknown_case_is_a_404(evaluator: Evaluator) -> None:
    response = await evaluator.read(str(uuid.uuid4()))

    assert response.status_code == 404
    assert error_code(response) == "case_not_found"


async def test_metrics_are_the_ops_heads_numbers(evaluator: Evaluator) -> None:
    await evaluator.started()

    response = await evaluator.http.get("/api/v1/eval/metrics")

    assert response.status_code == 200
    expected = await OpsMetricsService(
        evaluator.sessions, prices=LlmPrices.from_settings(evaluator.settings)
    ).snapshot()
    assert OpsMetrics.model_validate(response.json()) == expected


async def test_nothing_the_customer_typed_reaches_the_logs(
    evaluator: Evaluator, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    typed = f"Please come tomorrow evening {secrets.token_hex(4)}"

    case_id = await evaluator.started()
    await evaluator.say(case_id, typed)

    assert typed not in caplog.text
    assert fake.SYNTHETIC_NAME not in caplog.text
    assert fake.SYNTHETIC_PHONE not in caplog.text
    assert EVAL_KEY not in caplog.text


async def test_without_a_conversation_service_the_evaluator_is_unavailable(
    evaluator: Evaluator,
) -> None:
    evaluator.app.dependency_overrides[get_conversation_service] = lambda: None

    response = await evaluator.submit()

    assert response.status_code == 503
