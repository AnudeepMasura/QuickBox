"""PostgreSQL engine factory and connectivity probe.

Phase 0 only needs a connectivity check; sessions, models and migrations
(and the tenant-scoped transaction helper) arrive in Phase 2.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings

# asyncpg's default connect timeout is 60s; a health probe must give up sooner.
DB_CONNECT_TIMEOUT_SECONDS = 5


def create_db_engine(settings: Settings) -> AsyncEngine:
    # Creating the engine does not open a connection; it connects lazily.
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"timeout": DB_CONNECT_TIMEOUT_SECONDS},
    )


async def ping_database(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
