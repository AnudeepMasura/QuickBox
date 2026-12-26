"""TmsClient against a scripted fake TMS (httpx2.MockTransport): real HTTP stack, fake server.

Response bodies are synthetic copies of the OBS shapes in docs/03-tms-api.md.
"""

import json
import logging
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis

from app.core.config import Settings
from app.integrations.tms.client import TmsClient, create_tms_client, create_tms_tenant_pool
from app.integrations.tms.errors import (
    TmsConfigurationError,
    TmsProtocolError,
    TmsRejectedError,
    TmsTransientError,
)
from app.integrations.tms.rate_limiter import Priority, RedisRateLimiter, rate_limit_bucket
from app.integrations.tms.schemas import ReattemptRequest, Slot
from tests import tms_payloads as fake
from tests.tms_fakes import (
    BASE_URL,
    FakeLimiter,
    FakeTms,
    Recorder,
    Scripted,
    connect_error,
    err,
    make_client,
    ok,
)

pytestmark = pytest.mark.anyio

REATTEMPT = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING, note="via chat")
KEY = "rf-reattempt-0123456789abcdef"


class Harness:
    def __init__(self, *script: Scripted, max_attempts: int = 3) -> None:
        self.tms = FakeTms(*script)
        self.limiter = FakeLimiter()
        self.recorder = Recorder()
        self.client = make_client(self.tms, self.limiter, self.recorder, max_attempts=max_attempts)

    @property
    def sleeps(self) -> list[float]:
        return self.recorder.sleeps


def assert_message_is_clean(error: Exception) -> None:
    text = str(error)
    for forbidden in (fake.SYNTHETIC_AWB, fake.SYNTHETIC_PINCODE, "http", "synthetic message"):
        assert forbidden not in text


# ---------- reads ----------


async def test_lists_ndrs_with_the_documented_query() -> None:
    h = Harness(ok(fake.ndr_page([fake.ndr()], page=2, total=2000, next_page=3)))

    page = await h.client.list_ndrs(status="open", page=2)

    request = h.tms.requests[0]
    assert (request.method, request.url.path) == ("GET", "/v1/ndr")
    assert dict(request.url.params) == {"status": "open", "page": "2", "per_page": "50"}
    assert (page.page, page.next_page, page.data[0].awb) == (2, 3, fake.SYNTHETIC_AWB)


async def test_reads_a_shipment() -> None:
    h = Harness(ok(fake.shipment()))

    shipment = await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert h.tms.requests[0].url.path == f"/v1/shipments/{fake.SYNTHETIC_AWB}"
    assert shipment.awb == fake.SYNTHETIC_AWB


async def test_checks_a_pincode() -> None:
    h = Harness(ok({"pincode": "560001", "valid": True, "serviceable": True}))

    check = await h.client.check_pincode("560001")

    assert h.tms.requests[0].url.path == "/v1/pincodes/560001"
    assert check.serviceable


@pytest.mark.parametrize("pincode", ["40002", "../ndr", "४००००१"])
async def test_refuses_a_malformed_pincode_without_calling(pincode: str) -> None:
    h = Harness()

    with pytest.raises(ValueError, match="pincode"):
        await h.client.check_pincode(pincode)
    assert h.tms.requests == []


@pytest.mark.parametrize("awb", ["", "../sandbox/tenants", "TST 001", "TST0A0000001?x=1"])
async def test_refuses_a_malformed_awb_without_calling(awb: str) -> None:
    # The AWB goes into the URL path; it must not be able to change the path.
    h = Harness()

    with pytest.raises(ValueError, match="awb"):
        await h.client.get_shipment(awb)
    assert h.tms.requests == []


async def test_polling_is_low_priority_and_customer_calls_are_high() -> None:
    h = Harness(
        ok(fake.ndr_page([])),
        ok(fake.shipment()),
        ok({"pincode": "560001", "valid": True, "serviceable": True}),
        ok(fake.scheduled("2026-12-24", "morning")),
    )

    await h.client.list_ndrs(status="open", page=1)
    await h.client.get_shipment(fake.SYNTHETIC_AWB)
    await h.client.check_pincode("560001")
    await h.client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key=KEY)

    assert h.limiter.acquired == [Priority.LOW, Priority.HIGH, Priority.HIGH, Priority.HIGH]


# ---------- retries ----------


