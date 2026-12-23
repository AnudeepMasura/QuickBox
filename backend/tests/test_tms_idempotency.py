"""Idempotency keys: same intent → same key; anything different → a different key.

OBS: the TMS keys are global per tenant. A key reused on another shipment, or
with another body, replays the first response and silently skips the write.
"""

from datetime import date

from app.integrations.tms.idempotency import derive_idempotency_key
from app.integrations.tms.schemas import OptOutRequest, ReattemptRequest, RtoRequest, Slot
from app.models.tms_action import IDEMPOTENCY_KEY_MAX_LENGTH

NDR_A = "TSN0A0000001"
NDR_B = "TSN0A0000002"
TOMORROW_MORNING = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)


def test_same_intent_gives_the_same_key() -> None:
    # A retry after a crash must re-send the key the TMS already saw.
    again = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.MORNING)

    assert derive_idempotency_key(tms_ndr_id=NDR_A, request=TOMORROW_MORNING) == (
        derive_idempotency_key(tms_ndr_id=NDR_A, request=again)
    )


def test_a_different_shipment_gets_a_different_key() -> None:
    assert derive_idempotency_key(tms_ndr_id=NDR_A, request=TOMORROW_MORNING) != (
        derive_idempotency_key(tms_ndr_id=NDR_B, request=TOMORROW_MORNING)
    )


def test_a_different_payload_gets_a_different_key() -> None:
    evening = ReattemptRequest(date=date(2026, 12, 24), slot=Slot.EVENING)

    assert derive_idempotency_key(tms_ndr_id=NDR_A, request=TOMORROW_MORNING) != (
        derive_idempotency_key(tms_ndr_id=NDR_A, request=evening)
    )


def test_different_actions_with_identical_bodies_get_different_keys() -> None:
    # RTO and opt-out can both send {}.
    assert derive_idempotency_key(tms_ndr_id=NDR_A, request=RtoRequest()) != (
        derive_idempotency_key(tms_ndr_id=NDR_A, request=OptOutRequest())
    )


def test_key_fits_the_column_and_does_not_expose_the_ndr_id() -> None:
    key = derive_idempotency_key(tms_ndr_id=NDR_A, request=TOMORROW_MORNING)

    assert len(key) <= IDEMPOTENCY_KEY_MAX_LENGTH
    assert NDR_A not in key
    assert key.startswith("rf-reattempt-")
