"""An evaluator's TMS sandbox tenant behind a scripted fake TMS (Phase 15).

Needs the live Redis: each tenant's client takes slots from its key's own limiter bucket.
"""

import uuid

import httpx2
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.integrations.tms.client import create_tms_tenant_pool
from app.security.tenant_keys import TenantKeyCipher
from app.services.eval_tenants import EvalTenants
from tests.tms_fakes import BASE_URL, FakeTms

TENANT_SECRET = SecretStr("unit-test-secret-key-for-tenant-keys-0001")


def new_tenant_key() -> SecretStr:
    # A fresh key per test: its limiter bucket starts empty in the shared Redis.
    return SecretStr(f"sandbox-key-{uuid.uuid4().hex}")


def eval_tenants(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    settings: Settings,
    transport: httpx2.AsyncBaseTransport,
    *,
    secret: SecretStr = TENANT_SECRET,
    max_attempts: int = 3,
) -> EvalTenants:
    pool = create_tms_tenant_pool(
        settings.model_copy(update={"tms_base_url": BASE_URL, "tms_max_attempts": max_attempts}),
        redis,
        transport=transport,
    )
    return EvalTenants(sessions, pool=pool, cipher=TenantKeyCipher(secret))


class FakeTenant:
    """One tenant: its key, its own fake TMS, and the EvalTenants that serves it."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        redis: Redis,
        settings: Settings,
        *,
        max_attempts: int = 3,
    ) -> None:
        self.key = new_tenant_key()
        self.tms = FakeTms()
        self.clients = eval_tenants(
            sessions,
            redis,
            settings,
            httpx2.MockTransport(self.tms),
            max_attempts=max_attempts,
        )

    def authorization(self) -> str:
        return f"Bearer {self.key.get_secret_value()}"
