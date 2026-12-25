"""Switch an ops user off or on, or give them a new password.

    uv run python -m app.cli.manage_ops_user deactivate --username asha
    uv run python -m app.cli.manage_ops_user activate --username asha
    uv run python -m app.cli.manage_ops_user reset-password --username asha [--password-stdin]

Switching off and a new password both end every session at once. Without
--password-stdin the new password is prompted twice and echoes nothing. Never
pass a password as an argument: it would land in the shell history.
"""

import argparse
import asyncio
import sys

from app.cli.create_ops_user import PasswordMismatchError, read_password
from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory
from app.services.ops_auth import (
    UnknownOpsUserError,
    WeakPasswordError,
    normalize_username,
    reset_ops_user_password,
    set_ops_user_active,
)

_DONE = {
    "deactivate": "switched off {username}: every session has ended",
    "activate": "switched on {username}",
    "reset-password": "new password set for {username}: every session has ended",
}


async def _set_active(username: str, active: bool) -> None:
    engine = create_db_engine(get_settings())
    try:
        await set_ops_user_active(create_session_factory(engine), username=username, active=active)
    finally:
        await engine.dispose()


async def _reset_password(username: str, password: str) -> None:
    engine = create_db_engine(get_settings())
    try:
        await reset_ops_user_password(
            create_session_factory(engine), username=username, password=password
        )
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage an existing ops user.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("deactivate", "activate"):
        commands.add_parser(name).add_argument("--username", required=True)
    reset = commands.add_parser("reset-password")
    reset.add_argument("--username", required=True)
    reset.add_argument(
        "--password-stdin", action="store_true", help="read the password from one stdin line"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "reset-password":
            password = read_password(from_stdin=args.password_stdin)
            asyncio.run(_reset_password(args.username, password))
        else:
            asyncio.run(_set_active(args.username, args.command == "activate"))
    except (PasswordMismatchError, WeakPasswordError, UnknownOpsUserError) as error:
        # These messages never quote the password.
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(_DONE[args.command].format(username=normalize_username(args.username)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