@pytest.mark.parametrize(
    "failure",
    [err(500), err(502), connect_error(), httpx2.ReadTimeout("read timed out")],
    ids=["500", "502", "connect-error", "read-timeout"],
)
async def test_retries_a_transient_failure(failure: Scripted) -> None:
    h = Harness(failure, ok(fake.shipment()))

    shipment = await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert shipment.awb == fake.SYNTHETIC_AWB
    assert len(h.tms.requests) == 2
    assert len(h.limiter.acquired) == 2  # every attempt spends a slot: 5xx count (OBS)


async def test_backs_off_exponentially_between_attempts() -> None:
    h = Harness(err(500), err(500), err(500), ok(fake.shipment()), max_attempts=4)

    await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert h.sleeps == [0.5, 1.0, 2.0]


async def test_gives_up_after_max_attempts() -> None:
    h = Harness(err(500), err(500), err(500), max_attempts=3)

    with pytest.raises(TmsTransientError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert caught.value.status_code == 500
    assert len(h.tms.requests) == 3
    assert_message_is_clean(caught.value)


async def test_a_429_pauses_every_caller_for_retry_after_then_retries() -> None:
    # OBS: 429 + "Retry-After: 50" (integer seconds).
    h = Harness(err(429, "RATE_LIMITED", {"Retry-After": "50"}), ok(fake.shipment()))

    await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert h.limiter.pauses == [50.0]
    assert h.sleeps == []  # the limiter does the waiting, shared with other callers
    assert len(h.tms.requests) == 2


@pytest.mark.parametrize("retry_after", [None, "soon", "-5"])
async def test_a_429_without_a_usable_retry_after_pauses_a_full_window(
    retry_after: str | None,
) -> None:
    headers = {"Retry-After": retry_after} if retry_after is not None else None
    h = Harness(err(429, "RATE_LIMITED", headers), ok(fake.shipment()))

    await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert h.limiter.pauses == [60.0]


async def test_a_huge_retry_after_is_capped() -> None:
    h = Harness(err(429, "RATE_LIMITED", {"Retry-After": "86400"}), ok(fake.shipment()))

    await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert h.limiter.pauses == [120.0]


# ---------- rejections and protocol errors ----------


@pytest.mark.parametrize(
    ("status", "code"),
    [(404, "NOT_FOUND"), (409, "OPTED_OUT"), (422, "NOT_SERVICEABLE")],
)
async def test_a_4xx_is_a_rejection_and_is_not_retried(status: int, code: str) -> None:
    h = Harness(err(status, code))

    with pytest.raises(TmsRejectedError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert (caught.value.status_code, caught.value.code) == (status, code)
    assert len(h.tms.requests) == 1
    assert_message_is_clean(caught.value)


@pytest.mark.parametrize(
    "body",
    [
        {"error": {"code": "has spaces and 9800000001", "message": "x"}},
        {"error": {"code": "A" * 65, "message": "x"}},
        {"detail": "not our envelope"},
        "not json at all",
    ],
)
async def test_keeps_only_well_formed_error_codes(body: Any) -> None:
    # The code is stored in tms_actions.last_error_code: never arbitrary text.
    content = body if isinstance(body, str) else json.dumps(body)
    h = Harness(httpx2.Response(422, content=content))

    with pytest.raises(TmsRejectedError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert caught.value.code is None


@pytest.mark.parametrize(
    "response",
    [
        ok({"unexpected": "shape"}),
        httpx2.Response(200, content=b"<html>gateway</html>"),
        httpx2.Response(302, headers={"Location": "https://elsewhere.example"}),
    ],
    ids=["wrong-shape", "not-json", "redirect"],
)
async def test_an_unexpected_answer_is_a_protocol_error_and_is_not_retried(
    response: httpx2.Response,
) -> None:
    h = Harness(response)

    with pytest.raises(TmsProtocolError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert len(h.tms.requests) == 1
    assert_message_is_clean(caught.value)


# ---------- writes ----------


async def test_write_posts_the_documented_body_with_the_idempotency_key() -> None:
    h = Harness(ok(fake.scheduled("2026-12-24", "morning")))

    state = await h.client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key=KEY)

    request = h.tms.requests[0]
    assert (request.method, request.url.path) == (
        "POST",
        f"/v1/shipments/{fake.SYNTHETIC_AWB}/reattempt",
    )
    assert request.headers["Idempotency-Key"] == KEY
    assert json.loads(request.content) == {
        "date": "2026-12-24",
        "slot": "morning",
        "note": "via chat",
    }
    assert state.next_attempt is not None
    assert state.next_attempt.slot is Slot.MORNING


async def test_a_retried_write_resends_the_same_key_and_body() -> None:
    h = Harness(err(500), connect_error(), ok(fake.scheduled("2026-12-24", "morning")))

    await h.client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key=KEY)

    assert {r.headers["Idempotency-Key"] for r in h.tms.requests} == {KEY}
    assert len({r.content for r in h.tms.requests}) == 1


async def test_a_write_answered_for_another_shipment_is_refused() -> None:
    # OBS: a key reused on another AWB replays that AWB's response and writes nothing.
    h = Harness(ok(fake.scheduled("2026-12-24", "morning", awb=fake.OTHER_AWB)))

    with pytest.raises(TmsProtocolError, match="different shipment") as caught:
        await h.client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key=KEY)

    assert_message_is_clean(caught.value)


async def test_a_write_requires_a_non_empty_idempotency_key() -> None:
    h = Harness()

    with pytest.raises(ValueError, match="idempotency"):
        await h.client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key="")
    assert h.tms.requests == []


