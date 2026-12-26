"""EvalTenants (Phase 15): an evaluator's TMS key, stored sealed, used for its cases only."""

import uuid

import httpx2
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.integrations.tms.errors import TmsConfigurationError
from app.models import EvalTenant
from app.services.eval_tenants import EvalTenants
from tests import tms_payloads as fake
from tests.tenant_fakes import TENANT_SECRET, eval_tenants, new_tenant_key
from tests.tms_fakes import FakeTms, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]


def tenants_for(
    sessions: Sessions,
    redis: Redis,
    settings: Settings,
    tms: FakeTms,
    *,
    secret: SecretStr = TENANT_SECRET,
) -> EvalTenants:
    return eval_tenants(sessions, redis, settings, httpx2.MockTransport(tms), secret=secret)


async def test_a_registered_key_is_stored_only_sealed(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    key = new_tenant_key()
    tenants = tenants_for(db_sessions, redis, live_settings, FakeTms())

    tenant_id = await tenants.register(key)

    async with db_sessions() as session:
        row = (
            await session.execute(
                text("SELECT key_fingerprint, key_ciphertext FROM eval_tenants WHERE id = :id"),
                {"id": tenant_id},
            )
        ).one()
    raw = key.get_secret_value().encode()
    assert raw not in bytes(row.key_ciphertext)
    assert key.get_secret_value() not in row.key_fingerprint


async def test_a_key_is_known_only_once_registered(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    key = new_tenant_key()
    tenants = tenants_for(db_sessions, redis, live_settings, FakeTms())
    assert await tenants.known(key) is None

    tenant_id = await tenants.register(key)

    assert await tenants.known(key) == tenant_id
    assert await tenants.known(new_tenant_key()) is None


async def test_the_same_key_is_the_same_tenant(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    key = new_tenant_key()
    tenants = tenants_for(db_sessions, redis, live_settings, FakeTms())

    first = await tenants.register(key)
    again = await tenants.register(SecretStr(key.get_secret_value()))

    assert first == again
    assert first != await tenants.register(new_tenant_key())


async def test_a_tenants_client_sends_that_tenants_key(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    key, other = new_tenant_key(), new_tenant_key()
    tms = FakeTms(ok(fake.shipment()), ok(fake.shipment()))
    tenants = tenants_for(db_sessions, redis, live_settings, tms)
    tenant_id, other_id = await tenants.register(key), await tenants.register(other)

    await (await tenants.client_for(tenant_id)).get_shipment(fake.SYNTHETIC_AWB)
    await (await tenants.client_for(other_id)).get_shipment(fake.SYNTHETIC_AWB)

    assert [r.headers["Authorization"] for r in tms.requests] == [
        f"Bearer {key.get_secret_value()}",
        f"Bearer {other.get_secret_value()}",
    ]


async def test_an_unknown_tenant_has_no_client(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    tenants = tenants_for(db_sessions, redis, live_settings, FakeTms())

    with pytest.raises(TmsConfigurationError):
        await tenants.client_for(uuid.uuid4())


async def test_a_key_sealed_under_another_secret_has_no_client(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    # SECRET_KEY rotated: the stored key cannot be read, so nothing is sent (fail closed).
    tenant_id = await tenants_for(db_sessions, redis, live_settings, FakeTms()).register(
        new_tenant_key()
    )
    rotated = tenants_for(
        db_sessions, redis, live_settings, FakeTms(), secret=SecretStr("another-secret-" + "0" * 32)
    )

    with pytest.raises(TmsConfigurationError):
        await rotated.client_for(tenant_id)


async def test_the_key_never_reaches_the_tenants_repr(
    db_sessions: Sessions, redis: Redis, live_settings: Settings
) -> None:
    key = new_tenant_key()
    tenants = tenants_for(db_sessions, redis, live_settings, FakeTms())
    tenant_id = await tenants.register(key)

    async with db_sessions() as session:
        row = await session.scalar(select(EvalTenant).where(EvalTenant.id == tenant_id))
    assert key.get_secret_value() not in repr(row)
    assert key.get_secret_value() not in repr(tenants)
