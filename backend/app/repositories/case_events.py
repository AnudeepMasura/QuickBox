"""Data access for the case timeline (Phase 17)."""

import uuid

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CaseEvent, OpsUser
from app.models.enums import CaseEventKind
from app.schemas.case_events import CaseEventDetail, TimelineEventOut


class CaseEventRepository:
    """Never commits: an event belongs to the transaction of the change it records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self,
        case_id: uuid.UUID,
        kind: CaseEventKind,
        detail: CaseEventDetail | None = None,
        *,
        actor_id: uuid.UUID | None = None,
    ) -> None:
        stored = {} if detail is None else detail.stored()
        await self._session.execute(
            insert(CaseEvent).values(case_id=case_id, kind=kind, detail=stored, actor_id=actor_id)
        )

    async def for_case(self, case_id: uuid.UUID, *, limit: int) -> list[TimelineEventOut]:
        """The latest `limit` events, oldest first."""
        query = (
            select(CaseEvent, OpsUser.username)
            .outerjoin(OpsUser, OpsUser.id == CaseEvent.actor_id)
            .where(CaseEvent.case_id == case_id)
            .order_by(CaseEvent.id.desc())
            .limit(limit)
        )
        newest_first = (await self._session.execute(query)).all()
        return [
            TimelineEventOut(
                kind=event.kind,
                occurred_at=event.occurred_at,
                actor=username,
                detail=CaseEventDetail.model_validate(event.detail),
            )
            for event, username in reversed(newest_first)
        ]
