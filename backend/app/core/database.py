"""PostgreSQL engine factory, connectivity probe and error helpers.

Schema: ORM models in app/models, migrations in backend/migrations (Alembic).
Transactions belong to the caller's unit of work: repositories never commit.
"""

from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

# asyncpg's default connect timeout is 60s; a health probe must give up sooner.
DB_CONNECT_TIMEOUT_SECONDS = 5

# Shared with the integration-test engines, so tests run with production behaviour.
ENGINE_OPTIONS: Final[dict[str, Any]] = {
    "pool_pre_ping": True,
    # Bound values are customer data (names, chat text, address payloads). Without
    # this, SQLAlchemy appends "[parameters: (...)]" to every error and SQL log line.
    "hide_parameters": True,
}


def create_db_engine(settings: Settings) -> AsyncEngine:
    # Creating the engine does not open a connection; it connects lazily.
    return create_async_engine(
        settings.database_url.get_secret_value(),
        connect_args={"timeout": DB_CONNECT_TIMEOUT_SECONDS},
        **ENGINE_OPTIONS,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: async code cannot lazy-load, so attributes must stay
    # readable after a commit (the services read ids and fields afterwards).
    return async_sessionmaker(engine, expire_on_commit=False)


async def ping_database(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


def violated_constraint(error: DBAPIError) -> str | None:
    """The constraint a database error reports, or None.

    Read from the driver exception's diagnostic field (asyncpg's
    `constraint_name`), never parsed out of message text, which is localisable
    and may quote customer data.
    """
    driver_error: BaseException | None = error.orig
    while driver_error is not None:
        name = getattr(driver_error, "constraint_name", None)
        if name:
            return str(name)
        driver_error = driver_error.__cause__
    return None
