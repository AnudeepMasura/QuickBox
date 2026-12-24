"""Alembic migrations: reversible, and in sync with the SQLAlchemy models."""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.models import Base
from tests.integration.conftest import make_schema_engine, migrate

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

DOMAIN_TABLES = {
    "ndr_cases",
    "conversations",
    "messages",
    "tms_actions",
    "suppressions",
    "ops_users",
    "ops_sessions",
}
ALEMBIC_VERSION_TABLE = "alembic_version"


async def _table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        names = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
    return set(names)


async def test_upgrade_and_downgrade_round_trip(
    live_settings: Settings, scratch_schema: str
) -> None:
    engine = make_schema_engine(live_settings, scratch_schema)
    try:
        await migrate(engine, "head")
        assert await _table_names(engine) == DOMAIN_TABLES | {ALEMBIC_VERSION_TABLE}

        await migrate(engine, "base", downgrade=True)
        assert await _table_names(engine) == {ALEMBIC_VERSION_TABLE}

        # A downgrade must leave the schema clean enough to upgrade again.
        await migrate(engine, "head")
        assert await _table_names(engine) == DOMAIN_TABLES | {ALEMBIC_VERSION_TABLE}
    finally:
        await engine.dispose()


def _model_vs_database_diff(connection: Connection) -> list[object]:
    return list(compare_metadata(MigrationContext.configure(connection), Base.metadata))


async def test_models_match_the_migrated_schema(db_engine: AsyncEngine) -> None:
    # Fails when a model changes without a migration (or vice versa).
    async with db_engine.connect() as connection:
        diff = await connection.run_sync(_model_vs_database_diff)

    assert diff == []
