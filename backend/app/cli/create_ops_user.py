"""Create an ops user for the dashboard. There are no default accounts.

    uv run python -m app.cli.create_ops_user --username asha --role desk
    uv run python -m app.cli.create_ops_user --username ravi --role ops_head --password-stdin

Without --password-stdin it prompts twice and echoes nothing. Never pass a password
as an argument: it would land in the shell history and the process list.
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable
from typing import TextIO

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory
from app.models.enums import OpsRole
from app.services.ops_auth import (
    InvalidUsernameError,
    UsernameTakenError,
    WeakPasswordError,
    create_ops_user,
    normalize_username,
)


class PasswordMismatchError(ValueError):
    pass


def read_password(
    *,
    from_stdin: bool,
    stdin: TextIO | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
) -> str:
    if from_stdin:
        return (stdin or sys.stdin).readline().rstrip("\r\n")
    password = prompt("Password: ")
    if prompt("Password again: ") != password:
        raise PasswordMismatchError("the two passwords differ")
    return password


async def _create(username: str, password: str, role: OpsRole) -> None:
    engine = create_db_engine(get_settings())
    try:
        await create_ops_user(
            create_session_factory(engine), username=username, password=password, role=role
        )
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create an ops user for the dashboard.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", required=True, choices=[role.value for role in OpsRole])
    parser.add_argument(
        "--password-stdin", action="store_true", help="read the password from one stdin line"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    role = OpsRole(args.role)
    try:
        password = read_password(from_stdin=args.password_stdin)
        asyncio.run(_create(args.username, password, role))
    except (
        PasswordMismatchError,
        InvalidUsernameError,
        WeakPasswordError,
        UsernameTakenError,
    ) as error:
        # These messages never quote the password.
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"created ops user {normalize_username(args.username)} ({role.value})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
