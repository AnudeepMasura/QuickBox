"""Alembic environment.

Three ways in:
- CLI (`alembic upgrade head`): connects with DATABASE_URL from the app's Settings.
- Tests: pass an open connection in `config.attributes["connection"]`; its
  search_path points at a throwaway schema.
- Offline (`alembic upgrade head --sql`): renders PostgreSQL DDL, no connection.
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from app.core.config import get_settings
from app.core.database import create_db_engine
from app.models import Base

config = context.config
target_metadata = Base.metadata
shared_connection: Connection | None = config.attributes.get("connection")

# CLI only: configuring logging from a test would override pytest's handlers.
if shared_connection is None and config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations_offline() -> None:
    # The dialect alone decides the SQL text, so no URL (and no password) is needed.
    context.configure(
        dialect_name="postgresql", target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_db_engine(get_settings())
    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    if shared_connection is not None:
        do_run_migrations(shared_connection)
    else:
        asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
