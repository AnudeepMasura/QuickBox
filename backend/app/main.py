"""Application factory.

Run with:  uvicorn app.main:create_app --factory
A factory (instead of a module-level `app`) means importing this module has no
side effects: tests build apps with explicit Settings and never read `.env`.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import anyio
import httpx2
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
from app.integrations.llm.factory import build_llm_client
from app.integrations.tms.client import create_tms_client
from app.services.conversation import ConversationService
from app.services.conversation_factory import build_conversation_service
from app.services.eval_tenants import create_eval_tenants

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
        # Pooled engines (sessions, advisory locks) and one Redis client per process.
        app.state.db_engine = create_db_engine(settings)
        app.state.db_lock_engine = create_lock_engine(settings)
        app.state.db_sessions = create_session_factory(app.state.db_engine)
        app.state.redis = create_redis_client(settings)
        app.state.password_hash_limiter = anyio.CapacityLimiter(PASSWORD_HASH_CONCURRENCY)
        async with AsyncExitStack() as cleanup:
            cleanup.push_async_callback(app.state.db_engine.dispose)
            cleanup.push_async_callback(app.state.db_lock_engine.dispose)
            cleanup.push_async_callback(app.state.redis.aclose)
            app.state.conversations = _conversation_service(app, cleanup)
            yield

    def _conversation_service(app: FastAPI, cleanup: AsyncExitStack) -> ConversationService | None:
        # Answers chat messages right after they arrive (the worker's recover() is
        # the safety net). Without a TMS key it cannot: the API still serves the rest.
        if settings.tms_api_key is None:
            logger.warning("TMS_API_KEY is not set: chat messages are stored but not answered")
            return None
        tms = create_tms_client(settings, app.state.redis)
        cleanup.push_async_callback(tms.aclose)
        # Evaluator cases (Phase 15) read and write with their tenant's own key.
        app.state.eval_tenants = create_eval_tenants(
            settings, app.state.redis, app.state.db_sessions
        )
        cleanup.push_async_callback(app.state.eval_tenants.aclose)
        llm_http = httpx2.AsyncClient()  # GeminiClient sets its own per-call timeout
        cleanup.push_async_callback(llm_http.aclose)
        return build_conversation_service(
            settings,
            sessions=app.state.db_sessions,
            lock_engine=app.state.db_lock_engine,
            tms=tms,
            llm=build_llm_client(settings, http=llm_http),
            tenants=app.state.eval_tenants,
        )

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
