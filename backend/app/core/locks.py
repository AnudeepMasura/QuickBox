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

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

logger = logging.getLogger(__name__)


class LockNamespace(IntEnum):
    """First half of the lock id: keeps unrelated uses from colliding."""

    TMS_WRITE = 1  # one TMS write flow per case at a time
    WORKER_JOB = 2  # one running instance of each background job
    CONVERSATION = 3  # one process handles a conversation's messages at a time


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
        # A pooled session that still holds the lock would keep it after we are
        # gone (rollback does not release session locks). So unless we *know*
        # it holds none, the physical connection is closed, not pooled: an
        # error or cancellation anywhere below, even mid-acquire, ends that way.
        holds_nothing = False
        try:
            acquired = bool(await connection.scalar(select(func.pg_try_advisory_lock(*lock_id))))
            # Session-level locks outlive the transaction; don't sit "idle in transaction".
            await connection.commit()
            holds_nothing = not acquired
            try:
                yield acquired
            finally:
                if acquired:
                    holds_nothing = await _release(connection, lock_id)
        finally:
            if not holds_nothing:
                # Shielded: under anyio cancellation every await is cancelled again.
                with anyio.CancelScope(shield=True):
                    await connection.invalidate()


async def _release(connection: AsyncConnection, lock_id: tuple[int, int]) -> bool:
    """Unlock; False if the session may still hold the lock."""
    try:
        released = bool(await connection.scalar(select(func.pg_advisory_unlock(*lock_id))))
        await connection.commit()
    except Exception:
        logger.warning("advisory unlock failed; closing the connection instead", exc_info=True)
        return False
    if not released:
        # Postgres says we did not hold it: our view of this session is wrong.
        logger.warning("advisory unlock found no lock held; closing the connection")
    return released
