"""Request-scoped dependencies.

Shared clients live on app.state (created once in the lifespan); these
functions hand them to routes. Tests swap them via app.dependency_overrides.
"""

from datetime import timedelta
from functools import partial
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings
from app.core.database import ping_database
from app.core.redis_client import ping_redis
from app.security.chat_links import ChatLinkSigner
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.customer_chat import CustomerChatService
from app.services.desk import DeskService
from app.services.evaluator import EvaluatorService
from app.services.health import HealthService
from app.services.login_throttle import LoginThrottle
from app.services.ndr_ingestion import NdrIngestionService
from app.services.ops_auth import OpsAuthService
from app.services.ops_metrics import LlmPrices, OpsMetricsService
from app.services.outreach import OutreachService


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


def get_customer_chat_service(request: Request) -> CustomerChatService:
    state = request.app.state
    settings: Settings = state.settings
    return CustomerChatService(
        state.db_sessions,
        links=ChatLinkSigner(settings.secret_key),
        link_ttl=timedelta(days=settings.chat_link_ttl_days),
        rate_limit=ChatRateLimit(state.redis, max_messages=settings.chat_max_messages_per_minute),
    )


def get_desk_service(request: Request) -> DeskService:
    state = request.app.state
    settings: Settings = state.settings
    return DeskService(
        state.db_sessions,
        lock_engine=state.db_lock_engine,
        links=ChatLinkSigner(settings.secret_key),
        frontend_url=str(settings.frontend_url),
        link_ttl=timedelta(days=settings.chat_link_ttl_days),
    )


def get_ops_metrics_service(request: Request) -> OpsMetricsService:
    state = request.app.state
    return OpsMetricsService(state.db_sessions, prices=LlmPrices.from_settings(state.settings))


def get_conversation_service(request: Request) -> ConversationService | None:
    """None when this process has no TMS key: messages then wait for the worker."""
    conversations: ConversationService | None = request.app.state.conversations
    return conversations


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
OpsAuthServiceDep = Annotated[OpsAuthService, Depends(get_ops_auth_service)]
CustomerChatServiceDep = Annotated[CustomerChatService, Depends(get_customer_chat_service)]
ConversationServiceDep = Annotated[ConversationService | None, Depends(get_conversation_service)]
DeskServiceDep = Annotated[DeskService, Depends(get_desk_service)]
OpsMetricsServiceDep = Annotated[OpsMetricsService, Depends(get_ops_metrics_service)]


def get_evaluator_service(
    request: Request, chat: CustomerChatServiceDep, conversations: ConversationServiceDep
) -> EvaluatorService:
    if conversations is None:
        # Settings refuse the evaluator routes without TMS_API_KEY: this keeps the type honest.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Messages cannot be answered: TMS_API_KEY is not set",
        )
    state = request.app.state
    settings: Settings = state.settings
    return EvaluatorService(
        state.db_sessions,
        ingestion=NdrIngestionService(state.db_sessions, pii_hash_key=settings.pii_hash_key),
        outreach=OutreachService(state.db_sessions),
        chat=chat,
        conversations=conversations,
    )


EvaluatorServiceDep = Annotated[EvaluatorService, Depends(get_evaluator_service)]
