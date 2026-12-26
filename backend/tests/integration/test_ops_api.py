"""The ops dashboard API (Phase 9) over HTTP: shapes, error codes, roles.

The rules themselves are tested on DeskService (test_desk.py); this checks what
the routes add: sign-in and roles, validation, the error envelope, and waiting
customer messages handled after a desk action.
"""

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.auth import current_ops_user
from app.api.deps import get_conversation_service, get_desk_service, get_ops_metrics_service
from app.core.config import Settings
from app.core.locks import LockNamespace, advisory_lock
from app.main import create_app
from app.models import Suppression
from app.models.enums import CaseOutcome, CaseStatus, Language, MessageSender, OpsRole
from app.repositories.conversations import ConversationRepository
from app.schemas.chat import MAX_CHAT_MESSAGE_CHARS
from app.services.ops_auth import OpsIdentity
from app.services.ops_metrics import LlmPrices, OpsMetricsService
from tests.integration.test_desk import DeskWorld

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

API = "/api/v1/ops"
PRICES = LlmPrices(input_inr_per_million=Decimal("10"), output_inr_per_million=Decimal("40"))
SUMMARY_KEYS = {
    "conversation_id",
    "awb",
    "brand",
    "customer_name",
    "city",
    "reason_code",
    "attempt_no",
    "case_status",
    "outcome",
    "handler",
    "desk_user",
    "language",
    "last_message_at",
}
DETAIL_KEYS = SUMMARY_KEYS | {
    "courier_remark",
    "attempted_at",
    "payment_mode",
    "cod_amount_inr",
    "stage",
    "customer_opted_out",
    "llm_calls",
    "chat_url",
    "chat_link_expires_at",
    "messages",
    "timeline",
}


class ApiWorld:
    def __init__(self, world: DeskWorld, settings: Settings) -> None:
        self.world = world
        self.signed_in: OpsIdentity = world.me
        app = create_app(settings)
        app.dependency_overrides[get_desk_service] = lambda: world.desk
        app.dependency_overrides[get_ops_metrics_service] = lambda: OpsMetricsService(
            world.sessions, prices=PRICES
        )
        app.dependency_overrides[get_conversation_service] = lambda: world.conversations
        app.dependency_overrides[current_ops_user] = lambda: self.signed_in
        # ASGITransport runs background tasks before the response returns.
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    def sign_in_as(self, role: OpsRole) -> None:
        self.signed_in = self.world.me.model_copy(update={"role": role})


@pytest.fixture
async def api(
    db_sessions: Sessions, db_engine: AsyncEngine, live_settings: Settings
) -> AsyncIterator[ApiWorld]:
    world = DeskWorld(db_sessions, db_engine, live_settings)
    await world.add_users()
    w = ApiWorld(world, live_settings)
    yield w
    await w.http.aclose()


def _code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


# ---------- reading ----------


async def test_the_list_shows_summaries_and_tab_counts(api: ApiWorld) -> None:
    await api.world.conversation("queue")

    response = await api.http.get(f"{API}/conversations", params={"view": "queue"})

    assert response.status_code == 200
    body = response.json()
    (item,) = body["items"]
    assert set(item) == SUMMARY_KEYS  # no phone hash, no draft
    assert body["next_cursor"] is None
    assert body["counts"]["queue"] == 1


async def test_the_list_starts_with_the_queue(api: ApiWorld) -> None:
    queued = await api.world.conversation("queue")
    await api.world.conversation("bot")

    response = await api.http.get(f"{API}/conversations")

    assert [item["conversation_id"] for item in response.json()["items"]] == [str(queued)]


async def test_the_list_takes_filters(api: ApiWorld) -> None:
    await api.world.conversation("queue", brand="Alpha")
    wanted = await api.world.conversation("queue", brand="Beta", preferred_language=Language.TA)

    response = await api.http.get(
        f"{API}/conversations",
        params={"view": "all", "brand": "Beta", "language": "ta", "case_status": "handed_off"},
    )

    assert response.status_code == 200
    assert [item["conversation_id"] for item in response.json()["items"]] == [str(wanted)]


async def test_the_brands_come_from_the_cases(api: ApiWorld) -> None:
    await api.world.conversation(brand="Beta")
    await api.world.conversation(brand="Alpha")

    response = await api.http.get(f"{API}/brands")

    assert (response.status_code, response.json()) == (200, {"brands": ["Alpha", "Beta"]})


async def test_a_conversation_shows_its_case_and_every_message(api: ApiWorld) -> None:
    conversation_id = await api.world.conversation("mine")
    await api.world.say(conversation_id, "Can you come on Friday?")

    response = await api.http.get(f"{API}/conversations/{conversation_id}")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == DETAIL_KEYS
    assert [m["sender"] for m in body["messages"]] == ["bot", "customer"]
    assert set(body["messages"][0]) == {"id", "sender", "body", "sent_at", "author"}
    assert set(body["timeline"][0]) == {"kind", "occurred_at", "actor", "detail"}
    assert [e["kind"] for e in body["timeline"]][:2] == ["ndr_received", "contacted"]
    assert "Friday" not in str(body["timeline"])  # the customer's words stay in the thread


async def test_a_timeline_detail_carries_only_what_the_event_has(api: ApiWorld) -> None:
    # The desk's validator reads a missing field as "not carried"; null is not that.
    conversation_id = await api.world.conversation("mine")

    response = await api.http.get(f"{API}/conversations/{conversation_id}")

    timeline = response.json()["timeline"]
    assert timeline[0] == {**timeline[0], "kind": "ndr_received", "detail": {}}
    assert all(None not in event["detail"].values() for event in timeline)


