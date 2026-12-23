"""Idempotency keys: one key per (NDR, action, intent); a retry of the intent reuses it.

OBS: the TMS keys are global per tenant. A key reused on another shipment, or
with another body, replays the first answer and silently skips the write.
An *intent* is one decision to write (in Phase 6: the customer's confirming
"yes" message). The payload is deliberately not in the key: an intent reused
with a different payload then collides in the outbox and fails loudly
(IdempotencyKeyReuseError) instead of writing silently.
"""

import pytest

from app.integrations.tms.idempotency import derive_idempotency_key
from app.models.enums import TmsActionType
from app.models.tms_action import IDEMPOTENCY_KEY_MAX_LENGTH

NDR_A = "TSN0A0000001"
NDR_B = "TSN0A0000002"
REATTEMPT = TmsActionType.REATTEMPT
ADDRESS = TmsActionType.ADDRESS_UPDATE


def key(ndr: str = NDR_A, action: TmsActionType = REATTEMPT, intent: str = "msg-1") -> str:
    return derive_idempotency_key(tms_ndr_id=ndr, action=action, intent_id=intent)


def test_a_retry_of_the_same_intent_gives_the_same_key() -> None:
    assert key() == key()


def test_a_different_shipment_gets_a_different_key() -> None:
    assert key(ndr=NDR_A) != key(ndr=NDR_B)


def test_a_new_intent_gets_a_new_key_even_with_identical_content() -> None:
    # Address A → B → A: the third change is a new decision and must be written,
    # not answered with the replay of the first.
    assert key(action=ADDRESS, intent="msg-1") != key(action=ADDRESS, intent="msg-3")


def test_different_actions_of_one_intent_get_different_keys() -> None:
    assert key(action=TmsActionType.RTO) != key(action=TmsActionType.OPT_OUT)


def test_key_fits_the_column_and_exposes_no_identifier() -> None:
    derived = key(intent="message-123")

    assert len(derived) <= IDEMPOTENCY_KEY_MAX_LENGTH
    assert NDR_A not in derived
    assert "message-123" not in derived
    assert derived.startswith("rf-reattempt-")


@pytest.mark.parametrize("intent", ["", "x" * 129])
def test_an_intent_id_must_be_given_and_reasonable(intent: str) -> None:
    with pytest.raises(ValueError, match="intent_id"):
        key(intent=intent)