# ---------- logging ----------


async def test_retry_warnings_name_the_endpoint_but_not_the_awb(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = Harness(err(503), ok(fake.shipment()))

    with caplog.at_level(logging.WARNING, logger="app.integrations.tms.client"):
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    [record] = [r for r in caplog.records if r.name == "app.integrations.tms.client"]
    logged = record.getMessage() + json.dumps(vars(record), default=str)
    assert "/v1/shipments/{awb}" in logged
    assert fake.SYNTHETIC_AWB not in logged


def test_factory_refuses_to_build_a_client_without_an_api_key(
    make_settings: Callable[..., Settings],
) -> None:
    redis = Redis.from_url("redis://localhost:6379/15")  # never connects: no command is sent

    with pytest.raises(RuntimeError, match="TMS_API_KEY"):
        create_tms_client(make_settings(), redis)


async def test_any_other_http_client_error_is_a_protocol_error() -> None:
    # e.g. a body that cannot be decoded: not a network problem, so not retried.
    h = Harness(httpx2.DecodingError(f"cannot decode body from {BASE_URL}"))

    with pytest.raises(TmsProtocolError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert len(h.tms.requests) == 1
    assert_message_is_clean(caught.value)


@pytest.mark.parametrize(("status", "code"), [(401, "UNAUTHORIZED"), (403, "FORBIDDEN")])
async def test_an_auth_failure_is_a_configuration_error_not_a_final_answer(
    status: int, code: str
) -> None:
    # A wrong or expired key says nothing about the request itself: once the key
    # is fixed, the same write must still be possible. Retrying now won't help.
    h = Harness(err(status, code))

    with pytest.raises(TmsConfigurationError) as caught:
        await h.client.get_shipment(fake.SYNTHETIC_AWB)

    assert isinstance(caught.value, TmsTransientError)
    assert caught.value.status_code == status
    assert len(h.tms.requests) == 1
    assert_message_is_clean(caught.value)


# ---------- one NDR by AWB, and tenant keys (Phase 15: the evaluator's own key) ----------

TENANT_KEY = SecretStr("sandbox-tenant-key-for-unit-tests-0001")
OTHER_TENANT_KEY = SecretStr("sandbox-tenant-key-for-unit-tests-0002")


async def test_finds_one_ndr_by_awb_with_the_documented_query() -> None:
    h = Harness(ok(fake.ndr_page([fake.ndr()])))

    ndr = await h.client.find_ndr(fake.SYNTHETIC_AWB)

    request = h.tms.requests[0]
    assert (request.method, request.url.path) == ("GET", "/v1/ndr")
    assert dict(request.url.params) == {"awb": fake.SYNTHETIC_AWB}
    assert ndr is not None
    assert (ndr.awb, ndr.ndr_id) == (fake.SYNTHETIC_AWB, fake.SYNTHETIC_NDR_ID)
    assert h.limiter.acquired == [Priority.HIGH]  # someone is waiting on the answer


async def test_finds_no_ndr_when_the_tms_lists_none() -> None:
    h = Harness(ok(fake.ndr_page([])))

    assert await h.client.find_ndr(fake.SYNTHETIC_AWB) is None


async def test_finds_no_ndr_when_the_tms_answers_not_found() -> None:
    # Not observed (an unknown AWB may answer an empty list instead): both mean "none".
    h = Harness(err(404, "NOT_FOUND"))

    assert await h.client.find_ndr(fake.SYNTHETIC_AWB) is None


async def test_never_takes_another_shipments_ndr_for_the_one_asked_for() -> None:
    # If the filter were ever ignored, the first page of the feed would come back.
    h = Harness(ok(fake.ndr_page([fake.ndr(awb="TST0A00000099", ndr_id="TSN0A0000099")])))

    assert await h.client.find_ndr(fake.SYNTHETIC_AWB) is None


async def test_an_ndr_that_does_not_match_the_observed_shape_is_a_protocol_error() -> None:
    h = Harness(ok(fake.ndr_page([fake.ndr(attempt_no="first")])))

    with pytest.raises(TmsProtocolError) as caught:
        await h.client.find_ndr(fake.SYNTHETIC_AWB)

    assert_message_is_clean(caught.value)


@pytest.mark.parametrize("awb", ["", "TST/../v1", "TST 1", "x" * 65])
async def test_finding_an_ndr_refuses_a_malformed_awb_without_calling(awb: str) -> None:
    h = Harness()

    with pytest.raises(ValueError):
        await h.client.find_ndr(awb)

    assert h.tms.requests == []


async def test_a_client_with_its_own_key_sends_it_on_every_attempt() -> None:
    tms = FakeTms(err(500), ok(fake.shipment_state()))
    http = httpx2.AsyncClient(base_url=BASE_URL, transport=httpx2.MockTransport(tms))
    client = TmsClient(http, FakeLimiter(), max_attempts=2, sleep=Recorder(), api_key=TENANT_KEY)

    await client.write(fake.SYNTHETIC_AWB, REATTEMPT, idempotency_key=KEY)

    expected = f"Bearer {TENANT_KEY.get_secret_value()}"
    assert [r.headers["Authorization"] for r in tms.requests] == [expected, expected]
    assert all(r.headers["Idempotency-Key"] == KEY for r in tms.requests)


def test_a_client_never_shows_its_key() -> None:
    http = httpx2.AsyncClient(base_url=BASE_URL)
    client = TmsClient(http, FakeLimiter(), max_attempts=1, api_key=TENANT_KEY)

    assert TENANT_KEY.get_secret_value() not in repr(client)
    assert TENANT_KEY.get_secret_value() not in repr(vars(client))


async def test_tenant_clients_share_one_pool_and_each_sends_only_its_own_key(
    make_settings: Callable[..., Settings],
) -> None:
    tms = FakeTms(ok(fake.shipment()), ok(fake.shipment()))
    redis = Redis.from_url("redis://localhost:6379/15")  # never connects: limiter replaced
    pool = create_tms_tenant_pool(
        make_settings(tms_base_url=BASE_URL), redis, transport=httpx2.MockTransport(tms)
    )
    first = pool.client(TENANT_KEY, limiter=FakeLimiter())
    second = pool.client(OTHER_TENANT_KEY, limiter=FakeLimiter())

    await first.get_shipment(fake.SYNTHETIC_AWB)
    await second.get_shipment(fake.SYNTHETIC_AWB)

    assert [r.headers["Authorization"] for r in tms.requests] == [
        f"Bearer {TENANT_KEY.get_secret_value()}",
        f"Bearer {OTHER_TENANT_KEY.get_secret_value()}",
    ]
    await pool.aclose()


def test_the_tenant_pool_has_no_key_of_its_own(make_settings: Callable[..., Settings]) -> None:
    # Fail closed: a request that somehow left without a tenant key carries no key at all,
    # never the server's own TMS_API_KEY.
    redis = Redis.from_url("redis://localhost:6379/15")
    pool = create_tms_tenant_pool(make_settings(tms_api_key="server-own-feed-key-000000"), redis)

    assert "Authorization" not in pool.http.headers


def test_each_tenant_gets_the_rate_limit_bucket_of_its_own_key(
    make_settings: Callable[..., Settings],
) -> None:
    # The TMS limits each key separately: one evaluator's burst must not slow another.
    redis = Redis.from_url("redis://localhost:6379/15")
    pool = create_tms_tenant_pool(make_settings(), redis)

    limiter = pool.limiter_for(TENANT_KEY)

    assert isinstance(limiter, RedisRateLimiter)
    assert limiter.bucket == rate_limit_bucket(TENANT_KEY)
    assert pool.limiter_for(OTHER_TENANT_KEY).bucket != limiter.bucket
