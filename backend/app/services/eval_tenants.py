"""Evaluator tenants (Phase 15, docs/13-evaluator-api.md): whose TMS key a case's calls use.

The evaluator starts a conversation with a TMS sandbox key of their own. Every later
read and write of that conversation's case must use the same key, yet their later
messages carry none: the key is stored sealed (app/security/tenant_keys.py) and opened
for each client. A case without a tenant uses the feed's key (TMS_API_KEY); an
evaluation case never does (`client_for_case`).
"""

import uuid
from typing import Protocol

from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.integrations.tms.client import TmsClient, TmsTenantPool, create_tms_tenant_pool
from app.integrations.tms.errors import TmsConfigurationError
from app.repositories.eval_tenants import EvalTenantRepository
from app.security.tenant_keys import TenantKeyCipher, UnreadableTenantKeyError


class TenantClients(Protocol):
    async def client_for(self, tenant_id: uuid.UUID) -> TmsClient: ...


class EvalTenants:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        pool: TmsTenantPool,
        cipher: TenantKeyCipher,
    ) -> None:
        self._sessions = sessions
        self._pool = pool
        self._cipher = cipher

    def __repr__(self) -> str:
        return "EvalTenants(<sealed keys>)"

    def client_with(self, api_key: SecretStr) -> TmsClient:
        """A client for a key not registered yet: check it works before storing it."""
        return self._pool.client(api_key)

    async def known(self, api_key: SecretStr) -> uuid.UUID | None:
        """The tenant of a key the TMS accepted before, or None for a key never registered."""
        async with self._sessions() as session:
            return await EvalTenantRepository(session).find(self._cipher.fingerprint(api_key))

    async def register(self, api_key: SecretStr) -> uuid.UUID:
        async with self._sessions.begin() as session:
            return await EvalTenantRepository(session).add_if_new(
                fingerprint=self._cipher.fingerprint(api_key),
                sealed_key=self._cipher.seal(api_key),
            )

    async def client_for(self, tenant_id: uuid.UUID) -> TmsClient:
        """Raises TmsConfigurationError (retryable once fixed) if the key cannot be read."""
        async with self._sessions() as session:
            sealed = await EvalTenantRepository(session).sealed_key(tenant_id)
        if sealed is None:
            raise TmsConfigurationError("no TMS key stored for this evaluator tenant")
        try:
            api_key = self._cipher.open(sealed)
        except UnreadableTenantKeyError:
            # SECRET_KEY changed since: never fall back to another key.
            raise TmsConfigurationError("the evaluator tenant's TMS key cannot be read") from None
        return self._pool.client(api_key)

    async def aclose(self) -> None:
        await self._pool.aclose()


def create_eval_tenants(
    settings: Settings, redis: Redis, sessions: async_sessionmaker[AsyncSession]
) -> EvalTenants:
    """For the API and the worker alike: any process may handle an evaluator's case."""
    return EvalTenants(
        sessions,
        pool=create_tms_tenant_pool(settings, redis),
        cipher=TenantKeyCipher(settings.secret_key),
    )


async def client_for_case(
    default: TmsClient,
    tenants: TenantClients | None,
    *,
    is_evaluation: bool,
    eval_tenant_id: uuid.UUID | None,
) -> TmsClient:
    """The client for a case's TMS calls.

    A feed case uses the feed's key. An evaluation case uses its tenant's key, and
    nothing else: without a tenant (Phase 10's cases) or without tenant clients, it
    raises TmsConfigurationError and nothing is sent.
    """
    if not is_evaluation:
        return default
    if eval_tenant_id is None or tenants is None:
        raise TmsConfigurationError("no TMS key for this evaluation case")
    return await tenants.client_for(eval_tenant_id)
