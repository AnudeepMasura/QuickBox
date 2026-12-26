"""Customer phone numbers: normalisation and keyed hashing.

Raw phone numbers are never stored. Recognising the same customer across
shipments (the opt-out list) uses HMAC-SHA256(PII_HASH_KEY, normalised number).
A plain SHA-256 would not do: there are only 10^10 ten-digit numbers, so an
unkeyed hash table can be reversed by brute force in minutes.
"""

import hashlib
import hmac
import re
import uuid

from pydantic import SecretStr

INDIAN_NUMBER_DIGITS = 10
_COUNTRY_CODE = "91"
_TRUNK_PREFIX = "0"
_SEPARATORS = re.compile(r"[\s\-().]")
_ASCII_DIGITS = re.compile(r"[0-9]+")

# Deliberately generic: callers may log this, and it must never contain the number.
_INVALID_PHONE = "phone number must be a 10-digit Indian number"
_EVALUATION_DOMAIN_PREFIX = b"evaluation:"


def normalize_phone(raw: str) -> str:
    """Reduce +91 / 0-prefixed / spaced spellings to the bare 10 digits."""
    compact = _SEPARATORS.sub("", raw).removeprefix("+")
    if not _ASCII_DIGITS.fullmatch(compact):
        raise ValueError(_INVALID_PHONE)

    if len(compact) == INDIAN_NUMBER_DIGITS + len(_COUNTRY_CODE) and compact.startswith(
        _COUNTRY_CODE
    ):
        compact = compact[len(_COUNTRY_CODE) :]
    elif len(compact) == INDIAN_NUMBER_DIGITS + len(_TRUNK_PREFIX) and compact.startswith(
        _TRUNK_PREFIX
    ):
        compact = compact[len(_TRUNK_PREFIX) :]

    if len(compact) != INDIAN_NUMBER_DIGITS:
        raise ValueError(_INVALID_PHONE)
    return compact


def hash_phone(raw: str, key: SecretStr, *, domain: bytes = b"") -> str:
    """Stable, keyed identifier for a customer's phone (64 lowercase hex chars).

    `domain` empty for every real customer: stored opt-out entries depend on it.
    """
    normalized = normalize_phone(raw)
    return hmac.new(
        key.get_secret_value().encode(), domain + normalized.encode(), hashlib.sha256
    ).hexdigest()


def evaluation_phone_domain(tenant_id: uuid.UUID) -> bytes:
    """The hash domain of one evaluator tenant's customers (docs/13-evaluator-api.md).

    Apart from the feed's (an evaluator's STOP never lands on a real customer's opt-out
    entry) and from every other tenant's: each sandbox tenant has a copy of the same seed
    customers, so one evaluator's STOP must not silence them for another. Fixed length
    (32 hex digits), so no two tenants' inputs can run into each other.
    """
    return _EVALUATION_DOMAIN_PREFIX + tenant_id.hex.encode() + b":"
