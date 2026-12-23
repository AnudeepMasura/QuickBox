"""Application factory.

Run with:  uvicorn app.main:create_app --factory
A factory (instead of a module-level `app`) means importing this module has no
side effects: tests build apps with explicit Settings and never read `.env`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import health
from app.api.v1.router import api_v1_router
from app.core.config import DEPLOYED_ENVIRONMENTS, Settings, get_settings
from app.core.database import create_db_engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.core.redis_client import create_redis_client

API_V1_PREFIX = "/api/v1"
CORS_ALLOWED_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
CORS_ALLOWED_HEADERS = ["Content-Type", "Authorization", REQUEST_ID_HEADER]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_logs=settings.app_env in DEPLOYED_ENVIRONMENTS)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One pooled engine and one Redis client per process, shared by requests.
        app.state.db_engine = create_db_engine(settings)
        app.state.redis = create_redis_client(settings)
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await app.state.db_engine.dispose()

    # Interactive docs reveal the full API surface; keep them off in production.
    docs_enabled = not settings.is_production
    app = FastAPI(
        title="RescueFlow AI API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings

    # add_middleware wraps outward: the last one added runs first. Request
    # context is outermost so CORS preflights also get an id and a log line.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=CORS_ALLOWED_METHODS,
        allow_headers=CORS_ALLOWED_HEADERS,
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(api_v1_router, prefix=API_V1_PREFIX)
    return app
