"""Application factory.

Run with:  uvicorn app.main:create_app --factory
A factory (instead of a module-level `app`) means importing this module has no
side effects: tests build apps with explicit Settings and never read `.env`.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import evaluator, health
from app.api.v1.router import api_v1_router
from app.core.config import DEPLOYED_ENVIRONMENTS, Settings, get_settings
from app.core.database import create_db_engine, create_lock_engine, create_session_factory
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    REQUEST_ID_HEADER,
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    security_headers,
)
from app.core.redis_client import create_redis_client
from app.services.conversation_factory import build_conversation_service
from app.services.runtime_clients import open_runtime_clients
from app.workers.embedded import embedded_worker
from app.workers.jobs import build_jobs

logger = logging.getLogger(__name__)

API_V1_PREFIX = "/api/v1"
# The evaluator's contract names its paths exactly: /api/eval/..., outside the versioned API.
EVAL_API_PREFIX = "/api"
CORS_ALLOWED_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
CORS_ALLOWED_HEADERS = ["Content-Type", "Authorization", REQUEST_ID_HEADER]
# Each argon2id hash takes 64 MiB: at most this many at once, whatever the traffic.
PASSWORD_HASH_CONCURRENCY = 4
# FastAPI reads a JSON body before any dependency checks a session or a chat link,
# so the cap comes first. Our largest body is a 1000-character message: about 12 KB
# even if every character arrives JSON-escaped as a surrogate pair.
MAX_REQUEST_BODY_BYTES = 16 * 1024


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_logs=settings.app_env in DEPLOYED_ENVIRONMENTS)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.enable_embedded_worker and settings.tms_api_key is None:
            raise RuntimeError("Embedded worker requires TMS_API_KEY")
        # Pooled engines (sessions, advisory locks) and one Redis client per process.
        async with AsyncExitStack() as cleanup:
            app.state.db_engine = create_db_engine(settings)
            cleanup.push_async_callback(app.state.db_engine.dispose)
            app.state.db_lock_engine = create_lock_engine(settings)
            cleanup.push_async_callback(app.state.db_lock_engine.dispose)
            app.state.db_sessions = create_session_factory(app.state.db_engine)
            app.state.redis = create_redis_client(settings)
            cleanup.push_async_callback(app.state.redis.aclose)
            app.state.password_hash_limiter = anyio.CapacityLimiter(PASSWORD_HASH_CONCURRENCY)
            app.state.conversations = None
            if settings.tms_api_key is None:
                logger.warning("TMS_API_KEY is not set: chat messages are stored but not answered")
                yield
                return
            clients = await cleanup.enter_async_context(
                open_runtime_clients(settings, app.state.redis, app.state.db_sessions)
            )
            app.state.eval_tenants = clients.tenants
            app.state.conversations = build_conversation_service(
                settings,
                sessions=app.state.db_sessions,
                lock_engine=app.state.db_lock_engine,
                tms=clients.tms,
                llm=clients.llm,
                tenants=clients.tenants,
            )
            if settings.enable_embedded_worker:
                jobs = build_jobs(
                    settings,
                    sessions=app.state.db_sessions,
                    lock_engine=app.state.db_lock_engine,
                    tms=clients.tms,
                    llm=clients.llm,
                    tenants=clients.tenants,
                )
                async with embedded_worker(jobs, app.state.db_lock_engine):
                    yield
            else:
                yield

    # Interactive docs reveal the full API surface: off wherever it is deployed.
    docs_enabled = settings.app_env not in DEPLOYED_ENVIRONMENTS
    app = FastAPI(
        title="RescueFlow AI API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    # Read by the 500 handler too, which runs outside every middleware.
    app.state.security_headers = security_headers(hsts=settings.app_env in DEPLOYED_ENVIRONMENTS)

    # add_middleware wraps outward: the last one added runs first. Request
    # context is outermost so CORS preflights also get an id and a log line,
    # and the security headers wrap CORS so preflight answers carry them too.
    # Innermost: its 413 is raised inside the app, so the API's error handler answers
    # it in the usual envelope, with CORS, security headers and a request id around it.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=CORS_ALLOWED_METHODS,
        allow_headers=CORS_ALLOWED_HEADERS,
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(SecurityHeadersMiddleware, headers=app.state.security_headers)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(api_v1_router, prefix=API_V1_PREFIX)
    if settings.enable_eval_endpoints:
        # Only while an evaluation runs (docs/13-evaluator-api.md); refused in production.
        app.include_router(evaluator.router, prefix=EVAL_API_PREFIX)
    return app
