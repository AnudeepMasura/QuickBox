"""Data access for the opt-out (suppression) list."""

import uuid

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Suppression


class SuppressionRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, phone_hash: str, *, source_case_id: uuid.UUID | None = None) -> bool:
        """Suppress a customer. Returns False if they were already suppressed."""
        statement = (
            insert(Suppression)
            .values(phone_hash=phone_hash, source_case_id=source_case_id)
            .on_conflict_do_nothing(index_elements=[Suppression.phone_hash])
            .returning(Suppression.id)
        )
        inserted_id = (await self._session.execute(statement)).scalar_one_or_none()
        return inserted_id is not None

    async def is_suppressed(self, phone_hash: str) -> bool:
        statement = select(exists().where(Suppression.phone_hash == phone_hash))
        return bool(await self._session.scalar(statement))
