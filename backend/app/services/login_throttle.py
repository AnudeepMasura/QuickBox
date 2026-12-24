"""Failed ops sign-ins per username, kept in Redis so every API process shares them.

`max_failures` failures lock the username for `lockout` from the last of them; a
successful sign-in clears the count. Unknown usernames are counted too: otherwise
the lockout itself would tell real usernames from made-up ones. The price: anyone
can lock a known username for one lockout window (docs/08-security.md).
"""

import hashlib
from datetime import timedelta

from redis.asyncio import Redis

KEY_PREFIX = "rf:login-failures:"


class LoginThrottle:
    def __init__(self, redis: Redis, *, max_failures: int, lockout: timedelta) -> None:
        self._redis = redis
        self._max_failures = max_failures
        self._lockout_seconds = int(lockout.total_seconds())

    @staticmethod
    def key_for(username: str) -> str:
        """The Redis key holding `username`'s failures (DEL it to lift a lock by hand)."""
        # Hashed: people type passwords into the username box, and Redis must not keep one.
        return KEY_PREFIX + hashlib.sha256(username.encode()).hexdigest()

    async def retry_after(self, username: str) -> int | None:
        """Seconds until `username` may try again, or None if it may try now."""
        key = self.key_for(username)
        failures = await self._redis.get(key)
        if failures is None or int(failures) < self._max_failures:
            return None
        # -2: the key expired just now. Either way the caller waits at least a second.
        return max(await self._redis.ttl(key), 1)

    async def failed(self, username: str) -> None:
        key = self.key_for(username)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            # The count lives one window from the first failure, then starts over.
            pipe.expire(key, self._lockout_seconds, nx=True)
            failures, _ = await pipe.execute()
        if failures >= self._max_failures:
            # Locked: one full window from this failure, however old the first one is.
            await self._redis.expire(key, self._lockout_seconds)

    async def succeeded(self, username: str) -> None:
        await self._redis.delete(self.key_for(username))
