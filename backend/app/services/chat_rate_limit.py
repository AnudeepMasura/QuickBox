"""Customer messages per conversation, counted in Redis so every API process shares them.

Each message the chat accepts can cost a TMS pincode check (30 requests a minute,
shared by everything) and an LLM call. A link in the wrong hands, or a stuck client,
must not spend those for every other customer. A fixed window from the first
message: refused messages are counted too, but never stretch the window.
"""

import uuid
from datetime import timedelta

from redis.asyncio import Redis

KEY_PREFIX = "rf:chat-messages:"
DEFAULT_WINDOW = timedelta(minutes=1)


class ChatRateLimit:
    def __init__(
        self,
        redis: Redis,
        *,
        max_messages: int,
        window: timedelta = DEFAULT_WINDOW,
        key_prefix: str = KEY_PREFIX,
    ) -> None:
        """`key_prefix`: a count of its own (the evaluator API's, Phase 15)."""
        self._redis = redis
        self._max_messages = max_messages
        self._window_seconds = int(window.total_seconds())
        self._key_prefix = key_prefix

    @staticmethod
    def key_for(subject: uuid.UUID | str, *, prefix: str = KEY_PREFIX) -> str:
        return f"{prefix}{subject}"

    async def reserve(self, subject: uuid.UUID | str) -> int | None:
        """Count one message (of a conversation, usually). None: accept it. Otherwise the
        seconds to wait."""
        key = self.key_for(subject, prefix=self._key_prefix)
        # One transaction: concurrent messages each see their own count.
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, self._window_seconds, nx=True)
            pipe.ttl(key)
            count, _, ttl = await pipe.execute()
        if count > self._max_messages:
            # -2: the key expired just now. Either way the client waits at least a second.
            return max(ttl, 1)
        return None
