"""TmsWriteService: the outbox flow against the real database and a scripted fake TMS.

What must hold (docs/03-tms-api.md): an action row exists before any send; a
retry of an intent re-sends the same Idempotency-Key; a finished intent is never
sent again; no write (except opt-out) goes onto a shipment whose state forbids
it; only one write flow per case runs at a time.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.locks import LockNamespace, advisory_lock
from app.integrations.tms.errors import (
    TmsConfigurationError,
    TmsProtocolError,
    TmsTransientError,
)
from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    ShipmentState,
    Slot,
    TmsWriteRequest,
)
from app.models import TmsAction
from app.models.enums import TmsActionStatus, TmsActionType
from app.repositories.cases import CaseRepository
from app.repositories.tms_actions import (
    DuplicateReattemptError,
    IdempotencyKeyReuseError,
    TmsActionRepository,
)
from app.services.tms_writes import (
    GUARD_ALREADY_SCHEDULED,
    GUARD_DATE_NOT_BOOKABLE,
    GUARD_OPTED_OUT,
    GUARD_RTO_CONFIRMED,
    PROTOCOL_ERROR,
    SUPERSEDED,
    TRANSIENT_ERROR,
    ActionStateConflictError,
    CaseNotFoundError,
    TmsWriteService,
    WriteInProgressError,
)
from tests import tms_payloads as fake
from tests.factories import make_new_case
from tests.tenant_fakes import FakeTenant
from tests.tms_fakes import FakeLimiter, FakeTms, Recorder, err, make_client, ok

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

WEDNESDAY_10_IST = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
TOMORROW_MORNING = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)
GET_SHIPMENT = f"GET /v1/shipments/{fake.SYNTHETIC_AWB}"
POST_REATTEMPT = f"POST /v1/shipments/{fake.SYNTHETIC_AWB}/reattempt"
POST_ADDRESS = f"POST /v1/shipments/{fake.SYNTHETIC_AWB}/address"
INTENT = "msg-1"


class World:
    def __init__(self, sessions: Sessions, engine: AsyncEngine) -> None:
        self.sessions = sessions
        self.engine = engine
        self.tms = FakeTms()
        self.client = make_client(self.tms, FakeLimiter(), Recorder(), max_attempts=3)
        self.service = TmsWriteService(
            sessions, self.client, lock_engine=engine, clock=lambda: WEDNESDAY_10_IST
        )
        self.case_id: uuid.UUID
        self.ndr_id: str

    async def add_case(self) -> None:
        async with self.sessions.begin() as session:
            case, _ = await CaseRepository(session).add_if_new(
                make_new_case(awb=fake.SYNTHETIC_AWB)
            )
            self.case_id, self.ndr_id = case.id, case.tms_ndr_id

    async def use_an_evaluation_case(self, *, tenant_id: uuid.UUID | None) -> None:
        """Run the writes for a new evaluator case (of `tenant_id`) instead of the feed case."""
        async with self.sessions.begin() as session:
            case, _ = await CaseRepository(session).add_if_new(
                make_new_case(
                    tms_ndr_id=f"eval:{uuid.uuid4().hex}",
                    awb=fake.OTHER_AWB,
                    is_evaluation=True,
                    eval_tenant_id=tenant_id,
                )
            )
            self.case_id, self.ndr_id = case.id, case.tms_ndr_id

    def answers(self, *responses: Any) -> None:
        self.tms.script.extend(responses)

    async def run(self, request: TmsWriteRequest = TOMORROW_MORNING, intent: str = INTENT) -> Any:
        return await self.service.execute(self.case_id, request, intent_id=intent)

    async def actions(self) -> list[TmsAction]:
        async with self.sessions() as session:
            query = select(TmsAction).where(TmsAction.case_id == self.case_id)
            return list((await session.scalars(query)).all())

    def sent_keys(self) -> set[str]:
        return {r.headers["Idempotency-Key"] for r in self.tms.requests if r.method == "POST"}


@pytest.fixture
async def world(db_sessions: Sessions, db_engine: AsyncEngine) -> World:
    w = World(db_sessions, db_engine)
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
        derive_idempotency_key(
            tms_ndr_id=world.ndr_id, action=TmsActionType.REATTEMPT, intent_id=INTENT
        )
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


async def test_opt_out_is_sent_without_a_guard_read(world: World) -> None:
    world.answers(ok(fake.shipment_state(opted_out=True)))

    outcome = await world.run(OptOutRequest())

    assert world.tms.calls() == [f"POST /v1/shipments/{fake.SYNTHETIC_AWB}/opt-out"]
    assert outcome.status is TmsActionStatus.SUCCEEDED


async def test_a_prepaid_switch_for_an_opted_out_customer_is_never_sent(world: World) -> None:
    # OBS: the TMS would message them a payment link after they said STOP.
    world.answers(ok(open_shipment(opted_out=True)))

    outcome = await world.run(PaymentModeRequest())

    assert world.tms.calls() == [GET_SHIPMENT]
    assert (outcome.status, outcome.error_code) == (TmsActionStatus.FAILED, GUARD_OPTED_OUT)


async def test_a_new_intent_with_repeated_content_is_written_again(world: World) -> None:
    # Address A → B → A: the third is a new decision, not a replay of the first.
    first, second = (
        AddressRequest(line1="Flat 1", pincode="560001"),
        AddressRequest(line1="Flat 2", pincode="560001"),
    )
    for _ in range(3):
        world.answers(ok(open_shipment()), ok(fake.shipment_state()))

    for intent, request in (("msg-1", first), ("msg-2", second), ("msg-3", first)):
        assert (await world.run(request, intent=intent)).status is TmsActionStatus.SUCCEEDED

    assert world.tms.calls().count(POST_ADDRESS) == 3
    assert len(world.sent_keys()) == 3


async def test_an_intent_reused_with_another_payload_fails_loudly(world: World) -> None:
    world.answers(ok(open_shipment()), ok(fake.shipment_state()))
    await world.run(AddressRequest(line1="Flat 1", pincode="560001"), intent="msg-1")

    with pytest.raises(IdempotencyKeyReuseError):
        await world.run(AddressRequest(line1="Flat 9", pincode="560001"), intent="msg-1")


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
    world.answers(ok(open_shipment()), err(422, "NOT_SERVICEABLE"))

    outcome = await world.run(address)
    again = await world.run(address)

    assert (outcome.status, outcome.error_code) == (TmsActionStatus.FAILED, "NOT_SERVICEABLE")
    assert (again.status, again.error_code) == (TmsActionStatus.FAILED, "NOT_SERVICEABLE")
    assert world.tms.calls() == [GET_SHIPMENT, POST_ADDRESS]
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
        await world.run(
            ReattemptRequest(date=date(2026, 12, 25), slot=Slot.EVENING), intent="msg-2"
        )

    assert len(world.tms.requests) == 2


# ---------- an evaluation case never writes to a shipment the feed has ----------
# The evaluator API checks the AWB at submit and before each message, but the write can
# come later (an answer in the background, recover(), a retry): this is the last check.


# ---------- evaluator tenants (Phase 15): a case's calls use its tenant's own key ----------


@pytest.fixture
async def tenant(db_sessions: Sessions, redis: Redis, live_settings: Settings) -> FakeTenant:
    return FakeTenant(db_sessions, redis, live_settings)


async def test_an_evaluation_case_reads_and_writes_with_its_tenants_own_key(
    world: World, tenant: FakeTenant
) -> None:
    tenant_id = await tenant.clients.register(tenant.key)
    await world.use_an_evaluation_case(tenant_id=tenant_id)
    service = TmsWriteService(
        world.sessions,
        world.client,
        lock_engine=world.engine,
        clock=lambda: WEDNESDAY_10_IST,
        tenants=tenant.clients,
    )
    tenant.tms.script.extend(
        [
            ok(open_shipment(awb=fake.OTHER_AWB)),
            ok(fake.scheduled("2026-12-24", "morning", awb=fake.OTHER_AWB)),
        ]
    )

    outcome = await service.execute(world.case_id, TOMORROW_MORNING, intent_id=INTENT)

    assert outcome.status is TmsActionStatus.SUCCEEDED
    assert tenant.tms.calls() == [
        f"GET /v1/shipments/{fake.OTHER_AWB}",
        f"POST /v1/shipments/{fake.OTHER_AWB}/reattempt",
    ]
    assert {r.headers["Authorization"] for r in tenant.tms.requests} == {tenant.authorization()}
    assert world.tms.requests == []  # never the feed's key


async def test_without_tenant_clients_an_evaluation_case_sends_nothing(
    world: World, tenant: FakeTenant
) -> None:
    # A process built without the evaluator's keys (a misconfigured worker): the write
    # waits, untried, rather than go out with the feed's key.
    await world.use_an_evaluation_case(tenant_id=await tenant.clients.register(tenant.key))

    with pytest.raises(TmsConfigurationError):
        await world.run()

    assert (world.tms.requests, tenant.tms.requests) == ([], [])
    [action] = await world.actions()
    assert (action.status, action.attempts) == (TmsActionStatus.PENDING, 0)


async def test_an_evaluation_case_without_a_tenant_never_uses_the_feeds_key(
    world: World, tenant: FakeTenant
) -> None:
    # Phase 10's evaluator cases have no tenant: they never write again.
    await world.use_an_evaluation_case(tenant_id=None)
    service = TmsWriteService(
        world.sessions, world.client, lock_engine=world.engine, tenants=tenant.clients
    )

    with pytest.raises(TmsConfigurationError):
        await service.execute(world.case_id, TOMORROW_MORNING, intent_id=INTENT)

    assert (world.tms.requests, tenant.tms.requests) == ([], [])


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


async def test_an_auth_failure_leaves_the_action_pending_for_after_the_key_is_fixed(
    world: World,
) -> None:
    world.answers(ok(open_shipment()), err(401, "UNAUTHORIZED"))

    with pytest.raises(TmsConfigurationError):
        await world.run()

    [action] = await world.actions()
    assert (action.status, action.last_http_status) == (TmsActionStatus.PENDING, 401)


# ---------- a newer decision supersedes an older pending one ----------

ADDRESS_A = AddressRequest(line1="Flat 1", pincode="560001")
ADDRESS_B = AddressRequest(line1="Flat 2", pincode="560001")


async def leave_pending(world: World, request: TmsWriteRequest, intent: str) -> None:
    world.answers(ok(open_shipment()), err(500), err(500), err(500))
    with pytest.raises(TmsTransientError):
        await world.run(request, intent=intent)


async def statuses(world: World) -> dict[str, tuple[TmsActionStatus, str | None]]:
    """Action rows by the address line (or action type) they carry."""
    return {
        str(a.payload.get("line1", a.action_type)): (a.status, a.last_error_code)
        for a in await world.actions()
    }


async def test_a_newer_intent_supersedes_a_pending_older_one(world: World) -> None:
    # A stalls; the customer then confirms B. A retry of A must never overwrite B.
    await leave_pending(world, ADDRESS_A, "msg-1")
    world.answers(ok(open_shipment()), ok(fake.shipment_state()))
    assert (await world.run(ADDRESS_B, intent="msg-2")).status is TmsActionStatus.SUCCEEDED
    requests_so_far = len(world.tms.requests)

    retry = await world.run(ADDRESS_A, intent="msg-1")

    assert (retry.status, retry.error_code) == (TmsActionStatus.FAILED, SUPERSEDED)
    assert len(world.tms.requests) == requests_so_far  # nothing sent
    assert await statuses(world) == {
        "Flat 1": (TmsActionStatus.FAILED, SUPERSEDED),
        "Flat 2": (TmsActionStatus.SUCCEEDED, None),
    }


async def test_retrying_an_older_intent_leaves_a_newer_pending_one_alone(world: World) -> None:
    await leave_pending(world, ADDRESS_A, "msg-1")
    await leave_pending(world, ADDRESS_B, "msg-2")

    await world.run(ADDRESS_A, intent="msg-1")

    assert await statuses(world) == {
        "Flat 1": (TmsActionStatus.FAILED, SUPERSEDED),
        "Flat 2": (TmsActionStatus.PENDING, TRANSIENT_ERROR),
    }


async def test_a_superseded_booking_that_landed_still_blocks_the_new_one(world: World) -> None:
    # The first booking reached the TMS but its answers were lost; the customer
    # then picks another day. The new intent may proceed, but its guard read sees
    # the landed booking, so it is refused instead of double-booking.
    await leave_pending(world, TOMORROW_MORNING, "msg-1")
    world.answers(ok(booked_shipment("2026-12-24", "morning")))

    outcome = await world.run(
        ReattemptRequest(date=date(2026, 12, 25), slot=Slot.EVENING), intent="msg-2"
    )

    assert (outcome.status, outcome.error_code) == (
        TmsActionStatus.FAILED,
        GUARD_ALREADY_SCHEDULED,
    )
    assert len(world.sent_keys()) == 1  # only the first intent was ever sent
    assert world.tms.calls()[-1] == GET_SHIPMENT  # the new one stopped at its guard read
    assert sorted(str(a.last_error_code) for a in await world.actions()) == [
        GUARD_ALREADY_SCHEDULED,
        SUPERSEDED,
    ]


async def test_a_pending_write_of_another_kind_is_not_superseded(world: World) -> None:
    await leave_pending(world, ADDRESS_A, "msg-1")
    world.answers(ok(fake.shipment_state(opted_out=True)))

    await world.run(OptOutRequest(), intent="msg-2")

    assert (await statuses(world))["Flat 1"] == (TmsActionStatus.PENDING, TRANSIENT_ERROR)


# ---------- one write flow per case ----------


async def test_a_second_flow_for_the_same_case_is_turned_away_untouched(world: World) -> None:
    async with advisory_lock(world.engine, LockNamespace.TMS_WRITE, str(world.case_id)) as held:
        assert held
        with pytest.raises(WriteInProgressError):
            await world.run()

    assert world.tms.requests == []
    assert await world.actions() == []  # nothing recorded: the caller simply tries later


async def test_a_conflicting_outcome_is_surfaced_not_ignored(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Something finished the row behind our back while our send was in flight.
    world.answers(ok(open_shipment()))

    async def racing_write(*_: Any, **__: Any) -> ShipmentState:
        [action] = await world.actions()
        async with world.sessions.begin() as session:
            await TmsActionRepository(session).finish(
                action.id, status=TmsActionStatus.FAILED, http_status=None, error_code="OTHER"
            )
        return ShipmentState.model_validate(fake.scheduled("2026-12-24", "morning"))

    monkeypatch.setattr(world.client, "write", racing_write)

    with pytest.raises(ActionStateConflictError):
        await world.run()


async def test_an_unknown_case_is_an_error(db_sessions: Sessions, db_engine: AsyncEngine) -> None:
    w = World(db_sessions, db_engine)

    with pytest.raises(CaseNotFoundError):
        await w.service.execute(uuid.uuid4(), TOMORROW_MORNING, intent_id=INTENT)
