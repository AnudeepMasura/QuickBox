"""TMS models: parse the observed shapes, send only documented fields, hide PII in reprs."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.integrations.tms.schemas import (
    AddressRequest,
    NdrPage,
    OptOutRequest,
    PaymentModeRequest,
    PincodeCheck,
    ReattemptRequest,
    RtoRequest,
    Shipment,
    ShipmentState,
    Slot,
    TmsNdr,
    TmsWriteRequest,
)
from app.models.enums import Language, ReasonCode, TmsActionType
from tests import tms_payloads as fake

PII_VALUES = (
    fake.SYNTHETIC_NAME,
    fake.SYNTHETIC_PHONE,
    fake.SYNTHETIC_LINE1,
    fake.SYNTHETIC_PINCODE,
)


def assert_no_pii(text: str) -> None:
    leaked = [value for value in PII_VALUES if value in text]
    assert leaked == []


def assert_error_hides_input(error: ValidationError) -> None:
    # Pydantic truncates long inputs ("Synthetic Custo..."), so a search for the
    # full value alone would miss a partial leak. No input_value at all is the
    # reliable signal.
    text = str(error)
    assert "input_value" not in text
    assert_no_pii(text)


# ---------- responses ----------


def test_parses_an_ndr_in_the_observed_shape() -> None:
    parsed = TmsNdr.model_validate(fake.ndr())

    assert parsed.reason_code is ReasonCode.CUSTOMER_NOT_REACHABLE
    assert parsed.attempted_at.utcoffset() is not None
    assert parsed.customer.preferred_language is None
    assert parsed.address.landmark is None


@pytest.mark.parametrize("language", ["en", "hi", "ta", "hinglish"])
def test_accepts_every_observed_language(language: str) -> None:
    payload = fake.ndr(
        customer={"name": "x", "phone": "9800000001", "preferred_language": language}
    )

    assert TmsNdr.model_validate(payload).customer.preferred_language == Language(language)


def test_ignores_fields_the_tms_may_add_later() -> None:
    assert TmsNdr.model_validate(fake.ndr(new_tms_field="whatever")).awb == fake.SYNTHETIC_AWB


def test_rejects_an_unknown_reason_code_instead_of_guessing() -> None:
    with pytest.raises(ValidationError):
        TmsNdr.model_validate(fake.ndr(reason_code="SOMETHING_NEW"))


def test_ndr_repr_hides_customer_data() -> None:
    assert_no_pii(repr(TmsNdr.model_validate(fake.ndr())))


def test_validation_errors_do_not_echo_customer_data() -> None:
    # A missing field makes pydantic quote the whole parent object by default.
    payload = fake.ndr(customer={"name": fake.SYNTHETIC_NAME, "preferred_language": None})

    with pytest.raises(ValidationError) as caught:
        TmsNdr.model_validate(payload)

    assert_error_hides_input(caught.value)


def test_parses_an_ndr_page() -> None:
    page = NdrPage.model_validate(fake.ndr_page([fake.ndr()], total=2000, next_page=2))

    assert (len(page.data), page.total, page.next_page) == (1, 2000, 2)
    assert page.skipped == 0


def test_a_malformed_ndr_is_skipped_and_counted_not_fatal_for_its_page() -> None:
    # One bad item must not hide the other 49 from ingestion, on every poll, forever.
    good = fake.ndr(ndr_id="NDRGOOD1")
    bad = fake.ndr(ndr_id="NDRBAD1", reason_code="SOMETHING_NEW")
    no_customer = {k: v for k, v in fake.ndr(ndr_id="NDRBAD2").items() if k != "customer"}

    page = NdrPage.model_validate(fake.ndr_page([bad, good, no_customer, "not an object"]))

    assert [n.ndr_id for n in page.data] == ["NDRGOOD1"]
    assert page.skipped == 3


def test_a_page_without_a_data_list_is_still_rejected() -> None:
    with pytest.raises(ValidationError):
        NdrPage.model_validate(fake.ndr_page([]) | {"data": None})


def test_parses_the_write_response_with_a_booked_reattempt() -> None:
    state = ShipmentState.model_validate(fake.scheduled("2026-12-24", "morning"))

    assert state.next_attempt is not None
    assert (state.next_attempt.date, state.next_attempt.slot) == (date(2026, 12, 24), Slot.MORNING)


def test_parses_a_shipment_without_payment_link_and_with_an_unseen_status() -> None:
    # payment_link is absent on GET until a prepaid switch (OBS); statuses we have
    # not seen yet must not make the whole shipment unreadable.
    parsed = Shipment.model_validate(fake.shipment(status="DELIVERED"))

    assert (parsed.payment_link, parsed.status) == (None, "DELIVERED")
    assert parsed.timeline[0].event == "DELIVERY_FAILED"


def test_shipment_repr_hides_address_and_timeline_details() -> None:
    timeline = [
        {
            "at": "2026-12-23T03:06:26.811Z",
            "event": "ADDRESS_UPDATED",
            "detail": f"{fake.SYNTHETIC_LINE1}, {fake.SYNTHETIC_PINCODE}",
        }
    ]

    assert_no_pii(repr(Shipment.model_validate(fake.shipment(timeline=timeline))))


def test_parses_a_pincode_check() -> None:
    check = PincodeCheck.model_validate({"pincode": "999999", "valid": True, "serviceable": False})

    assert (check.valid, check.serviceable) == (True, False)


# ---------- requests ----------


def test_reattempt_payload_has_iso_date_and_omits_an_empty_note() -> None:
    request = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)

    assert request.payload() == {"date": "2026-12-24", "slot": "morning"}


def test_reattempt_payload_includes_a_note() -> None:
    request = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.EVENING, note="via chat")

    assert request.payload() == {"date": "2026-12-24", "slot": "evening", "note": "via chat"}


def test_reattempt_rejects_an_unknown_slot() -> None:
    with pytest.raises(ValidationError):
        ReattemptRequest.model_validate({"date": "2026-12-24", "slot": "night"})


@pytest.mark.parametrize("pincode", ["40002", "4000011", "40000a", "४००००१", " 400001"])
def test_address_requires_six_ascii_digits(pincode: str) -> None:
    # Devanagari digits match \d in both Python and Rust regex; the TMS wants ASCII.
    with pytest.raises(ValidationError):
        AddressRequest(line1="Flat 1", pincode=pincode)


def test_address_requires_line1() -> None:
    with pytest.raises(ValidationError):
        AddressRequest(line1="", pincode="560001")


def test_address_payload_omits_unset_optional_fields() -> None:
    request = AddressRequest(line1="Flat 1", pincode="560001")

    assert request.payload() == {"line1": "Flat 1", "pincode": "560001"}


def test_address_repr_and_errors_hide_customer_data() -> None:
    request = AddressRequest(
        line1=fake.SYNTHETIC_LINE1, landmark="Near Test Park", pincode=fake.SYNTHETIC_PINCODE
    )
    assert_no_pii(repr(request))

    with pytest.raises(ValidationError) as caught:
        AddressRequest(line1=fake.SYNTHETIC_LINE1, pincode=fake.SYNTHETIC_PINCODE + "0")
    assert_error_hides_input(caught.value)


def test_requests_reject_undocumented_fields() -> None:
    with pytest.raises(ValidationError):
        ReattemptRequest.model_validate({"date": "2026-12-24", "slot": "morning", "extra": 1})


@pytest.mark.parametrize(
    ("request_model", "payload"),
    [
        (PaymentModeRequest(), {"mode": "prepaid"}),
        (RtoRequest(), {}),
        (RtoRequest(reason="customer refused delivery"), {"reason": "customer refused delivery"}),
        (OptOutRequest(), {}),
    ],
)
def test_simple_write_payloads(request_model: TmsWriteRequest, payload: dict[str, Any]) -> None:
    assert request_model.payload() == payload


@pytest.mark.parametrize(
    ("request_model", "action", "endpoint"),
    [
        (
            ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING),
            TmsActionType.REATTEMPT,
            "reattempt",
        ),
        (AddressRequest(line1="Flat 1", pincode="560001"), TmsActionType.ADDRESS_UPDATE, "address"),
        (PaymentModeRequest(), TmsActionType.PAYMENT_MODE, "payment-mode"),
        (RtoRequest(), TmsActionType.RTO, "rto"),
        (OptOutRequest(), TmsActionType.OPT_OUT, "opt-out"),
    ],
)
def test_each_write_knows_its_action_and_endpoint(
    request_model: TmsWriteRequest, action: TmsActionType, endpoint: str
) -> None:
    assert (request_model.action, request_model.endpoint) == (action, endpoint)
