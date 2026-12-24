"""Pydantic models for the Dellivery TMS API.

Every field is DOC or OBS in docs/03-tms-api.md; nothing here is guessed.
Responses ignore unknown fields (the TMS may add some later). Requests send
exactly the documented fields and refuse anything else.

Customer data (names, phones, address parts, timeline details) is hidden from
reprs and validation errors, because both end up in logs and tracebacks.
"""

import datetime as dt
from enum import StrEnum
from typing import Any, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.models.enums import Language, ReasonCode, TmsActionType

# ASCII only: `\d` also matches Devanagari and other Unicode digits.
PINCODE_PATTERN = r"^[0-9]{6}$"
# Our own cap for free text we send. The TMS limit is unknown; it copies these
# into the shipment timeline.
FREE_TEXT_MAX_LENGTH = 200
CITY_MAX_LENGTH = 100

# Shipment statuses observed so far. Kept as plain strings on the models so an
# unseen status does not make a whole shipment unreadable.
STATUS_NDR = "NDR"
STATUS_REATTEMPT_SCHEDULED = "REATTEMPT_SCHEDULED"
STATUS_RTO_CONFIRMED = "RTO_CONFIRMED"
# payment_mode values seen so far (OBS); a prepaid switch moves COD → PREPAID_PENDING.
PAYMENT_MODE_COD = "COD"
PAYMENT_MODE_PREPAID_PENDING = "PREPAID_PENDING"


class Slot(StrEnum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


class _TmsResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class TmsCustomer(_TmsResponse):
    name: str = Field(repr=False)
    phone: str = Field(repr=False)
    preferred_language: Language | None


class TmsAddress(_TmsResponse):
    line1: str = Field(repr=False)
    # Absent until an address write sets it (OBS).
    landmark: str | None = Field(default=None, repr=False)
    city: str
    pincode: str = Field(repr=False)


class TmsItem(_TmsResponse):
    sku: str
    name: str
    qty: int


class TmsNdr(_TmsResponse):
    ndr_id: str
    awb: str
    brand: str
    reason_code: ReasonCode
    courier_remark: str
    attempt_no: int
    attempted_at: AwareDatetime
    payment_mode: str
    cod_amount: int
    customer: TmsCustomer
    address: TmsAddress
    items: list[TmsItem]


class NdrPage(_TmsResponse):
    data: list[TmsNdr]
    page: int
    per_page: int
    total: int
    next_page: int | None
    # Items that failed validation and were dropped. One malformed NDR must not
    # hide the rest of its page from ingestion on every poll. Counted, never logged
    # (the item may hold a phone or an address).
    skipped: int = 0

    @model_validator(mode="before")
    @classmethod
    def _drop_malformed_items(cls, raw: Any) -> Any:
        if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
            return raw  # the envelope itself is wrong: let normal validation reject it
        valid: list[TmsNdr] = []
        for item in raw["data"]:
            try:
                valid.append(TmsNdr.model_validate(item))
            except ValidationError:
                continue
        return {**raw, "data": valid, "skipped": len(raw["data"]) - len(valid)}


class NextAttempt(_TmsResponse):
    date: dt.date
    slot: Slot


class TimelineEvent(_TmsResponse):
    at: AwareDatetime
    event: str
    # ADDRESS_UPDATED quotes the new line1 and pincode (OBS).
    detail: str = Field(repr=False)


class ShipmentState(_TmsResponse):
    """The body every write endpoint returns (OBS)."""

    awb: str
    status: str
    next_attempt: NextAttempt | None
    address: TmsAddress
    payment_mode: str
    # Always present on write responses; on GET only after a prepaid switch.
    payment_link: str | None = None
    opted_out: bool


class Shipment(ShipmentState):
    """GET /v1/shipments/{awb}."""

    brand: str
    cod_amount: int
    timeline: list[TimelineEvent]


class PincodeCheck(_TmsResponse):
    pincode: str
    valid: bool
    serviceable: bool


# ---------- write requests ----------


class TmsWriteRequest(BaseModel):
    """Base for the documented write bodies. `endpoint` is the path after /v1/shipments/{awb}/."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    action: ClassVar[TmsActionType]
    endpoint: ClassVar[str]

    def payload(self) -> dict[str, Any]:
        # Optional fields the caller left out are not sent at all (OBS: all optional).
        return self.model_dump(mode="json", exclude_none=True)


class ReattemptRequest(TmsWriteRequest):
    action: ClassVar[TmsActionType] = TmsActionType.REATTEMPT
    endpoint: ClassVar[str] = "reattempt"

    date: dt.date
    slot: Slot
    note: str | None = Field(default=None, max_length=FREE_TEXT_MAX_LENGTH)


class AddressRequest(TmsWriteRequest):
    action: ClassVar[TmsActionType] = TmsActionType.ADDRESS_UPDATE
    endpoint: ClassVar[str] = "address"

    line1: str = Field(min_length=1, max_length=FREE_TEXT_MAX_LENGTH, repr=False)
    landmark: str | None = Field(default=None, max_length=FREE_TEXT_MAX_LENGTH, repr=False)
    # Optional: when omitted the TMS keeps the shipment's current city (OBS).
    city: str | None = Field(default=None, max_length=CITY_MAX_LENGTH)
    pincode: str = Field(pattern=PINCODE_PATTERN, repr=False)


class PaymentModeRequest(TmsWriteRequest):
    action: ClassVar[TmsActionType] = TmsActionType.PAYMENT_MODE
    endpoint: ClassVar[str] = "payment-mode"

    mode: Literal["prepaid"] = "prepaid"  # the only mode the TMS accepts (OBS: BAD_MODE)


class RtoRequest(TmsWriteRequest):
    action: ClassVar[TmsActionType] = TmsActionType.RTO
    endpoint: ClassVar[str] = "rto"

    reason: str | None = Field(default=None, max_length=FREE_TEXT_MAX_LENGTH)


class OptOutRequest(TmsWriteRequest):
    action: ClassVar[TmsActionType] = TmsActionType.OPT_OUT
    endpoint: ClassVar[str] = "opt-out"
