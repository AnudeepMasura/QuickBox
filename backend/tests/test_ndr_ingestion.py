"""Feed NDR → NewCase: the phone becomes an HMAC, the address is not kept at all."""

import re
import uuid

import pytest

from app.integrations.tms.schemas import TmsNdr
from app.models.enums import Language, ReasonCode
from app.security.pii import evaluation_phone_domain, hash_phone
from app.services.ndr_ingestion import EVALUATION_NDR_PREFIX, new_case_from_ndr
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


TENANT = uuid.UUID("00000000-0000-4000-8000-000000000001")


def test_a_feed_case_is_not_an_evaluation_case() -> None:
    case = new_case_from_ndr(parse(), pii_hash_key=TEST_PII_KEY)

    assert (case.is_evaluation, case.eval_tenant_id) == (False, None)
    assert case.tms_ndr_id == fake.SYNTHETIC_NDR_ID
    assert case.customer_phone_hash == hash_phone(fake.SYNTHETIC_PHONE, TEST_PII_KEY)


def test_an_evaluation_case_shares_no_identifier_with_the_feed() -> None:
    # Its NDR id and phone hash can never match a real customer's (Phase 10, 15).
    case = new_case_from_ndr(parse(), pii_hash_key=TEST_PII_KEY, eval_tenant_id=TENANT)

    assert (case.is_evaluation, case.eval_tenant_id) == (True, TENANT)
    assert re.fullmatch(rf"{EVALUATION_NDR_PREFIX}[0-9a-f]{{32}}", case.tms_ndr_id)
    assert case.customer_phone_hash == hash_phone(
        fake.SYNTHETIC_PHONE, TEST_PII_KEY, domain=evaluation_phone_domain(TENANT)
    )


def test_every_evaluation_case_gets_an_ndr_id_of_its_own() -> None:
    # Phase 15: an evaluator may run the same shipment again once its conversation has
    # ended; the TMS's NDR id would then be "known" and the new conversation refused.
    first = new_case_from_ndr(parse(), pii_hash_key=TEST_PII_KEY, eval_tenant_id=TENANT)
    second = new_case_from_ndr(parse(), pii_hash_key=TEST_PII_KEY, eval_tenant_id=TENANT)

    assert first.tms_ndr_id != second.tms_ndr_id


def test_an_unusable_phone_is_refused_without_echoing_it() -> None:
    ndr = parse(customer={"name": "Test Name", "phone": "12345", "preferred_language": None})

    with pytest.raises(ValueError) as caught:
        new_case_from_ndr(ndr, pii_hash_key=TEST_PII_KEY)

    assert "12345" not in str(caught.value)
