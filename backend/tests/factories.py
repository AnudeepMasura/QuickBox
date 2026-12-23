"""Synthetic test data. Nothing here is a real customer, phone or credential."""

from datetime import UTC, datetime
from itertools import count
from typing import Any

from pydantic import SecretStr

from app.models import NdrCase
from app.models.enums import Language, ReasonCode
from app.schemas.cases import NewCase
from app.security.pii import hash_phone

TEST_PII_KEY = SecretStr("factory-pii-hash-key-not-a-real-secret-0123")
FIXED_ATTEMPT_TIME = datetime(2026, 12, 23, 6, 30, tzinfo=UTC)

_sequence = count(1)


def synthetic_phone_hash(n: int) -> str:
    return hash_phone(f"98{n:08d}", TEST_PII_KEY)


def make_new_case(**overrides: Any) -> NewCase:
    n = next(_sequence)
    values: dict[str, Any] = {
        "tms_ndr_id": f"NDRTEST{n:06d}",
        "awb": f"AWBTEST{n:08d}",
        "brand": "Test Brand",
        "reason_code": ReasonCode.CUSTOMER_NOT_REACHABLE,
        "courier_remark": "Phone switched off, no answer at door",
        "attempt_no": 1,
        "attempted_at": FIXED_ATTEMPT_TIME,
        "payment_mode": "COD",
        "cod_amount_inr": 899,
        "city": "Pune",
        "preferred_language": Language.EN,
        "customer_name": "Test Customer",
        "customer_phone_hash": synthetic_phone_hash(n),
    }
    values.update(overrides)
    return NewCase(**values)


def make_case(**overrides: Any) -> NdrCase:
    """ORM row built from a valid NewCase, then overridden (may be invalid on purpose)."""
    return NdrCase(**(make_new_case().model_dump() | overrides))