# ---------- acting ----------


async def test_take_over_reply_and_close(api: ApiWorld) -> None:
    conversation_id = await api.world.conversation()
    path = f"{API}/conversations/{conversation_id}"

    assert (await api.http.post(f"{path}/takeover")).status_code == 204
    assert (await api.http.post(f"{path}/messages", json={"text": "Hello"})).status_code == 204
    assert (await api.http.post(f"{path}/close")).status_code == 204

    _, case = await api.world.row(conversation_id)
    assert case.outcome is CaseOutcome.CLOSED_BY_DESK
    (reply,) = await api.world.messages(conversation_id, MessageSender.DESK)
    assert reply.body == "Hello"


async def test_each_refusal_has_its_own_code(api: ApiWorld) -> None:
    closed = await api.world.conversation("closed")
    queued = await api.world.conversation("queue")
    opted_out = await api.world.conversation("mine")
    await api.world.suppress(opted_out)
    busy = await api.world.conversation("mine")

    async def post(conversation_id: uuid.UUID, action: str) -> httpx.Response:
        return await api.http.post(
            f"{API}/conversations/{conversation_id}/{action}", json={"text": "Hello"}
        )

    assert _code(await post(closed, "takeover")) == "case_closed"
    assert _code(await post(queued, "messages")) == "not_your_conversation"
    assert _code(await post(opted_out, "messages")) == "customer_opted_out"
    async with advisory_lock(api.world.engine, LockNamespace.CONVERSATION, str(busy)) as held:
        assert held
        response = await post(busy, "messages")
    assert (response.status_code, _code(response)) == (409, "conversation_busy")
    missing = await api.http.get(f"{API}/conversations/{uuid.uuid4()}")
    assert (missing.status_code, _code(missing)) == (404, "not_found")


async def test_a_desk_action_lets_the_bot_handle_waiting_messages(api: ApiWorld) -> None:
    # A message stored while the desk held the lock found it taken: the route hands
    # the conversation back to ConversationService afterwards, so STOP is honoured now.
    conversation_id = await api.world.conversation()
    async with api.world.sessions.begin() as session:
        stop = await ConversationRepository(session).add_message(
            conversation_id, sender=MessageSender.CUSTOMER, body="STOP"
        )

    response = await api.http.post(f"{API}/conversations/{conversation_id}/takeover")

    assert response.status_code == 204
    conversation, case = await api.world.row(conversation_id)
    assert conversation.last_handled_message_id == stop.id
    assert (case.status, case.outcome) == (CaseStatus.CLOSED, CaseOutcome.OPTED_OUT)
    async with api.world.sessions() as session:
        suppressed = await session.scalar(
            select(Suppression.id).where(Suppression.source_case_id == case.id)
        )
    assert suppressed is not None


# ---------- the numbers ----------


async def test_the_numbers_are_for_the_ops_head(api: ApiWorld) -> None:
    api.sign_in_as(OpsRole.DESK)
    refused = await api.http.get(f"{API}/metrics")
    assert (refused.status_code, _code(refused)) == (403, "forbidden")

    api.sign_in_as(OpsRole.OPS_HEAD)
    response = await api.http.get(f"{API}/metrics")

    assert response.status_code == 200
    body = response.json()
    assert body["rescued"] == 0
    assert body["llm_cost_inr"] == "0.00"  # money as an exact string
    assert body["cost_per_rescue_inr"] is None


# ---------- validation ----------


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"view": "everything"}, "validation_error"),
        ({"cursor": "not a cursor"}, "validation_error"),
        ({"cursor": "bm9uc2Vuc2U"}, "invalid_cursor"),
        ({"awb": "AWB 123"}, "validation_error"),
        ({"awb": "A" * 65}, "validation_error"),
        ({"limit": 0}, "validation_error"),
        ({"limit": 101}, "validation_error"),
        ({"reason_code": "LOST_IN_SPACE"}, "validation_error"),
        ({"language": "fr"}, "validation_error"),
        ({"case_status": "maybe"}, "validation_error"),
        ({"brand": ""}, "validation_error"),
        ({"brand": "B" * 101}, "validation_error"),
    ],
)
async def test_bad_list_parameters_are_refused(
    api: ApiWorld, params: dict[str, object], code: str
) -> None:
    response = await api.http.get(f"{API}/conversations", params=params)

    assert (response.status_code, _code(response)) == (422, code)


async def test_a_path_that_is_not_a_conversation_id_is_refused(api: ApiWorld) -> None:
    response = await api.http.get(f"{API}/conversations/not-a-uuid")

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "   "},
        {"text": "x" * (MAX_CHAT_MESSAGE_CHARS + 1)},
        {"text": "Hello", "sender": "bot"},
        {"text": "nul\x00byte"},
        {},
    ],
)
async def test_a_reply_follows_the_chat_message_rules(
    api: ApiWorld, payload: dict[str, object]
) -> None:
    conversation_id = await api.world.conversation("mine")

    response = await api.http.post(f"{API}/conversations/{conversation_id}/messages", json=payload)

    assert response.status_code == 422
    for detail in response.json()["error"]["details"]:
        assert set(detail) == {"loc", "msg", "type"}  # the rejected text is not echoed
    assert await api.world.messages(conversation_id, MessageSender.DESK) == []
