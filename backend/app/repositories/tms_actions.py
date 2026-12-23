"""Data access for the TMS write outbox."""

import uuid
from typing import Any

from sqlalchemy import func, select, update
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

    async def key_exists(self, idempotency_key: str) -> bool:
        statement = select(TmsAction.id).where(TmsAction.idempotency_key == idempotency_key)
        return (await self._session.scalar(statement)) is not None

    async def supersede_pending(
        self, *, case_id: uuid.UUID, action_type: TmsActionType, error_code: str
    ) -> int:
        """Fail every pending action of this type for the case. Returns how many."""
        statement = (
            update(TmsAction)
            .where(
                TmsAction.case_id == case_id,
                TmsAction.action_type == action_type,
                TmsAction.status == TmsActionStatus.PENDING,
            )
            .values(
                status=TmsActionStatus.FAILED,
                last_error_code=error_code,
                completed_at=func.now(),
            )
            .returning(TmsAction.id)
        )
        return len((await self._session.scalars(statement)).all())

    async def start_attempt(self, action_id: uuid.UUID) -> int:
        """Count a send *before* it is made, so a crash mid-call still shows it may
        have reached the TMS. Returns the new count."""
        statement = (
            update(TmsAction)
            .where(TmsAction.id == action_id)
            .values(attempts=TmsAction.attempts + 1)
            .returning(TmsAction.attempts)
        )
        return (await self._session.execute(statement)).scalar_one()

    async def finish(
        self,
        action_id: uuid.UUID,
        *,
        status: TmsActionStatus,
        http_status: int | None,
        error_code: str | None,
    ) -> bool:
        """Record the final outcome. Returns False if the action was already finished:
        outcomes only ever move pending → succeeded|failed, never back or across."""
        if status is TmsActionStatus.PENDING:
            raise ValueError("an outcome is succeeded or failed, not pending")
        statement = (
            update(TmsAction)
            .where(TmsAction.id == action_id, TmsAction.status == TmsActionStatus.PENDING)
            .values(
                status=status,
                last_http_status=http_status,
                last_error_code=error_code,
                completed_at=func.now(),
            )
            .returning(TmsAction.id)
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def record_transient_failure(
        self, action_id: uuid.UUID, *, http_status: int | None, error_code: str
    ) -> None:
        """The send may be retried later with the same key: stays pending."""
        statement = (
            update(TmsAction)
            .where(TmsAction.id == action_id, TmsAction.status == TmsActionStatus.PENDING)
            .values(last_http_status=http_status, last_error_code=error_code)
        )
        await self._session.execute(statement)
