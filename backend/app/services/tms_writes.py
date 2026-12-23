"""Executes TMS writes through the outbox (`tms_actions`), so none is ever done twice.

Facts behind each rule: docs/03-tms-api.md ("Idempotency", "Write guards").

Flow of execute():
1. Record the intent (or find it): one row per Idempotency-Key, committed
   before any HTTP call. A finished row is returned as is, never re-sent.
2. Re-attempts only: refuse a date outside the IST window (no TMS call), then
   re-read the shipment and refuse if it is already booked, RTO'd or opted out.
   The TMS double-books and reverses RTOs on its own (OBS), so this is our job.
3. Count the attempt (committed), then send. No DB transaction is held open
   while waiting on the network.
4. Record the result: success/rejection finish the row; a transient failure
   leaves it pending, and the next execute() re-sends the same key.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.client import TmsClient
from app.integrations.tms.errors import TmsProtocolError, TmsRejectedError, TmsTransientError
from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.reattempt_window import is_bookable, ist_today
from app.integrations.tms.schemas import (
    STATUS_REATTEMPT_SCHEDULED,
    STATUS_RTO_CONFIRMED,
    NextAttempt,
    ReattemptRequest,
    ShipmentState,
    TmsWriteRequest,
)
from app.models import NdrCase
from app.models.enums import TmsActionStatus
from app.repositories.tms_actions import TmsActionRepository

# Our own codes, stored in tms_actions.last_error_code. The GUARD_ prefix keeps
# refusals apart from the TMS's own error codes.
GUARD_OPTED_OUT = "GUARD_OPTED_OUT"
GUARD_RTO_CONFIRMED = "GUARD_RTO_CONFIRMED"
GUARD_ALREADY_SCHEDULED = "GUARD_ALREADY_SCHEDULED"
GUARD_DATE_NOT_BOOKABLE = "GUARD_DATE_NOT_BOOKABLE"
TRANSIENT_ERROR = "TRANSIENT"
PROTOCOL_ERROR = "PROTOCOL_ERROR"
REJECTED_WITHOUT_CODE = "REJECTED"
# OBS: every successful write answered 200.
WRITE_SUCCESS_HTTP_STATUS = 200


class CaseNotFoundError(LookupError):
    pass


class WriteOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: uuid.UUID
    status: TmsActionStatus  # SUCCEEDED or FAILED; a transient failure raises instead
    error_code: str | None = None
    # The TMS's answer, when this call sent the write (None if it was done before).
    shipment: ShipmentState | None = None


def reattempt_refusal(
    shipment: ShipmentState, request: ReattemptRequest, *, resend: bool
) -> str | None:
    """Why this re-attempt must not be sent, or None if it may.

    `resend` means an earlier attempt may already have reached the TMS.
    """
    if resend and shipment.next_attempt == NextAttempt(date=request.date, slot=request.slot):
        # Our own earlier send got through; the same key replays it harmlessly.
        return None
    if shipment.opted_out:
        return GUARD_OPTED_OUT
    if shipment.status == STATUS_RTO_CONFIRMED:
        return GUARD_RTO_CONFIRMED
    if shipment.next_attempt is not None or shipment.status == STATUS_REATTEMPT_SCHEDULED:
        return GUARD_ALREADY_SCHEDULED
    return None


class TmsWriteService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        tms: TmsClient,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._tms = tms
        self._clock = clock

    async def execute(self, case_id: uuid.UUID, request: TmsWriteRequest) -> WriteOutcome:
        """Send `request` for the case at most once.

        Raises TmsTransientError (row stays pending: call again later),
        TmsProtocolError (row failed: needs a human), DuplicateReattemptError,
        CaseNotFoundError.
        """
        async with self._sessions.begin() as session:
            case = await session.get(NdrCase, case_id)
            if case is None:
                raise CaseNotFoundError("no such case")
            awb = case.awb
            key = derive_idempotency_key(tms_ndr_id=case.tms_ndr_id, request=request)
            action, _ = await TmsActionRepository(session).create_pending(
                case_id=case_id,
                action_type=request.action,
                idempotency_key=key,
                payload=request.payload(),
            )
            action_id, status, attempts = action.id, action.status, action.attempts
            error_code = action.last_error_code

        if status is not TmsActionStatus.PENDING:
            return WriteOutcome(action_id=action_id, status=status, error_code=error_code)

        try:
            if isinstance(request, ReattemptRequest):
                refusal = await self._reattempt_refusal(awb, request, resend=attempts > 0)
                if refusal is not None:
                    return await self._fail(action_id, http_status=None, error_code=refusal)
            async with self._sessions.begin() as session:
                await TmsActionRepository(session).start_attempt(action_id)
            shipment = await self._tms.write(awb, request, idempotency_key=key)
        except TmsRejectedError as error:
            return await self._fail(
                action_id,
                http_status=error.status_code,
                error_code=error.code or REJECTED_WITHOUT_CODE,
            )
        except TmsTransientError as error:
            async with self._sessions.begin() as session:
                await TmsActionRepository(session).record_transient_failure(
                    action_id, http_status=error.status_code, error_code=TRANSIENT_ERROR
                )
            raise
        except TmsProtocolError:
            await self._fail(action_id, http_status=None, error_code=PROTOCOL_ERROR)
            raise

        await self._finish(action_id, TmsActionStatus.SUCCEEDED, WRITE_SUCCESS_HTTP_STATUS, None)
        return WriteOutcome(
            action_id=action_id, status=TmsActionStatus.SUCCEEDED, shipment=shipment
        )

    async def _reattempt_refusal(
        self, awb: str, request: ReattemptRequest, *, resend: bool
    ) -> str | None:
        # The date check needs no TMS call: never spend a rate-limited request on it.
        if not is_bookable(request.date, today=ist_today(self._clock())):
            return GUARD_DATE_NOT_BOOKABLE
        shipment = await self._tms.get_shipment(awb)
        return reattempt_refusal(shipment, request, resend=resend)

    async def _fail(
        self, action_id: uuid.UUID, *, http_status: int | None, error_code: str
    ) -> WriteOutcome:
        await self._finish(action_id, TmsActionStatus.FAILED, http_status, error_code)
        return WriteOutcome(
            action_id=action_id, status=TmsActionStatus.FAILED, error_code=error_code
        )

    async def _finish(
        self,
        action_id: uuid.UUID,
        status: TmsActionStatus,
        http_status: int | None,
        error_code: str | None,
    ) -> None:
        async with self._sessions.begin() as session:
            await TmsActionRepository(session).finish(
                action_id, status=status, http_status=http_status, error_code=error_code
            )
