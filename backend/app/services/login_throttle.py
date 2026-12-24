"""Sign-in attempts per username, kept in Redis so every API process shares them.

reserve() counts an attempt **before** the password is checked, in one atomic Redis
transaction, and refuses it past `max_failures`. Checking first and counting after
the slow verify would let concurrent guesses all slip past the limit. A successful
sign-in clears the count, so in effect `max_failures` failures lock the username
for `lockout` from the last attempt allowed. Unknown usernames are counted too:
otherwise the lockout itself would tell real usernames from made-up ones. The
price: anyone can lock a known username for one lockout window (docs/08-security.md).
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
        """The Redis key holding `username`'s attempts (DEL it to lift a lock by hand)."""
        # Hashed: people type passwords into the username box, and Redis must not keep one.
        return KEY_PREFIX + hashlib.sha256(username.encode()).hexdigest()

    async def reserve(self, username: str) -> int | None:
        """Count one attempt. None: it may go ahead. Otherwise the seconds to wait."""
        key = self.key_for(username)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            # The count lives one window from the first attempt, then starts over.
            pipe.expire(key, self._lockout_seconds, nx=True)
            pipe.ttl(key)
            attempts, _, ttl = await pipe.execute()
        if attempts > self._max_failures:
            # -2: the key expired just now. Either way the caller waits at least a second.
            return max(ttl, 1)
        if attempts == self._max_failures:
            # The last attempt allowed: if it fails, the lock runs a full window from here.
            await self._redis.expire(key, self._lockout_seconds)
        return None

    async def succeeded(self, username: str) -> None:
        await self._redis.delete(self.key_for(username))
