"""PostgreSQL engine factory and connectivity probe.

Schema: ORM models in app/models, migrations in backend/migrations (Alembic).
Transactions belong to the caller's unit of work: repositories never commit.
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
