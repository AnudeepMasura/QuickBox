"""Idempotency-Keys for TMS writes: one per (NDR, action, intent).

OBS (docs/03-tms-api.md, "Idempotency"): keys are global per tenant, and a reused
key replays the first answer without writing, even for another shipment or body.

An *intent* is one decision to write, identified by the caller (in Phase 6: the
customer's confirming message). Retrying that intent re-sends the same key; a new
decision gets a new key even when its content repeats an earlier one (address
A → B → A must write A again). The payload is deliberately left out: an intent
reused with another payload then hits the same outbox key and fails loudly
(IdempotencyKeyReuseError) instead of writing something nobody confirmed.
"""

import hashlib
import json

from app.models.enums import TmsActionType

# 160 bits: collisions are not a practical concern, and the key stays short.
_DIGEST_HEX_CHARS = 40
INTENT_ID_MAX_LENGTH = 128


def derive_idempotency_key(*, tms_ndr_id: str, action: TmsActionType, intent_id: str) -> str:
    if not 1 <= len(intent_id) <= INTENT_ID_MAX_LENGTH:
        raise ValueError(f"intent_id must be 1-{INTENT_ID_MAX_LENGTH} characters")
    # The NDR id (not the AWB) because one AWB gets a new NDR per failed attempt,
    # and each attempt is a separate rescue. Hashed so the key carries no identifier.
    material = json.dumps(
        {"ndr": tms_ndr_id, "action": action.value, "intent": intent_id},
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode()).hexdigest()[:_DIGEST_HEX_CHARS]
    return f"rf-{action.value}-{digest}"
