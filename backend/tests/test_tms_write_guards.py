"""May this write be sent, given the shipment's current state? (docs/03-tms-api.md)

OBS: the TMS double-books re-attempts and reverses RTOs on its own, and a prepaid
switch makes it send the customer a payment link. So every write except opt-out
is checked against a fresh shipment read first.
"""

from datetime import date
from typing import Any

import pytest

from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
    ShipmentState,
    Slot,
    TmsWriteRequest,
)
from app.models.enums import TmsActionType
from app.services.tms_writes import (
    GUARD_ALREADY_SCHEDULED,
    GUARD_NOT_COD,
    GUARD_OPTED_OUT,
    GUARD_RTO_CONFIRMED,
    GUARDED_ACTIONS,
    needs_shipment_read,
    write_refusal,
)
from tests import tms_payloads as fake

REATTEMPT = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)
ADDRESS = AddressRequest(line1="Flat 1", pincode="560001")
PREPAID = PaymentModeRequest()
RTO = RtoRequest()
OPT_OUT = OptOutRequest()


def state(**overrides: Any) -> ShipmentState:
    return ShipmentState.model_validate(fake.shipment_state(**overrides))


def booked(day: str = "2026-12-25", slot: str = "evening", **overrides: Any) -> ShipmentState:
    return ShipmentState.model_validate(fake.scheduled(day, slot, **overrides))


OPEN = state()
OPTED_OUT = state(opted_out=True)
RTO_DONE = state(status="RTO_CONFIRMED")
BOOKED = booked()
SCHEDULED_NO_DATE = state(status="REATTEMPT_SCHEDULED")  # inconsistent: refuse, don't guess
PREPAID_PENDING = state(payment_mode="PREPAID_PENDING", payment_link="https://pay.example/x")

# (request, shipment) → refusal on a first send. None = may be sent.
FIRST_SEND = [
    (REATTEMPT, OPEN, None),
    (REATTEMPT, OPTED_OUT, GUARD_OPTED_OUT),
    (REATTEMPT, RTO_DONE, GUARD_RTO_CONFIRMED),
    (REATTEMPT, BOOKED, GUARD_ALREADY_SCHEDULED),
    (REATTEMPT, SCHEDULED_NO_DATE, GUARD_ALREADY_SCHEDULED),
    (ADDRESS, OPEN, None),
    (ADDRESS, BOOKED, None),  # fixing the address for an upcoming attempt is the point
    (ADDRESS, OPTED_OUT, GUARD_OPTED_OUT),
    (ADDRESS, RTO_DONE, GUARD_RTO_CONFIRMED),
    (PREPAID, OPEN, None),
    (PREPAID, OPTED_OUT, GUARD_OPTED_OUT),  # the TMS would message them a payment link
    (PREPAID, RTO_DONE, GUARD_RTO_CONFIRMED),
    (PREPAID, PREPAID_PENDING, GUARD_NOT_COD),  # a second switch sends a second payment link
    (ADDRESS, PREPAID_PENDING, None),
    (RTO, PREPAID_PENDING, None),  # they may still refuse the order
    (RTO, OPEN, None),
    (RTO, OPTED_OUT, GUARD_OPTED_OUT),
    (RTO, RTO_DONE, GUARD_RTO_CONFIRMED),
    (RTO, BOOKED, GUARD_ALREADY_SCHEDULED),  # a booked attempt and a return conflict
    (OPT_OUT, OPTED_OUT, None),  # opt-out is always allowed: it is the safety action
    (OPT_OUT, RTO_DONE, None),
]


@pytest.mark.parametrize(("request_model", "shipment", "refusal"), FIRST_SEND)
def test_first_send(
    request_model: TmsWriteRequest, shipment: ShipmentState, refusal: str | None
) -> None:
    assert write_refusal(shipment, request_model, resend=False) == refusal


@pytest.mark.parametrize(
    ("request_model", "shipment"),
    [
        (REATTEMPT, booked("2026-12-24", "morning")),
        (REATTEMPT, booked("2026-12-24", "morning", opted_out=True)),
        (RTO, RTO_DONE),
        (RTO, state(status="RTO_CONFIRMED", opted_out=True)),
        (PREPAID, PREPAID_PENDING),
    ],
    ids=["reattempt", "reattempt-then-opted-out", "rto", "rto-then-opted-out", "prepaid"],
)
def test_a_resend_proceeds_when_the_shipment_shows_our_own_earlier_write(
    request_model: TmsWriteRequest, shipment: ShipmentState
) -> None:
    # Our earlier send got through but its answer was lost. The same key replays
    # it harmlessly, and our records end up matching the TMS.
    assert write_refusal(shipment, request_model, resend=True) is None


def test_a_resend_is_refused_when_someone_else_booked_meanwhile() -> None:
    assert write_refusal(booked("2026-12-25", "evening"), REATTEMPT, resend=True) == (
        GUARD_ALREADY_SCHEDULED
    )


def test_only_opt_out_skips_the_shipment_read() -> None:
    assert [needs_shipment_read(r) for r in (REATTEMPT, ADDRESS, PREPAID, RTO, OPT_OUT)] == [
        True,
        True,
        True,
        True,
        False,
    ]


def test_every_action_type_has_a_guard_rule() -> None:
    # Fail closed: a new action type must get a rule before it can be written.
    assert set(TmsActionType) == GUARDED_ACTIONS
