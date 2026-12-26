"""Data access for evaluator tenants (Phase 15)."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EvalTenant


class EvalTenantRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_if_new(self, *, fingerprint: str, sealed_key: bytes) -> uuid.UUID:
        """The tenant of this key fingerprint, stored now if it is new.

        ON CONFLICT: two first messages with one key at the same moment make one tenant.
        A known key keeps its stored ciphertext: both open to the same key.
        """
        statement = (
            insert(EvalTenant)
            .values(key_fingerprint=fingerprint, key_ciphertext=sealed_key)
            .on_conflict_do_nothing(index_elements=[EvalTenant.key_fingerprint])
            .returning(EvalTenant.id)
        )
        created = (await self._session.execute(statement)).scalar_one_or_none()
        if created is not None:
            return created
        existing = select(EvalTenant.id).where(EvalTenant.key_fingerprint == fingerprint)
        return (await self._session.execute(existing)).scalar_one()

    async def find(self, fingerprint: str) -> uuid.UUID | None:
        query = select(EvalTenant.id).where(EvalTenant.key_fingerprint == fingerprint)
        return (await self._session.execute(query)).scalar_one_or_none()

    async def sealed_key(self, tenant_id: uuid.UUID) -> bytes | None:
        query = select(EvalTenant.key_ciphertext).where(EvalTenant.id == tenant_id)
        return (await self._session.execute(query)).scalar_one_or_none()
