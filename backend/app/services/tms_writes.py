"""Executes TMS writes through the outbox (`tms_actions`), so none is ever done twice.

Facts behind each rule: docs/03-tms-api.md ("Idempotency", "Write guards").

Flow of execute(), all under a per-case advisory lock (one write flow per case,
across every process; Postgres drops the lock if the holder dies):
1. Record the intent (or find it): one row per Idempotency-Key, committed
   before any HTTP call. A finished row is returned as is, never re-sent.
   A new intent fails (SUPERSEDED) any older pending one of the same action
   type, so only the newest decision can still reach the TMS.
2. Re-attempts: refuse a date outside the IST window (no TMS call).
3. Every write except opt-out: re-read the shipment and refuse what its state
   forbids. The TMS double-books, reverses RTOs and messages opted-out
   customers on its own (OBS), so these guards are ours.
   Every write of an evaluator case: refuse it if the feed has a case for the
   shipment (a real customer's), checked in the transaction that counts the attempt.
4. Count the attempt (committed), then send. No DB transaction is held open
   while waiting on the network.
5. Record the result: success/rejection finish the row; a transient or key
   failure leaves it pending, and the next run re-sends the same key.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.locks import LockNamespace, advisory_lock
from app.integrations.tms.client import TmsClient
from app.integrations.tms.errors import TmsProtocolError, TmsRejectedError, TmsTransientError
from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.reattempt_window import is_bookable, ist_today
from app.integrations.tms.schemas import (
    PAYMENT_MODE_COD,
    PAYMENT_MODE_PREPAID_PENDING,
    STATUS_REATTEMPT_SCHEDULED,
    STATUS_RTO_CONFIRMED,
    NextAttempt,
    ReattemptRequest,
    ShipmentState,
    TmsWriteRequest,
)
from app.models import NdrCase
from app.models.enums import TmsActionStatus, TmsActionType
from app.repositories.cases import CaseRepository
from app.repositories.tms_actions import TmsActionRepository

# Our own codes, stored in tms_actions.last_error_code. The GUARD_ prefix keeps
# refusals apart from the TMS's own error codes.
GUARD_OPTED_OUT = "GUARD_OPTED_OUT"
GUARD_RTO_CONFIRMED = "GUARD_RTO_CONFIRMED"
GUARD_ALREADY_SCHEDULED = "GUARD_ALREADY_SCHEDULED"
GUARD_DATE_NOT_BOOKABLE = "GUARD_DATE_NOT_BOOKABLE"
# Only a COD order can switch to prepaid; a second switch would make the TMS send
# the customer another payment link (OBS: the switch itself sends one).
GUARD_NOT_COD = "GUARD_NOT_COD"
# An evaluator case whose shipment has a case from the TMS feed: a real customer's.
GUARD_FEED_SHIPMENT = "GUARD_FEED_SHIPMENT"
TRANSIENT_ERROR = "TRANSIENT"
# A newer intent of the same action type replaced this one before it finished.
SUPERSEDED = "SUPERSEDED"
PROTOCOL_ERROR = "PROTOCOL_ERROR"
REJECTED_WITHOUT_CODE = "REJECTED"
# OBS: every successful write answered 200.
WRITE_SUCCESS_HTTP_STATUS = 200

# Every action type must appear here to be writable at all (fail closed).
GUARDED_ACTIONS = frozenset(
    {
        TmsActionType.REATTEMPT,
        TmsActionType.ADDRESS_UPDATE,
        TmsActionType.PAYMENT_MODE,
        TmsActionType.RTO,
        TmsActionType.OPT_OUT,
    }
)
# A booked re-attempt conflicts with another booking and with a return.
_BLOCKED_BY_A_BOOKING = frozenset({TmsActionType.REATTEMPT, TmsActionType.RTO})


class CaseNotFoundError(LookupError):
    pass


class WriteInProgressError(TmsTransientError):
    """Another write flow holds this case right now. Nothing was recorded: try later."""


class ActionStateConflictError(RuntimeError):
    """The row was finished by someone else while our send was in flight.

    Should be impossible under the per-case lock; raised loudly instead of
    silently keeping whichever outcome landed first.
    """


class WriteOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: uuid.UUID
    status: TmsActionStatus  # SUCCEEDED or FAILED; a transient failure raises instead
    error_code: str | None = None
    # The TMS's answer, when this call sent the write (None if it was done before).
    shipment: ShipmentState | None = None


def needs_shipment_read(request: TmsWriteRequest) -> bool:
    # Opt-out is the safety action: always allowed, so its state does not matter.
    return request.action is not TmsActionType.OPT_OUT


def _shows_our_earlier_write(shipment: ShipmentState, request: TmsWriteRequest) -> bool:
    if isinstance(request, ReattemptRequest):
        return shipment.next_attempt == NextAttempt(date=request.date, slot=request.slot)
    if request.action is TmsActionType.RTO:
        return shipment.status == STATUS_RTO_CONFIRMED
    if request.action is TmsActionType.PAYMENT_MODE:
        return shipment.payment_mode == PAYMENT_MODE_PREPAID_PENDING
    return False


def write_refusal(shipment: ShipmentState, request: TmsWriteRequest, *, resend: bool) -> str | None:
    """Why this write must not be sent, or None if it may.

    `resend` means an earlier attempt of this same row may already have reached
    the TMS; if the shipment shows exactly that effect, the replay is harmless.
    """
    if request.action not in GUARDED_ACTIONS:
        raise ValueError(f"no write guard for action {request.action}")
    if not needs_shipment_read(request):
        return None
    if resend and _shows_our_earlier_write(shipment, request):
        return None
    if shipment.opted_out:
        return GUARD_OPTED_OUT
    if shipment.status == STATUS_RTO_CONFIRMED:
        return GUARD_RTO_CONFIRMED
    is_booked = shipment.next_attempt is not None or shipment.status == STATUS_REATTEMPT_SCHEDULED
    if request.action in _BLOCKED_BY_A_BOOKING and is_booked:
        return GUARD_ALREADY_SCHEDULED
    # Any mode but COD (also one never seen) has nothing to switch: fail closed.
    if request.action is TmsActionType.PAYMENT_MODE and shipment.payment_mode != PAYMENT_MODE_COD:
        return GUARD_NOT_COD
    return None


class TmsWriteService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        tms: TmsClient,
        *,
        lock_engine: AsyncEngine,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._tms = tms
        self._lock_engine = lock_engine
        self._clock = clock

    async def execute(
        self, case_id: uuid.UUID, request: TmsWriteRequest, *, intent_id: str
    ) -> WriteOutcome:
        """Send `request` for the case at most once per intent.

        `intent_id` names one decision to write (in Phase 6: the customer's
        confirming message). Re-running the same intent never writes twice.

        Raises TmsTransientError (incl. WriteInProgressError and
        TmsConfigurationError: row stays pending or was never created, so call
        again later), TmsProtocolError (row failed: needs a human),
        DuplicateReattemptError, IdempotencyKeyReuseError, CaseNotFoundError,
        ActionStateConflictError.
        """
        if request.action not in GUARDED_ACTIONS:
            raise ValueError(f"no write guard for action {request.action}")
        async with advisory_lock(self._lock_engine, LockNamespace.TMS_WRITE, str(case_id)) as held:
            if not held:
                raise WriteInProgressError("another TMS write for this case is in progress")
            return await self._execute_locked(case_id, request, intent_id)

    async def _execute_locked(
        self, case_id: uuid.UUID, request: TmsWriteRequest, intent_id: str
    ) -> WriteOutcome:
        async with self._sessions.begin() as session:
            case = await session.get(NdrCase, case_id)
            if case is None:
                raise CaseNotFoundError("no such case")
            awb, is_evaluation = case.awb, case.is_evaluation
            key = derive_idempotency_key(
                tms_ndr_id=case.tms_ndr_id, action=request.action, intent_id=intent_id
            )
            actions = TmsActionRepository(session)
            if not await actions.key_exists(key):
                # A new decision: an older one of the same kind still pending must
                # never be sent after it (address A retried over a newer B).
                # Safe under the case lock: nothing is mid-send right now.
                await actions.supersede_pending(
                    case_id=case_id, action_type=request.action, error_code=SUPERSEDED
                )
            action, _ = await actions.create_pending(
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
            refusal = await self._refusal(awb, request, resend=attempts > 0)
            async with self._sessions.begin() as session:
                # Last check before the send, for every action (opt-out too): the feed may
                # have brought this shipment in since the evaluator's message was let in.
                # It replaces any refusal above, whose code would tell the evaluator the
                # real shipment's state.
                if is_evaluation and await CaseRepository(session).shipment_has_a_feed_case(awb):
                    refusal = GUARD_FEED_SHIPMENT
                if refusal is None:
                    await TmsActionRepository(session).start_attempt(action_id)
            if refusal is not None:
                return await self._fail(action_id, http_status=None, error_code=refusal)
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

    async def _refusal(self, awb: str, request: TmsWriteRequest, *, resend: bool) -> str | None:
        # The date check needs no TMS call: never spend a rate-limited request on it.
        if isinstance(request, ReattemptRequest) and not is_bookable(
            request.date, today=ist_today(self._clock())
        ):
            return GUARD_DATE_NOT_BOOKABLE
        if not needs_shipment_read(request):
            return None
        shipment = await self._tms.get_shipment(awb)
        return write_refusal(shipment, request, resend=resend)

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
            finished = await TmsActionRepository(session).finish(
                action_id, status=status, http_status=http_status, error_code=error_code
            )
        if not finished:
            raise ActionStateConflictError("TMS action was finished by another flow")
