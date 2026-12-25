"""The CLI that switches ops users off and on and resets their passwords."""

import io
import secrets

import pytest

from app.cli import manage_ops_user as cli
from app.services.ops_auth import UnknownOpsUserError, WeakPasswordError

PASSWORD = secrets.token_urlsafe(18)  # fresh and synthetic every run


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, object]]:
    seen: list[tuple[str, str, object]] = []

    async def fake_active(username: str, active: bool) -> None:
        seen.append(("active", username, active))

    async def fake_password(username: str, password: str) -> None:
        seen.append(("password", username, password))

    monkeypatch.setattr(cli, "_set_active", fake_active)
    monkeypatch.setattr(cli, "_reset_password", fake_password)
    return seen


@pytest.mark.parametrize(("command", "active"), [("deactivate", False), ("activate", True)])
def test_a_user_is_switched_off_or_on(
    calls: list[tuple[str, str, object]],
    capsys: pytest.CaptureFixture[str],
    command: str,
    active: bool,
) -> None:
    assert cli.main([command, "--username", "Desk.Asha"]) == 0

    assert calls == [("active", "Desk.Asha", active)]
    assert "desk.asha" in capsys.readouterr().out


def test_a_new_password_comes_from_stdin_and_is_never_printed(
    calls: list[tuple[str, str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))

    assert cli.main(["reset-password", "--username", "desk.asha", "--password-stdin"]) == 0

    assert calls == [("password", "desk.asha", PASSWORD)]
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        (["deactivate", "--username", "nobody"], UnknownOpsUserError("no ops user is called x")),
        (
            ["reset-password", "--username", "desk.asha", "--password-stdin"],
            WeakPasswordError("the password needs at least 12 characters"),
        ),
    ],
)
def test_a_refusal_exits_with_1_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    error: Exception,
) -> None:
    async def refuse(*_args: object) -> None:
        raise error

    monkeypatch.setattr(cli, "_set_active", refuse)
    monkeypatch.setattr(cli, "_reset_password", refuse)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))

    assert cli.main(argv) == 1

    out = capsys.readouterr()
    assert f"error: {error}" in out.err
    assert PASSWORD not in out.out + out.err


def test_a_password_is_never_an_argument() -> None:
    with pytest.raises(SystemExit):
        cli.main(["reset-password", "--username", "desk.asha", "--password", PASSWORD])
