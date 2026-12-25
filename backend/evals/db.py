"""A throwaway, migrated schema for one harness run (rf_eval_<hex>), always dropped.

Same steps as tests/integration/conftest.py (create, migrate to head, drop), so a
replay never reads or writes the development tables in `public`.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import Settings
from app.core.database import DB_CONNECT_TIMEOUT_SECONDS, ENGINE_OPTIONS

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
SCHEMA_PREFIX = "rf_eval_"
_SCHEMA_SUFFIX_LENGTH = 12


def _engine(settings: Settings, schema: str | None = None) -> AsyncEngine:
    """The app's engine options (bound parameters hidden from errors).

    The run's engine (`schema` given) keeps a pool: a replay opens thousands of
    sessions, and with a new connection for each the 300-conversation run took
    7 minutes instead of under one. The admin engine only creates and drops the
    schema, so it holds no pool at all.
    """
    connect_args: dict[str, Any] = {"timeout": DB_CONNECT_TIMEOUT_SECONDS}
    pool: dict[str, Any] = {"poolclass": NullPool}
    if schema:
        connect_args["server_settings"] = {"search_path": schema}
        pool = {}
    return create_async_engine(
        settings.database_url.get_secret_value(),
        connect_args=connect_args,
        **pool,
        **ENGINE_OPTIONS,
    )


def _upgrade(connection: Connection) -> None:
    config = Config(ALEMBIC_INI)
    # env.py uses this connection (and its search_path) instead of DATABASE_URL.
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


@asynccontextmanager
async def eval_schema(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """An engine on a fresh schema at the latest migration; the schema goes afterwards."""
    schema = f"{SCHEMA_PREFIX}{uuid.uuid4().hex[:_SCHEMA_SUFFIX_LENGTH]}"
    admin = _engine(settings)
    try:
        async with admin.begin() as connection:
            await connection.execute(CreateSchema(schema))
        try:
            engine = _engine(settings, schema)
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(_upgrade)
                yield engine
            finally:
                await engine.dispose()
        finally:
            async with admin.begin() as connection:
                await connection.execute(DropSchema(schema, cascade=True))
    finally:
        await admin.dispose()
