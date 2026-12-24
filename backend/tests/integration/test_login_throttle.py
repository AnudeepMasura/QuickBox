"""LoginThrottle against the real Redis: attempts are reserved atomically, and the
lock lasts a full window."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import anyio
import pytest
from redis.asyncio import Redis

from app.services.login_throttle import LoginThrottle

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MAX_FAILURES = 2
# Short, so the test can let most of a window pass.
LOCKOUT = timedelta(seconds=2)
LOCKOUT_MS = 2000


@pytest.fixture
async def throttle(redis: Redis) -> LoginThrottle:
    return LoginThrottle(redis, max_failures=MAX_FAILURES, lockout=LOCKOUT)


@pytest.fixture
async def username(throttle: LoginThrottle) -> AsyncIterator[str]:
    name = f"desk.{uuid.uuid4().hex[:10]}"
    yield name
    await throttle.succeeded(name)


async def test_attempts_past_the_limit_are_refused(throttle: LoginThrottle, username: str) -> None:
    allowed = [await throttle.reserve(username) for _ in range(MAX_FAILURES)]
    refused = await throttle.reserve(username)

    assert allowed == [None] * MAX_FAILURES
    assert refused is not None and 1 <= refused <= LOCKOUT.total_seconds()


async def test_concurrent_attempts_cannot_pass_the_limit(
    throttle: LoginThrottle, username: str
) -> None:
    answers = await asyncio.gather(*(throttle.reserve(username) for _ in range(10)))

    assert answers.count(None) == MAX_FAILURES


async def test_a_success_clears_the_count(throttle: LoginThrottle, username: str) -> None:
    for _ in range(MAX_FAILURES):
        await throttle.reserve(username)

    await throttle.succeeded(username)

    assert await throttle.reserve(username) is None


async def test_the_lock_runs_a_full_window_from_the_last_allowed_attempt(
    redis: Redis, throttle: LoginThrottle, username: str
) -> None:
    await throttle.reserve(username)
    await anyio.sleep(1.2)  # most of the window passes before the last allowed attempt
    await throttle.reserve(username)

    assert await throttle.reserve(username) is not None
    assert await redis.pttl(throttle.key_for(username)) > LOCKOUT_MS * 0.8


async def test_the_count_starts_over_once_the_window_passes(
    throttle: LoginThrottle, username: str
) -> None:
    await throttle.reserve(username)
    # A full second past the window: Redis runs on the WSL clock, which can drift.
    await anyio.sleep(3)

    assert [await throttle.reserve(username) for _ in range(MAX_FAILURES)] == [None] * MAX_FAILURES


async def test_the_username_itself_is_not_kept_in_redis(
    redis: Redis, throttle: LoginThrottle, username: str
) -> None:
    await throttle.reserve(username)

    assert username not in throttle.key_for(username)
    assert await redis.exists(throttle.key_for(username)) == 1
