"""Request-scoped dependencies.

Shared clients live on app.state (created once in the lifespan); these
functions hand them to routes. Tests swap them via app.dependency_overrides.
"""

from functools import partial
from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.core.database import ping_database
from app.core.redis_client import ping_redis
from app.services.health import HealthService


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_health_service(request: Request) -> HealthService:
    state = request.app.state
    return HealthService(
        {
            "database": partial(ping_database, state.db_engine),
            "redis": partial(ping_redis, state.redis),
        }
    )


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
