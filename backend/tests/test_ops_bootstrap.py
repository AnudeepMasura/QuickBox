"""Exercise bootstrap decisions without a database. Locking is tested on PostgreSQL."""

import secrets
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models import OpsAdminBootstrap
from app.models.enums import OpsRole
from app.services import ops_bootstrap
from app.services.ops_bootstrap import BootstrapConflictError, BootstrapResult

pytestmark = pytest.mark.anyio


def session_factory() -> tuple[MagicMock, MagicMock]:
    session = MagicMock()
    session.get = AsyncMock(return_value=None)
    session.scalar = AsyncMock(return_value=None)
    session.execute = AsyncMock()
    transaction = MagicMock()
    transaction.__aenter__ = AsyncMock(return_value=session)
    transaction.__aexit__ = AsyncMock(return_value=False)
    sessions = MagicMock()
    sessions.begin.return_value = transaction
    return sessions, session


async def test_creates_head_and_marker_in_the_locked_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions, session = session_factory()
    add = AsyncMock()
    monkeypatch.setattr(ops_bootstrap, "add_ops_user", add)
    password = secrets.token_urlsafe(24)

    result = await ops_bootstrap.bootstrap_ops_admin(sessions, username="Head", password=password)

    assert result is BootstrapResult.CREATED
    session.execute.assert_awaited_once()
    assert str(session.execute.await_args.args[0]) == (
        "LOCK TABLE ops_users IN SHARE ROW EXCLUSIVE MODE"
    )
    add.assert_awaited_once_with(session, username="Head", password=password, role=OpsRole.OPS_HEAD)
    assert isinstance(session.add.call_args.args[0], OpsAdminBootstrap)


async def test_completion_is_rechecked_after_acquiring_the_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions, session = session_factory()
    session.get.side_effect = [None, OpsAdminBootstrap(id=1)]
    add = AsyncMock()
    monkeypatch.setattr(ops_bootstrap, "add_ops_user", add)

    result = await ops_bootstrap.bootstrap_ops_admin(
        sessions, username="head", password=secrets.token_urlsafe(24)
    )

    assert result is BootstrapResult.ALREADY_COMPLETE
    add.assert_not_awaited()
    session.add.assert_not_called()


async def test_existing_head_closes_bootstrap_without_creating_an_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions, session = session_factory()
    session.scalar.return_value = object()
    add = AsyncMock()
    monkeypatch.setattr(ops_bootstrap, "add_ops_user", add)
    result = await ops_bootstrap.bootstrap_ops_admin(
        sessions, username="other", password=secrets.token_urlsafe(24)
    )
    assert result is BootstrapResult.EXISTING_ADMIN
    add.assert_not_awaited()
    assert isinstance(session.add.call_args.args[0], OpsAdminBootstrap)


async def test_existing_username_is_never_updated_or_promoted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions, session = session_factory()
    session.scalar.side_effect = [None, object()]
    add = AsyncMock()
    monkeypatch.setattr(ops_bootstrap, "add_ops_user", add)
    with pytest.raises(BootstrapConflictError):
        await ops_bootstrap.bootstrap_ops_admin(
            sessions, username="existing", password=secrets.token_urlsafe(24)
        )
    add.assert_not_awaited()
    session.add.assert_not_called()
