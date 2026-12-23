"""Talks to the real PostgreSQL and Redis named in `.env` / the environment.

Run:   uv run pytest -m integration
Skip:  uv run pytest -m "not integration"
"""

from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import create_db_engine, ping_database
from app.core.redis_client import create_redis_client, ping_redis
from app.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def live_settings() -> Settings:
    try:
        return Settings()
    except ValidationError:
        pytest.skip("DATABASE_URL / REDIS_URL not configured; see README 'Native development'")


@pytest.fixture
async def engine(live_settings: Settings) -> AsyncIterator[AsyncEngine]:
    db_engine = create_db_engine(live_settings)
    yield db_engine
    await db_engine.dispose()


@pytest.fixture
async def redis(live_settings: Settings) -> AsyncIterator[Redis]:
    client = create_redis_client(live_settings)
    yield client
    await client.aclose()


@pytest.mark.anyio
async def test_postgres_accepts_queries(engine: AsyncEngine) -> None:
    await ping_database(engine)


@pytest.mark.anyio
async def test_redis_answers_ping(redis: Redis) -> None:
    await ping_redis(redis)


def test_readiness_endpoint_reports_ok_against_live_services(live_settings: Settings) -> None:
    with TestClient(create_app(live_settings)) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["status"] == "ok"
    assert {name: check["status"] for name, check in body["checks"].items()} == {
        "database": "ok",
        "redis": "ok",
    }
