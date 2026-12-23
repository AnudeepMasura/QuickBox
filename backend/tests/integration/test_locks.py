"""Postgres advisory locks: one holder per (namespace, key) across all processes."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import anyio
import pytest
import sqlalchemy
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import locks
from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.locks import LockNamespace, advisory_lock

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def fresh_key() -> str:
    # Advisory locks are database-wide, not per schema: never reuse a real key.
    return f"test-{uuid.uuid4()}"


@pytest.fixture
async def pooled_engine(live_settings: Settings) -> AsyncIterator[AsyncEngine]:
    # The app's engine pools connections (db_engine does not): a session that
    # still holds a lock and goes back to the pool would keep it indefinitely.
    engine = create_db_engine(live_settings)
    yield engine
    await engine.dispose()


async def is_free(fresh_sessions: AsyncEngine, key: str) -> bool:
    # db_engine has no pool, so this asks from a brand-new session: a lock
    # leaked on a pooled one shows up as taken.
    async with advisory_lock(fresh_sessions, LockNamespace.TMS_WRITE, key) as free:
        return free


class _UnlockFails:
    """sqlalchemy.func, except that the unlock calls a function that does not exist."""

    def __getattr__(self, name: str) -> Any:
        target = "rf_test_no_such_function" if name == "pg_advisory_unlock" else name
        return getattr(sqlalchemy.func, target)


async def test_a_second_holder_is_refused_while_the_first_holds(db_engine: AsyncEngine) -> None:
    key = fresh_key()
    async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as first:
        async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as second:
            assert (first, second) == (True, False)


async def test_the_lock_is_free_again_after_release(db_engine: AsyncEngine) -> None:
    key = fresh_key()
    async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as first:
        assert first
    async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as again:
        assert again


async def test_the_lock_is_released_when_the_body_raises(db_engine: AsyncEngine) -> None:
    key = fresh_key()
    with pytest.raises(RuntimeError):
        async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key):
            raise RuntimeError("boom")

    async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as again:
        assert again


async def test_other_keys_and_namespaces_do_not_block(db_engine: AsyncEngine) -> None:
    key = fresh_key()
    async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, key) as held:
        async with advisory_lock(db_engine, LockNamespace.TMS_WRITE, fresh_key()) as other_key:
            async with advisory_lock(db_engine, LockNamespace.WORKER_JOB, key) as other_space:
                assert (held, other_key, other_space) == (True, True, True)


async def test_a_failed_unlock_does_not_leave_the_lock_in_the_pool(
    pooled_engine: AsyncEngine, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = fresh_key()
    monkeypatch.setattr(locks, "func", _UnlockFails())
    async with advisory_lock(pooled_engine, LockNamespace.TMS_WRITE, key) as held:
        assert held
    monkeypatch.undo()

    assert await is_free(db_engine, key)


async def test_a_cancelled_holder_does_not_leave_the_lock_in_the_pool(
    pooled_engine: AsyncEngine, db_engine: AsyncEngine
) -> None:
    # anyio cancellation (task groups, request cancellation) is level-triggered:
    # every later await in the cancelled scope is cancelled too, the unlock included.
    key = fresh_key()
    with anyio.CancelScope() as scope:
        async with advisory_lock(pooled_engine, LockNamespace.TMS_WRITE, key) as held:
            assert held
            scope.cancel()
            await anyio.sleep(1)

    assert await is_free(db_engine, key)
