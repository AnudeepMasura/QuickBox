"""What a timeline event may carry (Phase 17, docs/10-ops-dashboard.md).

Only closed values: an action, an intent, the names of the parts collected, a pincode
check's result, an HTTP status, an error code of the TMS's shape. Never the customer's
words, name, phone, address or pincode, a TMS body, a key, or the model's reasoning, so
the timeline needs nothing from the retention job.
"""

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from app.agents.understanding import Intent, Source
from app.models.enums import CaseEventKind, CaseOutcome, EscalationReason, TmsActionType
from app.workflows.policy import PincodeResult

# The TMS's codes (NOT_FOUND, BAD_MODE) and ours (GUARD_NOT_COD, TRANSIENT).
ERROR_CODE_PATTERN = r"^[A-Z][A-Z0-9_]{0,63}$"
OTHER_ERROR_CODE = "OTHER"
_ERROR_CODE = re.compile(ERROR_CODE_PATTERN)
HTTP_STATUS_MIN = 100
HTTP_STATUS_MAX = 599

DraftPart = Literal["date", "slot", "line1", "landmark", "pincode"]


def safe_error_code(code: str | None) -> str | None:
    """`code` if it has the shape of an error code, else OTHER: never free text."""
    if code is None:
        return None
    return code if _ERROR_CODE.fullmatch(code) else OTHER_ERROR_CODE


class CaseEventDetail(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: TmsActionType | None = None
    intent: Intent | None = None
    source: Source | None = None
    parts: tuple[DraftPart, ...] | None = None
    pincode_result: PincodeResult | None = None
    http_status: int | None = Field(default=None, ge=HTTP_STATUS_MIN, le=HTTP_STATUS_MAX)
    error_code: str | None = Field(default=None, pattern=ERROR_CODE_PATTERN)
    verified: bool | None = None
    reason: EscalationReason | None = None
    outcome: CaseOutcome | None = None
    attempt: int | None = Field(default=None, ge=1)

    # Only the fields an event carries, stored and served alike: the desk reads a missing
    # field as "not carried" and refuses a null. No return annotation on purpose: with one,
    # Pydantic documents the detail as a bare object instead of these fields.
    @model_serializer(mode="wrap")
    def _carried_only(self, handler: SerializerFunctionWrapHandler):
        return {name: value for name, value in handler(self).items() if value is not None}

    def stored(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class TimelineEventOut(BaseModel):
    kind: CaseEventKind
    occurred_at: datetime
    actor: str | None  # the desk user's name, for desk actions
    detail: CaseEventDetail
