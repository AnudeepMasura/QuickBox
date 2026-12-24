"""The CLI that creates ops users: there are no default accounts."""

import io
import secrets

import pytest

from app.cli import create_ops_user as cli
from app.models.enums import OpsRole
from app.services.ops_auth import WeakPasswordError

PASSWORD = secrets.token_urlsafe(18)  # fresh and synthetic every run


def test_the_password_comes_from_stdin_without_its_line_ending() -> None:
    assert cli.read_password(from_stdin=True, stdin=io.StringIO(f"{PASSWORD}\r\n")) == PASSWORD


def test_the_prompt_asks_twice_and_refuses_a_mismatch() -> None:
    answers = iter([PASSWORD, PASSWORD + "x"])

    with pytest.raises(cli.PasswordMismatchError):
        cli.read_password(from_stdin=False, prompt=lambda _: next(answers))


def test_the_prompt_returns_a_password_typed_twice() -> None:
    assert cli.read_password(from_stdin=False, prompt=lambda _: PASSWORD) == PASSWORD


def test_main_creates_the_user_and_never_prints_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    created: list[tuple[str, str, OpsRole]] = []

    async def fake_create(username: str, password: str, role: OpsRole) -> None:
        created.append((username, password, role))

    monkeypatch.setattr(cli, "_create", fake_create)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))

    code = cli.main(["--username", "Desk.Asha", "--role", "ops_head", "--password-stdin"])

    assert code == 0
    assert created == [("Desk.Asha", PASSWORD, OpsRole.OPS_HEAD)]
    out = capsys.readouterr()
    assert "desk.asha" in out.out and "ops_head" in out.out
    assert PASSWORD not in out.out + out.err


def test_main_reports_a_refusal_without_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refuse(username: str, password: str, role: OpsRole) -> None:
        raise WeakPasswordError("the password needs at least 12 characters")

    monkeypatch.setattr(cli, "_create", refuse)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))

    code = cli.main(["--username", "desk.asha", "--role", "desk", "--password-stdin"])

    assert code == 1
    out = capsys.readouterr()
    assert "at least 12 characters" in out.err
    assert PASSWORD not in out.out + out.err


def test_an_unknown_role_is_refused() -> None:
    with pytest.raises(SystemExit):
        cli.main(["--username", "desk.asha", "--role", "admin", "--password-stdin"])
