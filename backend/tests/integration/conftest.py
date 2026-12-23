"""Fixtures for tests against the real PostgreSQL / Redis named in `.env`.

Isolation: each pytest run migrates a throwaway schema (`rf_test_<random>`) and
drops it afterwards, so the development tables in `public` are never touched.
Each test then runs inside one transaction that is rolled back at the end.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import Settings
from app.core.database import DB_CONNECT_TIMEOUT_SECONDS, ENGINE_OPTIONS
from app.core.redis_client import create_redis_client

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


@pytest.fixture(scope="session")
def live_settings() -> Settings:
    try:
        return Settings()
    except ValidationError:
        pytest.skip("DATABASE_URL / REDIS_URL not configured; see README 'Native development'")


def make_schema_engine(settings: Settings, schema: str | None = None) -> AsyncEngine:
    # Same options as the app's engine (e.g. hidden bound parameters), plus
    # NullPool so no connection outlives the test that opened it.
    connect_args: dict[str, Any] = {"timeout": DB_CONNECT_TIMEOUT_SECONDS}
    if schema:
        connect_args["server_settings"] = {"search_path": schema}
    return create_async_engine(
        settings.database_url.get_secret_value(),
        poolclass=NullPool,
        connect_args=connect_args,
        **ENGINE_OPTIONS,
    )


def _run_alembic(connection: Connection, revision: str, downgrade: bool) -> None:
    config = Config(ALEMBIC_INI)
    # env.py uses this connection (and its search_path) instead of DATABASE_URL.
    config.attributes["connection"] = connection
    if downgrade:
        command.downgrade(config, revision)
    else:
        command.upgrade(config, revision)


async def migrate(engine: AsyncEngine, revision: str, *, downgrade: bool = False) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(_run_alembic, revision, downgrade)


async def create_schema(settings: Settings) -> str:
    schema = f"rf_test_{uuid.uuid4().hex[:12]}"
    engine = make_schema_engine(settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
    finally:
        await engine.dispose()
    return schema


async def drop_schema(settings: Settings, schema: str) -> None:
    engine = make_schema_engine(settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
async def migrated_schema(live_settings: Settings) -> AsyncIterator[str]:
    schema = await create_schema(live_settings)
    try:
        engine = make_schema_engine(live_settings, schema)
        try:
            await migrate(engine, "head")
        finally:
            await engine.dispose()
        yield schema
    finally:
        await drop_schema(live_settings, schema)


@pytest.fixture
async def scratch_schema(live_settings: Settings) -> AsyncIterator[str]:
    """An empty schema of its own, for tests that run migrations up and down."""
    schema = await create_schema(live_settings)
    try:
        yield schema
    finally:
        await drop_schema(live_settings, schema)


@pytest.fixture
async def db_engine(live_settings: Settings, migrated_schema: str) -> AsyncIterator[AsyncEngine]:
    engine = make_schema_engine(live_settings, migrated_schema)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    # create_savepoint: code under test may commit() or begin_nested() freely;
    # it only ever touches SAVEPOINTs inside the outer transaction rolled back here.
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def db_sessions(db_engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A session factory for code that runs several transactions of its own.

    Every session joins one outer transaction (commits become SAVEPOINT
    releases), rolled back at the end like db_session. Sessions must be used
    one after another, not concurrently: they share one connection.
    """
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        try:
            yield async_sessionmaker(
                bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
            )
        finally:
            await transaction.rollback()


@pytest.fixture
async def redis(live_settings: Settings) -> AsyncIterator[Redis]:
    client = create_redis_client(live_settings)
    yield client
    await client.aclose()
