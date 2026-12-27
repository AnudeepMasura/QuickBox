"""Shared TMS, LLM and evaluator clients for API and worker lifetimes."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx2
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.integrations.llm import LlmClient
from app.integrations.llm.factory import build_llm_client
from app.integrations.tms.client import TmsClient, create_tms_client
from app.services.eval_tenants import EvalTenants, create_eval_tenants


@dataclass(frozen=True, repr=False)
class RuntimeClients:
    tms: TmsClient
    llm: LlmClient | None
    tenants: EvalTenants


@asynccontextmanager
async def open_runtime_clients(
    settings: Settings, redis: Redis, sessions: async_sessionmaker[AsyncSession]
) -> AsyncIterator[RuntimeClients]:
    async with AsyncExitStack() as cleanup:
        tms = create_tms_client(settings, redis)
        cleanup.push_async_callback(tms.aclose)
        tenants = create_eval_tenants(settings, redis, sessions)
        cleanup.push_async_callback(tenants.aclose)
        http = httpx2.AsyncClient()
        cleanup.push_async_callback(http.aclose)
        llm = build_llm_client(settings, http=http)
        yield RuntimeClients(tms=tms, llm=llm, tenants=tenants)
