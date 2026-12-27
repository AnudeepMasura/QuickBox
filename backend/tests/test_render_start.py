"""Render startup keeps bootstrap secrets out of subprocesses and logs."""

import secrets
import subprocess
from collections.abc import Callable
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import render_start
from app.services.ops_auth import InvalidUsernameError, WeakPasswordError
from app.services.ops_bootstrap import (
    BootstrapConfigurationError,
    BootstrapConflictError,
    BootstrapResult,
)


@pytest.mark.anyio
async def test_bootstrap_is_disabled_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in render_start.BOOTSTRAP_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    assert await render_start.bootstrap_from_environment() is BootstrapResult.DISABLED


@pytest.mark.anyio
@pytest.mark.parametrize("present", render_start.BOOTSTRAP_ENV_VARS)
async def test_partial_configuration_fails_without_opening_database(
    monkeypatch: pytest.MonkeyPatch, present: str
) -> None:
    for name in render_start.BOOTSTRAP_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(present, secrets.token_urlsafe(24))
    monkeypatch.setattr(
        render_start, "get_settings", lambda: pytest.fail("unexpected settings load")
    )
    with pytest.raises(BootstrapConfigurationError):
        await render_start.bootstrap_from_environment()


@pytest.mark.anyio
async def test_configured_bootstrap_uses_the_database_and_disposes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    username, password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    monkeypatch.setenv(render_start.BOOTSTRAP_ENV_VARS[0], username)
    monkeypatch.setenv(render_start.BOOTSTRAP_ENV_VARS[1], password)
    engine = MagicMock()
    engine.dispose = AsyncMock()
    sessions = object()
    monkeypatch.setattr(render_start, "get_settings", lambda: object())
    monkeypatch.setattr(render_start, "create_db_engine", lambda settings: engine)
    monkeypatch.setattr(render_start, "create_session_factory", lambda db: sessions)
    bootstrap = AsyncMock(return_value=BootstrapResult.CREATED)
    monkeypatch.setattr(render_start, "bootstrap_ops_admin", bootstrap)

    assert await render_start.bootstrap_from_environment() is BootstrapResult.CREATED
    bootstrap.assert_awaited_once_with(sessions, username=username, password=password)
    engine.dispose.assert_awaited_once()


def test_migrations_precede_bootstrap_and_secrets_are_removed_from_child_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    credentials = [secrets.token_urlsafe(24), secrets.token_urlsafe(24)]
    for name, value in zip(render_start.BOOTSTRAP_ENV_VARS, credentials, strict=True):
        monkeypatch.setenv(name, value)
    events: list[str] = []

    def migrate(args: list[str], *, check: bool, env: dict[str, str]) -> None:
        assert check and args[-2:] == ["upgrade", "head"]
        assert not set(render_start.BOOTSTRAP_ENV_VARS).intersection(env)
        events.append("migrate")

    async def bootstrap() -> BootstrapResult:
        events.append("bootstrap")
        return BootstrapResult.CREATED

    def execute(*args: object) -> None:
        assert not any(name in render_start.os.environ for name in render_start.BOOTSTRAP_ENV_VARS)
        events.append("exec")

    monkeypatch.setattr(subprocess, "run", migrate)
    monkeypatch.setattr(render_start, "bootstrap_from_environment", bootstrap)
    monkeypatch.setattr(render_start.os, "execv", execute)
    assert render_start.main() == 0
    assert events == ["migrate", "bootstrap", "exec"]
    output = capsys.readouterr()
    assert all(value not in output.out + output.err for value in credentials)


@pytest.mark.parametrize(
    "error_type",
    [
        BootstrapConfigurationError,
        BootstrapConflictError,
        InvalidUsernameError,
        WeakPasswordError,
        RuntimeError,
    ],
)
def test_bootstrap_failures_do_not_log_credentials_or_start_api(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error_type: Callable[..., Exception],
) -> None:
    sensitive = secrets.token_urlsafe(24)

    async def fail() -> BootstrapResult:
        raise error_type(sensitive)

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(render_start, "bootstrap_from_environment", fail)
    monkeypatch.setattr(render_start.os, "execv", lambda *args: pytest.fail("unexpected exec"))
    assert render_start.main() == 1
    output = capsys.readouterr()
    assert sensitive not in output.out + output.err
