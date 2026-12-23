"""create_tms_client(): settings → HTTP client + shared Redis limiter, wired correctly.

The transport is faked, so nothing leaves the machine; Redis is the real one.
"""

from collections.abc import AsyncIterator

import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis

from app.core.config import Settings
from app.integrations.tms.client import create_tms_client
from app.integrations.tms.rate_limiter import RedisRateLimiter, rate_limit_bucket
from tests import tms_payloads as fake

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SYNTHETIC_KEY = SecretStr("synthetic-wiring-test-key")


@pytest.fixture
async def wiring_settings(live_settings: Settings, redis: Redis) -> AsyncIterator[Settings]:
    settings = live_settings.model_copy(update={"tms_api_key": SYNTHETIC_KEY})
    yield settings
    await redis.delete(*RedisRateLimiter.redis_keys(rate_limit_bucket(SYNTHETIC_KEY)))


async def test_sends_the_bearer_key_to_the_configured_base_url_through_the_shared_limiter(
    wiring_settings: Settings, redis: Redis
) -> None:
    seen: list[httpx2.Request] = []

    def tms(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=fake.shipment())

    client = create_tms_client(wiring_settings, redis, transport=httpx2.MockTransport(tms))
    try:
        await client.get_shipment(fake.SYNTHETIC_AWB)
    finally:
        await client.aclose()

    [request] = seen
    assert request.url.host == wiring_settings.tms_base_url.host
    assert request.url.path == f"/v1/shipments/{fake.SYNTHETIC_AWB}"
    assert request.headers["Authorization"] == f"Bearer {SYNTHETIC_KEY.get_secret_value()}"
    requests_key, _ = RedisRateLimiter.redis_keys(rate_limit_bucket(SYNTHETIC_KEY))
    assert await redis.zcard(requests_key) == 1
