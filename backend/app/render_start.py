import asyncio
import os
import subprocess
import sys

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory
from app.services.ops_auth import InvalidUsernameError, WeakPasswordError
from app.services.ops_bootstrap import (
    BootstrapConfigurationError,
    BootstrapConflictError,
    BootstrapResult,
    bootstrap_ops_admin,
)

BOOTSTRAP_ENV_VARS = ("BOOTSTRAP_OPS_ADMIN_USERNAME", "BOOTSTRAP_OPS_ADMIN_PASSWORD")


async def bootstrap_from_environment() -> BootstrapResult:
    username, password = (os.environ.get(name) for name in BOOTSTRAP_ENV_VARS)
    if not username and not password:
        return BootstrapResult.DISABLED
    if not username or not password:
        raise BootstrapConfigurationError()
    engine = create_db_engine(get_settings())
    try:
        return await bootstrap_ops_admin(
            create_session_factory(engine), username=username, password=password
        )
    finally:
        await engine.dispose()


def main() -> int:
    # Migrations do not need the bootstrap credentials.
    migration_env = {
        key: value for key, value in os.environ.items() if key not in BOOTSTRAP_ENV_VARS
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env=migration_env,
    )

    try:
        result = asyncio.run(bootstrap_from_environment())
    except BootstrapConfigurationError:
        print("Ops admin bootstrap requires both environment variables.", file=sys.stderr)
        return 1
    except (InvalidUsernameError, WeakPasswordError):
        print("Ops admin bootstrap credentials failed validation.", file=sys.stderr)
        return 1
    except BootstrapConflictError:
        print("Ops admin bootstrap username is already in use.", file=sys.stderr)
        return 1
    except Exception:
        # Driver errors can contain bound values. Never print the exception.
        print(
            "Ops admin bootstrap failed. Check database availability and configuration.",
            file=sys.stderr,
        )
        return 1

    print(f"Ops admin bootstrap: {result.value}.")
    # Render retains its configured secrets until the operator removes them.
    # Do not pass them to the API process or its children.
    for name in BOOTSTRAP_ENV_VARS:
        os.environ.pop(name, None)
    os.execv(  # noqa: S606 -- replace the startup process with the API
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:create_app",
            "--factory",
            "--host",
            "0.0.0.0",  # noqa: S104 -- Render routes traffic to this listener
            "--port",
            os.environ.get("PORT", "10000"),
            "--no-access-log",
        ],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
