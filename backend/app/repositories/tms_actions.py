"""Data access for the TMS write outbox."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import violated_constraint
from app.models import TmsAction
from app.models.enums import TmsActionStatus, TmsActionType
from app.models.tms_action import LIVE_REATTEMPT_INDEX


class DuplicateReattemptError(Exception):
    """The case already has a pending or successful re-attempt (R-11)."""


class IdempotencyKeyReuseError(Exception):
    """The key is already used by a *different* request: a key-derivation bug."""


class TmsActionRepository:
    """Never commits: the caller's unit of work owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_pending(
        self,
        *,
        case_id: uuid.UUID,
        action_type: TmsActionType,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> tuple[TmsAction, bool]:
        """Record an intended write. Returns (action, created).

        The same key again (a retry after a crash) returns the existing row, so
        the caller re-sends the same Idempotency-Key instead of writing twice.
        """
        statement = (
            insert(TmsAction)
            .values(
                case_id=case_id,
                action_type=action_type,
                idempotency_key=idempotency_key,
                payload=payload,
                status=TmsActionStatus.PENDING,
            )
            .on_conflict_do_nothing(index_elements=[TmsAction.idempotency_key])
            .returning(TmsAction)
        )
        try:
            # SAVEPOINT: a rejected INSERT must not poison the caller's transaction.
            async with self._session.begin_nested():
                created = (await self._session.scalars(statement)).one_or_none()
        except IntegrityError as error:
            # Chaining is safe: the log formatter redacts database error text.
            if violated_constraint(error) == LIVE_REATTEMPT_INDEX:
                raise DuplicateReattemptError(
                    "case already has a pending or successful re-attempt"
                ) from error
            raise
        if created is not None:
            return created, True

        existing = (
            await self._session.execute(
                select(TmsAction).where(TmsAction.idempotency_key == idempotency_key)
            )
        ).scalar_one()
        if (existing.case_id, existing.action_type, existing.payload) != (
            case_id,
            action_type,
            payload,
        ):
            raise IdempotencyKeyReuseError("idempotency key already used for a different request")
        return existing, False
