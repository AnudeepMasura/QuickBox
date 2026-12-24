"""LoginThrottle against the real Redis: the lock lasts a full window."""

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


async def test_the_lock_runs_a_full_window_from_the_failure_that_set_it(
    redis: Redis, throttle: LoginThrottle, username: str
) -> None:
    await throttle.failed(username)
    await anyio.sleep(1.2)  # most of the window passes before the next failure
    await throttle.failed(username)

    assert await throttle.retry_after(username) is not None
    assert await redis.pttl(throttle.key_for(username)) > LOCKOUT_MS * 0.8


async def test_the_count_starts_over_once_the_window_passes(
    throttle: LoginThrottle, username: str
) -> None:
    await throttle.failed(username)
    # A full second past the window: Redis runs on the WSL clock, which can drift.
    await anyio.sleep(3)
    await throttle.failed(username)

    assert await throttle.retry_after(username) is None


async def test_the_username_itself_is_not_kept_in_redis(
    redis: Redis, throttle: LoginThrottle, username: str
) -> None:
    await throttle.failed(username)

    assert username not in throttle.key_for(username)
    assert await redis.exists(throttle.key_for(username)) == 1
