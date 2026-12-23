"""Smoke test against the REAL TMS sandbox. Opt-in: uv run pytest --run-tms-live -m tms_live

Each run creates a throwaway sandbox tenant (its own copy of the 2,000 seed NDRs
and its own rate budget), so the development tenant is never written to.
About 8 requests. Assertions avoid customer fields: never print them.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis

from app.core.config import Settings
from app.integrations.tms.client import TmsClient, create_tms_client
from app.integrations.tms.errors import TmsProtocolError, TmsRejectedError
from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.rate_limiter import RedisRateLimiter, rate_limit_bucket
from app.integrations.tms.reattempt_window import bookable_dates, ist_today
from app.integrations.tms.schemas import ReattemptRequest, Slot
from app.models.enums import ReasonCode

pytestmark = [pytest.mark.integration, pytest.mark.tms_live, pytest.mark.anyio]

SEED_NDR_COUNT = 2000  # OBS: every new tenant starts with 2,000 open NDRs
TENANT_CREATED = 201
BEYOND_WINDOW_DAYS = 5
LIVE_INTENT = "live-smoke-test"  # each run has its own tenant, so one intent suffices


@pytest.fixture
async def live_tms(live_settings: Settings, redis: Redis) -> AsyncIterator[TmsClient]:
    async with httpx2.AsyncClient(base_url=str(live_settings.tms_base_url), timeout=30) as http:
        response = await http.post("/v1/sandbox/tenants", json={"name": "rescueflow-live-test"})
    assert response.status_code == TENANT_CREATED
    key = SecretStr(response.json()["api_key"])
    client = create_tms_client(live_settings.model_copy(update={"tms_api_key": key}), redis)
    try:
        yield client
    finally:
        await client.aclose()
        await redis.delete(*RedisRateLimiter.redis_keys(rate_limit_bucket(key)))


async def test_reads_writes_replays_and_rejects_against_the_real_sandbox(
    live_tms: TmsClient,
) -> None:
    page = await live_tms.list_ndrs(status="open", page=1)
    assert (page.total, len(page.data), page.next_page) == (SEED_NDR_COUNT, 50, 2)
    unreachable = [n for n in page.data if n.reason_code is ReasonCode.CUSTOMER_NOT_REACHABLE]
    first, second, third = unreachable[:3]

    shipment = await live_tms.get_shipment(first.awb)
    assert (shipment.status, shipment.next_attempt, shipment.opted_out) == ("NDR", None, False)

    pincode = await live_tms.check_pincode(first.address.pincode)
    assert pincode.valid

    today = ist_today(datetime.now(UTC))
    request = ReattemptRequest(date=bookable_dates(today)[-1], slot=Slot.AFTERNOON)
    key = derive_idempotency_key(
        tms_ndr_id=first.ndr_id, action=request.action, intent_id=LIVE_INTENT
    )

    booked = await live_tms.write(first.awb, request, idempotency_key=key)
    assert booked.status == "REATTEMPT_SCHEDULED"
    assert booked.next_attempt is not None
    assert (booked.next_attempt.date, booked.next_attempt.slot) == (request.date, request.slot)

    replayed = await live_tms.write(first.awb, request, idempotency_key=key)
    assert replayed == booked

    # OBS: a key reused on another shipment replays the first answer and writes
    # nothing; the client must notice.
    with pytest.raises(TmsProtocolError):
        await live_tms.write(second.awb, request, idempotency_key=key)

    too_late = ReattemptRequest(date=today + timedelta(days=BEYOND_WINDOW_DAYS), slot=Slot.MORNING)
    with pytest.raises(TmsRejectedError) as caught:
        await live_tms.write(
            third.awb,
            too_late,
            idempotency_key=derive_idempotency_key(
                tms_ndr_id=third.ndr_id, action=too_late.action, intent_id=LIVE_INTENT
            ),
        )
    assert (caught.value.status_code, caught.value.code) == (422, "BAD_DATE")
