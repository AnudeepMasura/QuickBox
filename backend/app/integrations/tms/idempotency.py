"""Deterministic Idempotency-Keys for TMS writes.

OBS (docs/03-tms-api.md, "Idempotency"): keys are global per tenant, and a reused
key replays the first response without writing, even for another shipment or
another body. So a key must change whenever the shipment, the action or the
payload changes, and must stay identical for a retry of the same intent.
"""

import hashlib
import json

from app.integrations.tms.schemas import TmsWriteRequest

# 160 bits: collisions are not a practical concern, and the key stays short.
_DIGEST_HEX_CHARS = 40


def derive_idempotency_key(*, tms_ndr_id: str, request: TmsWriteRequest) -> str:
    # The NDR id (not the AWB) because one AWB gets a new NDR per failed attempt,
    # and each attempt is a separate rescue. Hashed so the key carries no identifier.
    material = json.dumps(
        {"ndr": tms_ndr_id, "action": request.action.value, "payload": request.payload()},
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode()).hexdigest()[:_DIGEST_HEX_CHARS]
    return f"rf-{request.action.value}-{digest}"
