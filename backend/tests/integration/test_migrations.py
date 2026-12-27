"""Alembic migrations: reversible, and in sync with the SQLAlchemy models."""

from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.models import Base
from tests.factories import synthetic_phone_hash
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
    "ops_admin_bootstrap",
    "eval_tenants",
    "case_events",
    "brand_policies",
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


async def test_existing_conversations_get_the_time_of_their_newest_message(
    live_settings: Settings, scratch_schema: str
) -> None:
    # 0004 adds conversations.last_message_at; the desk list sorts on it.
    engine = make_schema_engine(live_settings, scratch_schema)
    try:
        await migrate(engine, "0003")
        async with engine.begin() as connection:
            case_id = (
                await connection.execute(
                    text(_INSERT_CASE), {"phone_hash": synthetic_phone_hash(1)}
                )
            ).scalar_one()
            talked = await connection.execute(text(_INSERT_CONVERSATION), {"case_id": case_id})
            talked_id = talked.scalar_one()
            silent_case = (
                await connection.execute(
                    text(_INSERT_CASE.replace("NDRMIG1", "NDRMIG2")),
                    {"phone_hash": synthetic_phone_hash(2)},
                )
            ).scalar_one()
            silent_id = (
                await connection.execute(text(_INSERT_CONVERSATION), {"case_id": silent_case})
            ).scalar_one()
            for at in (_EARLIER, _NEWEST):
                await connection.execute(
                    text(
                        "INSERT INTO messages (conversation_id, sender, body, created_at) "
                        "VALUES (:id, 'customer', 'hello', :at)"
                    ),
                    {"id": talked_id, "at": at},
                )

        await migrate(engine, "0004")

        async with engine.connect() as connection:
            rows = dict(
                (
                    await connection.execute(
                        text("SELECT id, last_message_at = created_at FROM conversations")
                    )
                ).all()
            )
            newest = (
                await connection.execute(
                    text("SELECT last_message_at FROM conversations WHERE id = :id"),
                    {"id": talked_id},
                )
            ).scalar_one()
        assert newest == _NEWEST
        assert rows[silent_id] is True  # no messages: when it began
    finally:
        await engine.dispose()


_EARLIER = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)
_NEWEST = datetime(2026, 12, 23, 9, 30, tzinfo=UTC)
_INSERT_CASE = (
    "INSERT INTO ndr_cases (tms_ndr_id, awb, brand, reason_code, courier_remark, attempt_no,"
    " attempted_at, payment_mode, cod_amount_inr, city, customer_name, customer_phone_hash)"
    " VALUES ('NDRMIG1', 'AWBMIG1', 'Test Brand', 'ADDRESS_ISSUE', 'remark', 1,"
    " now(), 'COD', 100, 'Pune', 'Test Customer', :phone_hash) RETURNING id"
)
_INSERT_CONVERSATION = "INSERT INTO conversations (case_id) VALUES (:case_id) RETURNING id"
