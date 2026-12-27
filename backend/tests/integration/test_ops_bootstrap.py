"""Bootstrap transactions against PostgreSQL, using an isolated schema."""

import asyncio
import secrets
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.database import create_session_factory
from app.models import OpsAdminBootstrap, OpsUser
from app.models.enums import OpsRole
from app.security.passwords import verify_password
from app.services import ops_bootstrap
from app.services.ops_auth import WeakPasswordError, create_ops_user, set_ops_user_active
from app.services.ops_bootstrap import BootstrapConflictError, BootstrapResult, bootstrap_ops_admin
from tests.integration.conftest import make_schema_engine, migrate

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def bootstrap_sessions(
    live_settings: Settings, scratch_schema: str
) -> AsyncIterator[Sessions]:
    engine = make_schema_engine(live_settings, scratch_schema)
    try:
        await migrate(engine, "head")
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def test_concurrent_bootstraps_create_one_head(bootstrap_sessions: Sessions) -> None:
    passwords = [secrets.token_urlsafe(24) for _ in range(6)]
    results = await asyncio.gather(
        *(
            bootstrap_ops_admin(bootstrap_sessions, username=f"head.{i}", password=password)
            for i, password in enumerate(passwords)
        )
    )
    assert results.count(BootstrapResult.CREATED) == 1
    assert results.count(BootstrapResult.ALREADY_COMPLETE) == 5
    async with bootstrap_sessions() as session:
        users = list((await session.scalars(select(OpsUser))).all())
        assert await session.get(OpsAdminBootstrap, 1) is not None
    assert len(users) == 1
    user = users[0]
    index = results.index(BootstrapResult.CREATED)
    assert (user.username, user.role, user.is_active) == (f"head.{index}", OpsRole.OPS_HEAD, True)
    assert verify_password(user.password_hash, passwords[index])
    assert passwords[index] not in user.password_hash


async def test_completion_survives_account_deletion(bootstrap_sessions: Sessions) -> None:
    password = secrets.token_urlsafe(24)
    assert (
        await bootstrap_ops_admin(bootstrap_sessions, username="first", password=password)
        is BootstrapResult.CREATED
    )
    async with bootstrap_sessions.begin() as session:
        await session.execute(delete(OpsUser))
    assert (
        await bootstrap_ops_admin(bootstrap_sessions, username="second", password=password)
        is BootstrapResult.ALREADY_COMPLETE
    )
    async with bootstrap_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(OpsUser)) == 0


@pytest.mark.parametrize("active", [True, False])
async def test_existing_head_closes_bootstrap_without_changing_account(
    bootstrap_sessions: Sessions,
    active: bool,
) -> None:
    original = secrets.token_urlsafe(24)
    await create_ops_user(
        bootstrap_sessions, username="existing", password=original, role=OpsRole.OPS_HEAD
    )
    if not active:
        await set_ops_user_active(bootstrap_sessions, username="existing", active=False)
    result = await bootstrap_ops_admin(
        bootstrap_sessions, username="other", password=secrets.token_urlsafe(24)
    )
    assert result is BootstrapResult.EXISTING_ADMIN
    async with bootstrap_sessions() as session:
        users = list((await session.scalars(select(OpsUser))).all())
        assert await session.get(OpsAdminBootstrap, 1) is not None
    assert len(users) == 1 and users[0].username == "existing"
    assert users[0].is_active is active
    assert verify_password(users[0].password_hash, original)


async def test_existing_desk_user_is_never_promoted_or_reset(bootstrap_sessions: Sessions) -> None:
    original = secrets.token_urlsafe(24)
    await create_ops_user(bootstrap_sessions, username="desk", password=original, role=OpsRole.DESK)
    with pytest.raises(BootstrapConflictError):
        await bootstrap_ops_admin(
            bootstrap_sessions, username=" DESK ", password=secrets.token_urlsafe(24)
        )
    async with bootstrap_sessions() as session:
        user = await session.scalar(select(OpsUser))
        assert await session.get(OpsAdminBootstrap, 1) is None
    assert user is not None and user.role is OpsRole.DESK
    assert verify_password(user.password_hash, original)


async def test_invalid_or_failed_creation_leaves_no_marker_or_account(
    bootstrap_sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(WeakPasswordError):
        await bootstrap_ops_admin(
            bootstrap_sessions, username="first", password=secrets.token_urlsafe(2)
        )
    add = ops_bootstrap.add_ops_user

    async def fail_after_insert(*args: object, **kwargs: object) -> None:
        await add(*args, **kwargs)
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(ops_bootstrap, "add_ops_user", fail_after_insert)
    with pytest.raises(RuntimeError):
        await bootstrap_ops_admin(
            bootstrap_sessions, username="first", password=secrets.token_urlsafe(24)
        )
    async with bootstrap_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(OpsUser)) == 0
        assert await session.get(OpsAdminBootstrap, 1) is None
