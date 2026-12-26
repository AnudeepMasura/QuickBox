"""Reading a case's timeline in tests (Phase 17)."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import CaseEvent
from app.models.enums import CaseEventKind


async def timeline(
    sessions: async_sessionmaker[AsyncSession], case_id: uuid.UUID
) -> list[tuple[CaseEventKind, dict[str, Any]]]:
    async with sessions() as session:
        rows = await session.execute(
            select(CaseEvent.kind, CaseEvent.detail)
            .where(CaseEvent.case_id == case_id)
            .order_by(CaseEvent.id)
        )
        return [(kind, detail) for kind, detail in rows]


async def kinds(
    sessions: async_sessionmaker[AsyncSession], case_id: uuid.UUID
) -> list[CaseEventKind]:
    return [kind for kind, _ in await timeline(sessions, case_id)]
