"""When may a re-attempt be sent? The TMS itself double-books and undoes RTOs (OBS)."""

from datetime import date
from typing import Any

import pytest

from app.integrations.tms.schemas import ReattemptRequest, ShipmentState, Slot
from app.services.tms_writes import (
    GUARD_ALREADY_SCHEDULED,
    GUARD_OPTED_OUT,
    GUARD_RTO_CONFIRMED,
    reattempt_refusal,
)
from tests import tms_payloads as fake

OURS = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)


def state(**overrides: Any) -> ShipmentState:
    return ShipmentState.model_validate(fake.shipment_state(**overrides))


def booked(day: str, slot: str, **overrides: Any) -> ShipmentState:
    return ShipmentState.model_validate(fake.scheduled(day, slot, **overrides))


@pytest.mark.parametrize("resend", [False, True])
def test_an_open_ndr_may_be_booked(resend: bool) -> None:
    assert reattempt_refusal(state(), OURS, resend=resend) is None


@pytest.mark.parametrize(
    ("shipment", "refusal"),
    [
        (state(opted_out=True), GUARD_OPTED_OUT),
        (state(status="RTO_CONFIRMED"), GUARD_RTO_CONFIRMED),
        (booked("2026-12-24", "morning"), GUARD_ALREADY_SCHEDULED),
        (booked("2026-12-25", "evening"), GUARD_ALREADY_SCHEDULED),
        # Inconsistent answer: scheduled but no date. Refuse rather than guess.
        (state(status="REATTEMPT_SCHEDULED"), GUARD_ALREADY_SCHEDULED),
    ],
    ids=["opted-out", "rto", "same-slot-booked-by-someone", "other-slot", "scheduled-no-date"],
)
def test_a_first_send_is_refused_when_the_shipment_is_not_bookable(
    shipment: ShipmentState, refusal: str
) -> None:
    assert reattempt_refusal(shipment, OURS, resend=False) == refusal


def test_a_resend_proceeds_when_the_booking_on_file_is_exactly_ours() -> None:
    # Our earlier send reached the TMS but the answer was lost. Re-sending the
    # same key is a harmless replay, and marks our action as done.
    assert reattempt_refusal(booked("2026-12-24", "morning"), OURS, resend=True) is None


def test_a_resend_is_refused_when_someone_else_booked_meanwhile() -> None:
    assert (
        reattempt_refusal(booked("2026-12-25", "evening"), OURS, resend=True)
        == GUARD_ALREADY_SCHEDULED
    )


def test_a_resend_of_our_own_booking_proceeds_even_if_the_customer_opted_out_since() -> None:
    # The booking exists either way; the replay only lets our records match the TMS.
    shipment = booked("2026-12-24", "morning", opted_out=True)

    assert reattempt_refusal(shipment, OURS, resend=True) is None
