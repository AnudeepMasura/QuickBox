"""Postgres advisory locks: one holder per (namespace, key) across all processes."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.locks import LockNamespace, advisory_lock

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def fresh_key() -> str:
    # Advisory locks are database-wide, not per schema: never reuse a real key.
    return f"test-{uuid.uuid4()}"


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
