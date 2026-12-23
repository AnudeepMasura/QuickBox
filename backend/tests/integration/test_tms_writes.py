"""TmsWriteService: the outbox flow against the real database and a scripted fake TMS.

What must hold (docs/03-tms-api.md): an action row exists before any send; a
retry re-sends the same Idempotency-Key; a finished action is never sent again;
a re-attempt is never sent onto a shipment that is already booked, RTO'd or
opted out.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.errors import TmsProtocolError, TmsTransientError
from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    ReattemptRequest,
    Slot,
    TmsWriteRequest,
)
from app.models import TmsAction
from app.models.enums import TmsActionStatus
from app.repositories.cases import CaseRepository
from app.repositories.tms_actions import DuplicateReattemptError
from app.services.tms_writes import (
    GUARD_ALREADY_SCHEDULED,
    GUARD_DATE_NOT_BOOKABLE,
    GUARD_OPTED_OUT,
    GUARD_RTO_CONFIRMED,
    PROTOCOL_ERROR,
    TRANSIENT_ERROR,
    CaseNotFoundError,
    TmsWriteService,
)
from tests import tms_payloads as fake
from tests.factories import make_new_case
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, err, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

WEDNESDAY_10_IST = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
TOMORROW_MORNING = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)
GET_SHIPMENT = f"GET /v1/shipments/{fake.SYNTHETIC_AWB}"
POST_REATTEMPT = f"POST /v1/shipments/{fake.SYNTHETIC_AWB}/reattempt"


class World:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.tms = FakeTms()
        client = make_client(self.tms, FakeLimiter(), Recorder(), max_attempts=3)
        self.service = TmsWriteService(sessions, client, clock=lambda: WEDNESDAY_10_IST)
        self.case_id: uuid.UUID
        self.ndr_id: str

    async def add_case(self) -> None:
        async with self.sessions.begin() as session:
            case, _ = await CaseRepository(session).add_if_new(
                make_new_case(awb=fake.SYNTHETIC_AWB)
            )
            self.case_id, self.ndr_id = case.id, case.tms_ndr_id

    def answers(self, *responses: Any) -> None:
        self.tms.script.extend(responses)

    async def run(self, request: TmsWriteRequest = TOMORROW_MORNING) -> Any:
        return await self.service.execute(self.case_id, request)

    async def actions(self) -> list[TmsAction]:
        async with self.sessions() as session:
            query = select(TmsAction).where(TmsAction.case_id == self.case_id)
            return list((await session.scalars(query)).all())

    def sent_keys(self) -> set[str]:
        return {r.headers["Idempotency-Key"] for r in self.tms.requests if r.method == "POST"}


@pytest.fixture
async def world(db_sessions: Sessions) -> World:
    w = World(db_sessions)
    await w.add_case()
    return w


def open_shipment(**overrides: Any) -> dict[str, Any]:
    return fake.shipment(**overrides)


def booked_shipment(day: str, slot: str) -> dict[str, Any]:
    return fake.shipment(status="REATTEMPT_SCHEDULED", next_attempt={"date": day, "slot": slot})


# ---------- the happy path ----------


async def test_a_reattempt_is_checked_then_sent_with_the_derived_key(world: World) -> None:
    world.answers(ok(open_shipment()), ok(fake.scheduled("2026-12-24", "morning")))

    outcome = await world.run()

    assert world.tms.calls() == [GET_SHIPMENT, POST_REATTEMPT]
    assert world.sent_keys() == {
        derive_idempotency_key(tms_ndr_id=world.ndr_id, request=TOMORROW_MORNING)
    }
    assert outcome.status is TmsActionStatus.SUCCEEDED
    assert outcome.shipment is not None
    [action] = await world.actions()
    assert (action.status, action.attempts, action.last_http_status) == (
        TmsActionStatus.SUCCEEDED,
        1,
        200,
    )
    assert action.completed_at is not None
    assert action.payload == TOMORROW_MORNING.payload()


async def test_writes_other_than_reattempt_need_no_guard_read(world: World) -> None:
    world.answers(ok(fake.shipment_state(opted_out=True)))

    outcome = await world.run(OptOutRequest())

    assert world.tms.calls() == [f"POST /v1/shipments/{fake.SYNTHETIC_AWB}/opt-out"]
    assert outcome.status is TmsActionStatus.SUCCEEDED


async def test_a_finished_action_is_never_sent_again(world: World) -> None:
    world.answers(ok(open_shipment()), ok(fake.scheduled("2026-12-24", "morning")))
    await world.run()

    again = await world.run()

    assert len(world.tms.requests) == 2  # nothing new
    assert again.status is TmsActionStatus.SUCCEEDED
    assert again.shipment is None


# ---------- rejections ----------


async def test_a_rejection_fails_the_action_and_is_not_repeated(world: World) -> None:
    address = AddressRequest(line1="Flat 1", pincode="999999")
    world.answers(err(422, "NOT_SERVICEABLE"))

    outcome = await world.run(address)
    again = await world.run(address)

    assert (outcome.status, outcome.error_code) == (TmsActionStatus.FAILED, "NOT_SERVICEABLE")
    assert (again.status, again.error_code) == (TmsActionStatus.FAILED, "NOT_SERVICEABLE")
    assert len(world.tms.requests) == 1
    [action] = await world.actions()
    assert (action.status, action.last_http_status, action.last_error_code) == (
        TmsActionStatus.FAILED,
        422,
        "NOT_SERVICEABLE",
    )


async def test_an_unknown_shipment_on_the_guard_read_fails_the_action(world: World) -> None:
    world.answers(err(404, "NOT_FOUND"))

    outcome = await world.run()

    assert (outcome.status, outcome.error_code) == (TmsActionStatus.FAILED, "NOT_FOUND")
    assert world.tms.calls() == [GET_SHIPMENT]


# ---------- guards ----------


@pytest.mark.parametrize(
    ("shipment", "refusal"),
    [
        (booked_shipment("2026-12-25", "evening"), GUARD_ALREADY_SCHEDULED),
        (open_shipment(opted_out=True), GUARD_OPTED_OUT),
        (open_shipment(status="RTO_CONFIRMED"), GUARD_RTO_CONFIRMED),
    ],
    ids=["already-booked", "opted-out", "rto"],
)
async def test_a_reattempt_onto_an_unbookable_shipment_is_never_sent(
    world: World, shipment: dict[str, Any], refusal: str
) -> None:
    world.answers(ok(shipment))

    outcome = await world.run()

    assert world.tms.calls() == [GET_SHIPMENT]  # read only, no write
    assert (outcome.status, outcome.error_code) == (TmsActionStatus.FAILED, refusal)
    [action] = await world.actions()
    assert (action.status, action.attempts, action.last_error_code) == (
        TmsActionStatus.FAILED,
        0,
        refusal,
    )


@pytest.mark.parametrize("day", [date(2026, 12, 27), date(2026, 12, 28), date(2026, 12, 22)])
async def test_a_date_outside_the_window_is_refused_before_any_tms_call(
    world: World, day: date
) -> None:
    # Sunday, +5 days, yesterday (clock: Wednesday 10:00 IST).
    outcome = await world.run(ReattemptRequest(date=day, slot=Slot.MORNING))

    assert world.tms.requests == []
    assert (outcome.status, outcome.error_code) == (
        TmsActionStatus.FAILED,
        GUARD_DATE_NOT_BOOKABLE,
    )


async def test_a_second_live_reattempt_for_the_case_is_refused_by_the_database(
    world: World,
) -> None:
    world.answers(ok(open_shipment()), ok(fake.scheduled("2026-12-24", "morning")))
    await world.run()

    with pytest.raises(DuplicateReattemptError):
        await world.run(ReattemptRequest(date=date(2026, 12, 25), slot=Slot.EVENING))

    assert len(world.tms.requests) == 2


# ---------- failures mid-flight ----------


async def test_a_transient_failure_leaves_the_action_pending_for_a_retry(world: World) -> None:
    world.answers(ok(open_shipment()), err(500), err(503), err(500))

    with pytest.raises(TmsTransientError):
        await world.run()

    [action] = await world.actions()
    assert (action.status, action.attempts, action.last_http_status, action.last_error_code) == (
        TmsActionStatus.PENDING,
        1,
        500,
        TRANSIENT_ERROR,
    )
    assert action.completed_at is None


async def test_a_retry_after_a_lost_answer_resends_the_same_key_and_succeeds(
    world: World,
) -> None:
    # 1st run: the booking reached the TMS, but every answer was lost (5xx).
    world.answers(ok(open_shipment()), err(500), err(500), err(500))
    with pytest.raises(TmsTransientError):
        await world.run()

    # 2nd run: the TMS shows *our* booking; the same key replays it.
    world.answers(
        ok(booked_shipment("2026-12-24", "morning")),
        ok(fake.scheduled("2026-12-24", "morning")),
    )
    outcome = await world.run()

    assert outcome.status is TmsActionStatus.SUCCEEDED
    assert len(world.sent_keys()) == 1
    [action] = await world.actions()
    assert (action.status, action.attempts) == (TmsActionStatus.SUCCEEDED, 2)


async def test_a_retry_refuses_if_someone_else_booked_meanwhile(world: World) -> None:
    world.answers(ok(open_shipment()), err(500), err(500), err(500))
    with pytest.raises(TmsTransientError):
        await world.run()

    world.answers(ok(booked_shipment("2026-12-26", "afternoon")))
    outcome = await world.run()

    assert (outcome.status, outcome.error_code) == (
        TmsActionStatus.FAILED,
        GUARD_ALREADY_SCHEDULED,
    )


async def test_an_answer_for_another_shipment_fails_the_action(world: World) -> None:
    # OBS: a key reused on another AWB replays that AWB's answer, writing nothing.
    world.answers(
        ok(open_shipment()), ok(fake.scheduled("2026-12-24", "morning", awb=fake.OTHER_AWB))
    )

    with pytest.raises(TmsProtocolError):
        await world.run()

    [action] = await world.actions()
    assert (action.status, action.last_error_code) == (TmsActionStatus.FAILED, PROTOCOL_ERROR)


async def test_an_unknown_case_is_an_error(db_sessions: Sessions) -> None:
    w = World(db_sessions)

    with pytest.raises(CaseNotFoundError):
        await w.service.execute(uuid.uuid4(), TOMORROW_MORNING)
