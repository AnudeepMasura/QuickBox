"""Cross-process mutual exclusion with Postgres advisory locks.

Why advisory locks: the lock must be held across slow network calls (TMS
requests) without keeping a database transaction open, and it must disappear by
itself if the holder dies. A session-level advisory lock on a dedicated
connection does both: Postgres releases it when that connection closes.

Non-blocking by design: a caller that does not get the lock is told so at once
and decides what to do (usually "try again later").
"""

import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import IntEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


class LockNamespace(IntEnum):
    """First half of the lock id: keeps unrelated uses from colliding."""

    TMS_WRITE = 1  # one TMS write flow per case at a time
    WORKER_JOB = 2  # one running instance of each background job


def _int4(key: str) -> int:
    # Postgres' two-key form takes two int4s. A hash collision only makes two
    # unrelated keys wait for each other: slower, never incorrect.
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big", signed=True)


@asynccontextmanager
async def advisory_lock(
    engine: AsyncEngine, namespace: LockNamespace, key: str
) -> AsyncIterator[bool]:
    """Yields True if this caller now holds the lock, False if someone else does."""
    lock_id = (int(namespace), _int4(key))
    async with engine.connect() as connection:
        acquired = bool(await connection.scalar(select(func.pg_try_advisory_lock(*lock_id))))
        # Session-level locks outlive the transaction; don't sit "idle in transaction".
        await connection.commit()
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    await connection.execute(select(func.pg_advisory_unlock(*lock_id)))
                    await connection.commit()
                except Exception:
                    # The connection is broken; closing it releases the lock anyway.
                    logger.warning("advisory unlock failed; released on disconnect", exc_info=True)
