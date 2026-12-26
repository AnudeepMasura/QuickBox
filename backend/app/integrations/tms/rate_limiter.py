"""One shared request budget for the TMS, kept in Redis.

OBS (docs/03-tms-api.md): 30 requests per window per key, 5xx answers included,
then 429 + Retry-After. Every process that calls the TMS (poller, API, workers)
must draw from the same budget, so it lives in Redis, not in process memory.

- Sliding window log: a sorted set of request times. A sliding window is never
  looser than the TMS's own window, whichever kind it is.
- Redis's clock (TIME) is the only clock, so hosts with skewed clocks still agree.
- Priority: LOW callers (background polling) may use only part of the budget,
  so HIGH callers (customer-facing writes, pincode checks) always find a slot.
- pause(): after a 429, every caller waits out the TMS's Retry-After.
"""

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Protocol

from pydantic import SecretStr
from redis.asyncio import Redis

from app.integrations.tms.errors import TmsTransientError

MS_PER_SECOND = 1000

# Returns 0 when a slot was taken, otherwise how many ms to wait before retrying.
_ACQUIRE_SCRIPT = """
local paused_ms = redis.call('PTTL', KEYS[2])
if paused_ms > 0 then
  return paused_ms
end
local time = redis.call('TIME')
local now = tonumber(time[1]) * 1000 + math.floor(tonumber(time[2]) / 1000)
local window = tonumber(ARGV[1])
local allowed = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local used = redis.call('ZCARD', KEYS[1])
if used < allowed then
  redis.call('ZADD', KEYS[1], now, ARGV[3])
  redis.call('PEXPIRE', KEYS[1], window)
  return 0
end
-- A slot frees once the entry at (used - allowed), counted from the oldest,
-- leaves the window.
local blocking = redis.call('ZRANGE', KEYS[1], used - allowed, used - allowed, 'WITHSCORES')
return math.max(1, tonumber(blocking[2]) + window - now)
"""


class Priority(StrEnum):
    HIGH = "high"  # someone is waiting: customer-facing writes and checks
    LOW = "low"  # background work that can wait: polling the NDR feed


class RateLimiter(Protocol):
    async def acquire(self, priority: Priority) -> None: ...

    async def pause(self, seconds: float) -> None: ...


def rate_limit_bucket(api_key: SecretStr) -> str:
    """Names the budget after the TMS key (the limit is per key) without storing the key."""
    return hashlib.sha256(api_key.get_secret_value().encode()).hexdigest()[:16]


class RedisRateLimiter:
    def __init__(
        self,
        redis: Redis,
        *,
        bucket: str,
        limit: int,
        low_priority_limit: int,
        window_seconds: float,
        max_wait_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not 1 <= low_priority_limit <= limit:
            raise ValueError("need 1 <= low_priority_limit <= limit")
        self._redis = redis
        self.bucket = bucket  # a hash of the key, never the key itself
        self._requests_key, self._pause_key = self.redis_keys(bucket)
        self._allowed = {Priority.HIGH: limit, Priority.LOW: low_priority_limit}
        self._window_ms = round(window_seconds * MS_PER_SECOND)
        self._max_wait_seconds = max_wait_seconds
        self._sleep = sleep
        self._script = redis.register_script(_ACQUIRE_SCRIPT)

    @staticmethod
    def redis_keys(bucket: str) -> tuple[str, str]:
        # The {hash tag} keeps both keys on one Redis Cluster slot, which a
        # script touching both requires.
        return f"rf:tms:{{{bucket}}}:requests", f"rf:tms:{{{bucket}}}:paused"

    async def acquire(self, priority: Priority) -> None:
        """Take one request slot, waiting up to max_wait_seconds in total."""
        waited = 0.0
        while True:
            wait_ms = await self._script(
                keys=[self._requests_key, self._pause_key],
                args=[self._window_ms, self._allowed[priority], uuid.uuid4().hex],
            )
            if wait_ms == 0:
                return
            wait = wait_ms / MS_PER_SECOND
            if waited + wait > self._max_wait_seconds:
                raise TmsTransientError("no TMS request slot free in time", retry_after=wait)
            await self._sleep(wait)
            waited += wait

    async def pause(self, seconds: float) -> None:
        """Hold back every caller on this key, e.g. for a 429's Retry-After."""
        await self._redis.set(self._pause_key, 1, px=max(1, round(seconds * MS_PER_SECOND)))
