"""Request-scoped dependencies.

Shared clients live on app.state (created once in the lifespan); these
functions hand them to routes. Tests swap them via app.dependency_overrides.
"""

from datetime import timedelta
from functools import partial
from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.core.database import ping_database
from app.core.redis_client import ping_redis
from app.services.health import HealthService
from app.services.login_throttle import LoginThrottle
from app.services.ops_auth import OpsAuthService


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


def get_ops_auth_service(request: Request) -> OpsAuthService:
    state = request.app.state
    settings: Settings = state.settings
    throttle = LoginThrottle(
        state.redis,
        max_failures=settings.login_max_failures,
        lockout=timedelta(minutes=settings.login_lockout_minutes),
    )
    return OpsAuthService(
        state.db_sessions,
        throttle=throttle,
        session_ttl=timedelta(hours=settings.ops_session_ttl_hours),
        hash_limiter=state.password_hash_limiter,
    )


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
OpsAuthServiceDep = Annotated[OpsAuthService, Depends(get_ops_auth_service)]
