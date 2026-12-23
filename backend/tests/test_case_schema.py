from datetime import datetime

import pytest
from pydantic import ValidationError

from tests.factories import make_new_case


def test_valid_case_is_accepted() -> None:
    case = make_new_case()

    assert case.attempt_no == 1


def test_attempt_time_must_carry_a_timezone() -> None:
    # A naive time is ambiguous between UTC and IST, the exact bug class that
    # books re-attempts on the wrong day.
    with pytest.raises(ValidationError, match="attempted_at"):
        make_new_case(attempted_at=datetime(2026, 12, 23, 6, 30))


def test_raw_phone_number_is_rejected_as_phone_hash() -> None:
    with pytest.raises(ValidationError, match="customer_phone_hash"):
        make_new_case(customer_phone_hash="9876543210")


def test_validation_errors_do_not_echo_rejected_values() -> None:
    # Validation errors get logged; a rejected raw phone must not ride along.
    with pytest.raises(ValidationError) as caught:
        make_new_case(customer_phone_hash="9876543210")

    assert "9876543210" not in str(caught.value)


def test_unknown_fields_are_rejected() -> None:
    # The TMS payload carries the raw phone and address; they must not slip
    # through into storage by accident.
    with pytest.raises(ValidationError, match="customer_phone"):
        make_new_case(customer_phone="9876543210")


def test_attempt_number_starts_at_one() -> None:
    with pytest.raises(ValidationError, match="attempt_no"):
        make_new_case(attempt_no=0)


@pytest.mark.parametrize("field", ["attempt_no", "cod_amount_inr"])
def test_integers_must_fit_a_postgres_integer_column(field: str) -> None:
    # Fail here with a clean validation error, not later as a database error.
    with pytest.raises(ValidationError, match=field):
        make_new_case(**{field: 2**31})


@pytest.mark.parametrize("field", ["brand", "courier_remark", "city", "customer_name"])
def test_text_with_nul_characters_is_rejected(field: str) -> None:
    # PostgreSQL text cannot store NUL; the INSERT would fail with a driver error.
    with pytest.raises(ValidationError, match=field):
        make_new_case(**{field: "abc\x00def"})


def test_customer_name_is_hidden_from_repr() -> None:
    case = make_new_case(customer_name="Synthetic Person")

    assert "Synthetic Person" not in repr(case)
    assert "Synthetic Person" not in str(case)
