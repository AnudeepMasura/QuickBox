"""The shared TMS rate limiter, against the real Redis from `.env`.

OBS: the TMS allows 30 requests per window per key, and 5xx answers count too.
The limiter lives in Redis so every worker and request handler shares one budget.
Windows here are shortened to fractions of a second; the logic is the same.
"""

import time
import uuid
from collections.abc import AsyncIterator, Callable

import pytest
from redis.asyncio import Redis

from app.integrations.tms.errors import TmsTransientError
from app.integrations.tms.rate_limiter import Priority, RedisRateLimiter

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

WINDOW_S = 0.5
# Generous bounds: a Redis round trip is ~1 ms, sleeps can overshoot on a busy machine.
INSTANT_S = 0.2
NEARLY_A_WINDOW_S = WINDOW_S * 0.8

MakeLimiter = Callable[..., RedisRateLimiter]


@pytest.fixture
async def make_limiter(redis: Redis) -> AsyncIterator[MakeLimiter]:
    buckets: list[str] = []

    def _make(
        *,
        bucket: str | None = None,
        limit: int = 3,
        low_priority_limit: int = 2,
        max_wait_seconds: float = 5.0,
    ) -> RedisRateLimiter:
        bucket = bucket or f"test-{uuid.uuid4().hex}"
        buckets.append(bucket)
        return RedisRateLimiter(
            redis,
            bucket=bucket,
            limit=limit,
            low_priority_limit=low_priority_limit,
            window_seconds=WINDOW_S,
            max_wait_seconds=max_wait_seconds,
        )

    yield _make
    for bucket in set(buckets):
        await redis.delete(*RedisRateLimiter.redis_keys(bucket))


async def timed(limiter: RedisRateLimiter, priority: Priority = Priority.HIGH) -> float:
    started = time.monotonic()
    await limiter.acquire(priority)
    return time.monotonic() - started


async def test_takes_up_to_the_limit_without_waiting(make_limiter: MakeLimiter) -> None:
    limiter = make_limiter(limit=3)

    durations = [await timed(limiter) for _ in range(3)]

    assert max(durations) < INSTANT_S


async def test_waits_for_the_oldest_request_to_leave_the_window(make_limiter: MakeLimiter) -> None:
    limiter = make_limiter(limit=3)
    for _ in range(3):
        await limiter.acquire(Priority.HIGH)

    assert await timed(limiter) >= NEARLY_A_WINDOW_S


async def test_low_priority_leaves_headroom_for_high_priority(make_limiter: MakeLimiter) -> None:
    # Polling must never starve a customer-facing write or pincode check.
    limiter = make_limiter(limit=3, low_priority_limit=2, max_wait_seconds=0.05)
    await limiter.acquire(Priority.LOW)
    await limiter.acquire(Priority.LOW)

    with pytest.raises(TmsTransientError):
        await limiter.acquire(Priority.LOW)
    assert await timed(limiter, Priority.HIGH) < INSTANT_S


async def test_gives_up_instead_of_waiting_longer_than_allowed(make_limiter: MakeLimiter) -> None:
    limiter = make_limiter(limit=1, low_priority_limit=1, max_wait_seconds=0.05)
    await limiter.acquire(Priority.HIGH)

    started = time.monotonic()
    with pytest.raises(TmsTransientError) as caught:
        await limiter.acquire(Priority.HIGH)

    assert time.monotonic() - started < INSTANT_S  # fails fast, does not sleep first
    assert caught.value.retry_after is not None
    assert 0 < caught.value.retry_after <= WINDOW_S


async def test_a_pause_after_a_429_holds_back_every_caller(make_limiter: MakeLimiter) -> None:
    limiter = make_limiter(limit=30)

    await limiter.pause(0.3)

    assert await timed(limiter) >= 0.25


async def test_a_pause_longer_than_the_wait_budget_fails_fast(make_limiter: MakeLimiter) -> None:
    limiter = make_limiter(max_wait_seconds=0.05)
    await limiter.pause(50)  # OBS: the TMS said Retry-After: 50

    with pytest.raises(TmsTransientError) as caught:
        await limiter.acquire(Priority.HIGH)

    assert caught.value.retry_after is not None
    assert caught.value.retry_after > 49


async def test_limiters_on_the_same_bucket_share_one_budget(make_limiter: MakeLimiter) -> None:
    # Two processes (e.g. the poller and the API) using the same TMS key.
    bucket = f"test-{uuid.uuid4().hex}"
    first = make_limiter(bucket=bucket, limit=2, max_wait_seconds=0.05)
    second = make_limiter(bucket=bucket, limit=2, max_wait_seconds=0.05)
    await first.acquire(Priority.HIGH)
    await first.acquire(Priority.HIGH)

    with pytest.raises(TmsTransientError):
        await second.acquire(Priority.HIGH)


async def test_different_buckets_do_not_interfere(make_limiter: MakeLimiter) -> None:
    first = make_limiter(limit=1, low_priority_limit=1, max_wait_seconds=0.05)
    second = make_limiter(limit=1, low_priority_limit=1, max_wait_seconds=0.05)
    await first.acquire(Priority.HIGH)

    assert await timed(second) < INSTANT_S


async def test_leaves_no_keys_behind_once_the_window_passes(
    make_limiter: MakeLimiter, redis: Redis
) -> None:
    bucket = f"test-{uuid.uuid4().hex}"
    limiter = make_limiter(bucket=bucket)
    await limiter.acquire(Priority.HIGH)
    requests_key, _ = RedisRateLimiter.redis_keys(bucket)

    ttl_ms = await redis.pttl(requests_key)

    assert 0 < ttl_ms <= WINDOW_S * 1000


@pytest.mark.parametrize(("limit", "low_priority_limit"), [(3, 4), (3, 0)])
async def test_rejects_a_low_priority_share_outside_the_budget(
    make_limiter: MakeLimiter, limit: int, low_priority_limit: int
) -> None:
    with pytest.raises(ValueError, match="low_priority_limit"):
        make_limiter(limit=limit, low_priority_limit=low_priority_limit)
