"""One way to build a ConversationService, for the API (chat messages) and the
worker (recovery), so both handle customer messages with the same settings."""

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import UnderstandingAgent
from app.core.config import Settings
from app.integrations.llm import LlmClient
from app.integrations.tms.client import TmsClient
from app.services.conversation import ConversationService
from app.services.eval_tenants import TenantClients
from app.services.tms_writes import TmsWriteService


def build_conversation_service(
    settings: Settings,
    *,
    sessions: async_sessionmaker[AsyncSession],
    lock_engine: AsyncEngine,
    tms: TmsClient,
    llm: LlmClient | None,
    tenants: TenantClients | None = None,
) -> ConversationService:
    """`llm` None: the agent decides on its rules alone (no GEMINI_API_KEY).

    `tenants`: evaluator tenants' clients (Phase 15). Without them an evaluator case's
    TMS calls wait (writes stay pending), never use the feed's key.
    """
    return ConversationService(
        sessions,
        agent=UnderstandingAgent(llm),
        tms=tms,
        writes=TmsWriteService(sessions, tms, lock_engine=lock_engine, tenants=tenants),
        lock_engine=lock_engine,
        ops_contact=settings.ops_contact,
        llm_call_limit=settings.llm_max_calls_per_conversation,
        tenants=tenants,
    )
