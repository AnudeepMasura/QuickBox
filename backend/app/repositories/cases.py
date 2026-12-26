"""Data access for NDR cases."""

import uuid

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NdrCase
from app.models.enums import CaseOutcome, CaseStatus
from app.schemas.cases import NewCase


class CaseRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_if_new(self, new_case: NewCase) -> tuple[NdrCase, bool]:
        """Insert the case unless its NDR is already known.

        Returns (case, created). ON CONFLICT DO NOTHING instead of
        "SELECT, then INSERT": two workers ingesting the same NDR at the same
        moment cannot both insert, because the unique index decides.
        """
        statement = (
            insert(NdrCase)
            .values(**new_case.model_dump())
            .on_conflict_do_nothing(index_elements=[NdrCase.tms_ndr_id])
            .returning(NdrCase)
        )
        created = (await self._session.scalars(statement)).one_or_none()
        if created is not None:
            return created, True

        existing = await self._session.execute(
            select(NdrCase).where(NdrCase.tms_ndr_id == new_case.tms_ndr_id)
        )
        return existing.scalar_one(), False

    async def shipment_has_a_feed_case(self, awb: str) -> bool:
        """True if the TMS feed brought in a case for this AWB: a real customer's shipment.

        The evaluator key must never act on one (docs/13-evaluator-api.md).
        """
        has_one = exists().where(NdrCase.awb == awb, NdrCase.is_evaluation.is_(False))
        return bool(await self._session.scalar(select(has_one)))

    async def close(self, case_id: uuid.UUID, outcome: CaseOutcome) -> bool:
        """Close an open case. Returns False if it was already closed (outcomes are final)."""
        statement = (
            update(NdrCase)
            .where(NdrCase.id == case_id, NdrCase.status != CaseStatus.CLOSED)
            .values(status=CaseStatus.CLOSED, outcome=outcome, closed_at=func.now())
            .returning(NdrCase.id)
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None
