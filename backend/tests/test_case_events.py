"""The shipment timeline (Phase 17): what an event may carry, and the pure helpers behind it."""

import datetime as dt

import pytest
from pydantic import ValidationError

from app.agents.understanding import Intent, Source
from app.integrations.tms.schemas import (
    AddressRequest,
    NextAttempt,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
    ShipmentState,
    TmsAddress,
    TmsWriteRequest,
)
from app.models.enums import CaseOutcome, EscalationReason, TmsActionType
from app.schemas.case_events import OTHER_ERROR_CODE, CaseEventDetail, safe_error_code
from app.services.tms_writes import write_verified
from app.workflows.policy import PincodeResult
from app.workflows.state import Draft, collected_parts

DATE = dt.date(2026, 12, 24)


def shipment(**changes: object) -> ShipmentState:
    values: dict[str, object] = {
        "awb": "TST000000001",
        "status": "NDR",
        "next_attempt": None,
        "address": TmsAddress(line1="House 1", landmark=None, city="Testpur", pincode="799034"),
        "payment_mode": "COD",
        "opted_out": False,
    }
    return ShipmentState.model_validate(values | changes)


# ---------- what an event may carry ----------


def test_a_detail_takes_only_its_own_fields() -> None:
    with pytest.raises(ValidationError):
        CaseEventDetail.model_validate({"text": "the customer's words"})


def test_a_detail_takes_no_free_text_as_an_error_code() -> None:
    with pytest.raises(ValidationError):
        CaseEventDetail(error_code="pincode 799034 refused")


def test_a_detail_takes_only_known_values() -> None:
    with pytest.raises(ValidationError):
        CaseEventDetail.model_validate({"intent": "tell me a secret"})


def test_a_detail_is_stored_without_its_empty_fields() -> None:
    detail = CaseEventDetail(
        action=TmsActionType.REATTEMPT,
        intent=Intent.RESCHEDULE,
        source=Source.RULES,
        parts=("date", "slot"),
        pincode_result=PincodeResult.INVALID,
        http_status=500,
        error_code="TRANSIENT",
        verified=True,
        reason=EscalationReason.NO_REPLY,
        outcome=CaseOutcome.REATTEMPT_BOOKED,
        attempt=2,
    )

    assert CaseEventDetail(action=TmsActionType.RTO).stored() == {"action": "rto"}
    assert CaseEventDetail.model_validate(detail.stored()) == detail


@pytest.mark.parametrize(
    ("code", "stored"),
    [
        ("NOT_FOUND", "NOT_FOUND"),
        ("GUARD_NOT_COD", "GUARD_NOT_COD"),
        ("TRANSIENT", "TRANSIENT"),
        ("pincode 799034 refused", OTHER_ERROR_CODE),
        ("Bad_Code", OTHER_ERROR_CODE),
        ("A" * 65, OTHER_ERROR_CODE),
        (None, None),
    ],
)
def test_only_codes_of_the_tms_shape_are_kept(code: str | None, stored: str | None) -> None:
    assert safe_error_code(code) == stored


# ---------- details collected ----------


def test_the_parts_collected_are_the_new_and_the_changed_ones() -> None:
    before = Draft(action=TmsActionType.REATTEMPT, date=DATE)
    after = Draft(action=TmsActionType.REATTEMPT, date=DATE + dt.timedelta(days=1), slot="evening")

    assert collected_parts(before, after) == ("date", "slot")


def test_nothing_is_collected_when_parts_stay_or_are_cleared() -> None:
    draft = Draft(action=TmsActionType.ADDRESS_UPDATE, line1="House 1", pincode="799034")

    assert collected_parts(draft, draft) == ()
    assert collected_parts(draft, Draft()) == ()


def test_address_parts_are_named_never_their_values() -> None:
    after = Draft(
        action=TmsActionType.ADDRESS_UPDATE,
        line1="House 1",
        landmark="Near the well",
        pincode="799034",
    )

    assert collected_parts(Draft(), after) == ("line1", "landmark", "pincode")


# ---------- write verification ----------


@pytest.mark.parametrize(
    ("request_", "answer", "verified"),
    [
        (
            ReattemptRequest(date=DATE, slot="evening"),
            shipment(next_attempt=NextAttempt(date=DATE, slot="evening")),
            True,
        ),
        (
            ReattemptRequest(date=DATE, slot="evening"),
            shipment(next_attempt=NextAttempt(date=DATE, slot="morning")),
            False,
        ),
        (RtoRequest(), shipment(status="RTO_CONFIRMED"), True),
        (RtoRequest(), shipment(), False),
        (PaymentModeRequest(), shipment(payment_mode="PREPAID_PENDING"), True),
        (PaymentModeRequest(), shipment(), False),
        (OptOutRequest(), shipment(opted_out=True), True),
        (OptOutRequest(), shipment(), False),
        (
            AddressRequest(line1="House 2", landmark="Near the well", pincode="799035"),
            shipment(
                address=TmsAddress(
                    line1="House 2", landmark="Near the well", city="Testpur", pincode="799035"
                )
            ),
            True,
        ),
        (
            AddressRequest(line1="House 2", pincode="799035"),
            shipment(),
            False,
        ),
    ],
    ids=[
        "reattempt",
        "reattempt-other-slot",
        "rto",
        "rto-not-shown",
        "prepaid",
        "prepaid-not-shown",
        "opt-out",
        "opt-out-not-shown",
        "address",
        "address-not-shown",
    ],
)
def test_a_write_is_verified_against_the_tms_answer(
    request_: TmsWriteRequest, answer: ShipmentState, verified: bool
) -> None:
    assert write_verified(answer, request_) is verified
