"""Feed NDR → NewCase: the phone becomes an HMAC, the address is not kept at all."""

import pytest

from app.integrations.tms.schemas import TmsNdr
from app.models.enums import Language, ReasonCode
from app.security.pii import hash_phone
from app.services.ndr_ingestion import new_case_from_ndr
from tests import tms_payloads as fake
from tests.factories import TEST_PII_KEY


def parse(**overrides: object) -> TmsNdr:
    return TmsNdr.model_validate(fake.ndr(**overrides))


def test_maps_the_feed_fields_onto_a_case() -> None:
    ndr = parse(
        reason_code="COD_NOT_READY",
        cod_amount=1299,
        customer={"name": "Test Name", "phone": fake.SYNTHETIC_PHONE, "preferred_language": "ta"},
        address=fake.address(city="Chennai"),
    )

    case = new_case_from_ndr(ndr, pii_hash_key=TEST_PII_KEY)

    assert (case.tms_ndr_id, case.awb, case.reason_code) == (
        fake.SYNTHETIC_NDR_ID,
        fake.SYNTHETIC_AWB,
        ReasonCode.COD_NOT_READY,
    )
    assert (case.cod_amount_inr, case.city, case.preferred_language) == (
        1299,
        "Chennai",
        Language.TA,
    )
    assert (case.customer_name, case.attempt_no, case.attempted_at) == (
        "Test Name",
        ndr.attempt_no,
        ndr.attempted_at,
    )


def test_keeps_only_a_keyed_hash_of_the_phone_and_nothing_of_the_address() -> None:
    case = new_case_from_ndr(parse(), pii_hash_key=TEST_PII_KEY)

    assert case.customer_phone_hash == hash_phone(fake.SYNTHETIC_PHONE, TEST_PII_KEY)
    stored = repr(case.model_dump())
    for private in (fake.SYNTHETIC_PHONE, fake.SYNTHETIC_LINE1, fake.SYNTHETIC_PINCODE):
        assert private not in stored


def test_an_unusable_phone_is_refused_without_echoing_it() -> None:
    ndr = parse(customer={"name": "Test Name", "phone": "12345", "preferred_language": None})

    with pytest.raises(ValueError) as caught:
        new_case_from_ndr(ndr, pii_hash_key=TEST_PII_KEY)

    assert "12345" not in str(caught.value)
