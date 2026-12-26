"""Phone normalisation and keyed hashing.

The opt-out list matches customers by this hash, so two spellings of the same
number MUST hash identically, or an opted-out customer gets messaged again.
All numbers below are synthetic.
"""

import hashlib
import hmac
import re

import pytest
from pydantic import SecretStr

from app.security.pii import EVALUATION_PHONE_DOMAIN, hash_phone, normalize_phone

KEY = SecretStr("unit-test-pii-hash-key-0123456789abcdef")
OTHER_KEY = SecretStr("another-unit-test-key-0123456789abcdef")
PHONE = "9876543210"


@pytest.mark.parametrize(
    "raw",
    [
        "9876543210",
        "+91 98765 43210",
        "+91-98765-43210",
        "919876543210",
        "09876543210",
        " 98765 43210 ",
    ],
)
def test_normalize_phone_reduces_indian_formats_to_ten_digits(raw: str) -> None:
    assert normalize_phone(raw) == PHONE


@pytest.mark.parametrize(
    "raw",
    ["", "12345", "98765432", "98765432101234", "phone: n/a", "+44 20 7946 0958"],
)
def test_normalize_phone_rejects_numbers_that_are_not_ten_digit_indian(raw: str) -> None:
    with pytest.raises(ValueError, match="phone"):
        normalize_phone(raw)


def test_hash_phone_is_64_lowercase_hex() -> None:
    assert re.fullmatch(r"[0-9a-f]{64}", hash_phone(PHONE, KEY))


def test_hash_phone_matches_across_formats_of_the_same_number() -> None:
    assert hash_phone("+91 98765 43210", KEY) == hash_phone(PHONE, KEY)


def test_hash_phone_differs_for_different_numbers() -> None:
    assert hash_phone("9876543211", KEY) != hash_phone(PHONE, KEY)


def test_hash_phone_depends_on_the_key() -> None:
    # Keyed (HMAC), not a bare SHA-256: 10-digit numbers are trivially brute-forced
    # from an unkeyed hash, so a leaked table must be useless without the key.
    assert hash_phone(PHONE, OTHER_KEY) != hash_phone(PHONE, KEY)


def test_feed_hashes_stay_the_plain_hmac_of_the_number() -> None:
    # Pinned: every stored opt-out entry is this value. A change here orphans them all,
    # and opted-out customers would be messaged again.
    expected = hmac.new(KEY.get_secret_value().encode(), PHONE.encode(), hashlib.sha256)

    assert hash_phone(PHONE, KEY) == expected.hexdigest()


def test_evaluation_hashes_never_match_feed_hashes() -> None:
    # Phase 10: an evaluator's STOP must never land on a real customer's opt-out entry.
    evaluation = hash_phone(PHONE, KEY, domain=EVALUATION_PHONE_DOMAIN)

    assert re.fullmatch(r"[0-9a-f]{64}", evaluation)
    assert evaluation != hash_phone(PHONE, KEY)
    assert evaluation == hash_phone("+91 98765 43210", KEY, domain=EVALUATION_PHONE_DOMAIN)


def test_hash_phone_error_message_does_not_echo_the_number() -> None:
    with pytest.raises(ValueError) as caught:
        hash_phone("98765", KEY)

    assert "98765" not in str(caught.value)
