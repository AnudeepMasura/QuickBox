"""Data access for NDR cases."""

import uuid

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NdrCase
from app.models.enums import CaseEventKind, CaseOutcome, CaseStatus
from app.repositories.case_events import CaseEventRepository
from app.schemas.case_events import CaseEventDetail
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
            await CaseEventRepository(self._session).add(created.id, CaseEventKind.NDR_RECEIVED)
            return created, True

        existing = await self._session.execute(
            select(NdrCase).where(NdrCase.tms_ndr_id == new_case.tms_ndr_id)
        )
        return existing.scalar_one(), False

    async def open_evaluation_case(self, new_case: NewCase) -> uuid.UUID:
        """The open case of this evaluator tenant for this shipment, stored now if none.

        One open case per tenant and AWB (a partial unique index): two live
        conversations on one shipment could each confirm a re-attempt. Two starts at
        once: the second insert waits for the first and does nothing, then finds its row.
        """
        if new_case.eval_tenant_id is None:
            raise ValueError("not an evaluator tenant's case")
        open_case = select(NdrCase.id).where(
            NdrCase.eval_tenant_id == new_case.eval_tenant_id,
            NdrCase.awb == new_case.awb,
            NdrCase.status != CaseStatus.CLOSED,
        )
        existing = await self._session.scalar(open_case)
        if existing is not None:
            return existing
        statement = (
            insert(NdrCase)
            .values(**new_case.model_dump())
            .on_conflict_do_nothing()
            .returning(NdrCase.id)
        )
        created = (await self._session.execute(statement)).scalar_one_or_none()
        if created is not None:
            await CaseEventRepository(self._session).add(created, CaseEventKind.NDR_RECEIVED)
            return created
        # READ COMMITTED: this statement sees the row the other start committed.
        return (await self._session.execute(open_case)).scalar_one()

    async def close(
        self, case_id: uuid.UUID, outcome: CaseOutcome, *, actor_id: uuid.UUID | None = None
    ) -> bool:
        """Close an open case. Returns False if it was already closed (outcomes are final).

        Every close is on the timeline: whichever flow closes, it closes through here.
        """
        statement = (
            update(NdrCase)
            .where(NdrCase.id == case_id, NdrCase.status != CaseStatus.CLOSED)
            .values(status=CaseStatus.CLOSED, outcome=outcome, closed_at=func.now())
            .returning(NdrCase.id)
        )
        if (await self._session.execute(statement)).scalar_one_or_none() is None:
            return False
        await CaseEventRepository(self._session).add(
            case_id,
            CaseEventKind.RESOLVED,
            CaseEventDetail(outcome=outcome),
            actor_id=actor_id,
        )
        return True
