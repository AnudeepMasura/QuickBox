"""Validated input for creating a case.

NDR ingestion (Phase 4) builds this from the TMS payload *after* hashing the
phone; the raw phone and the address never reach this model.
"""

import uuid

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.base import PHONE_HASH_PATTERN, POSTGRES_INT_MAX
from app.models.case import (
    BRAND_MAX_LENGTH,
    CITY_MAX_LENGTH,
    CUSTOMER_NAME_MAX_LENGTH,
    PAYMENT_MODE_MAX_LENGTH,
    REMARK_MAX_LENGTH,
    TMS_ID_MAX_LENGTH,
)
from app.models.enums import Language, ReasonCode


class NewCase(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        # A stray `customer_phone` / `address` key is a bug, not data to drop silently.
        extra="forbid",
        # Error messages get logged; never echo the rejected (possibly PII) value.
        hide_input_in_errors=True,
    )

    tms_ndr_id: str = Field(min_length=1, max_length=TMS_ID_MAX_LENGTH)
    awb: str = Field(min_length=1, max_length=TMS_ID_MAX_LENGTH)
    brand: str = Field(min_length=1, max_length=BRAND_MAX_LENGTH)
    reason_code: ReasonCode
    courier_remark: str = Field(max_length=REMARK_MAX_LENGTH)
    attempt_no: int = Field(ge=1, le=POSTGRES_INT_MAX)
    attempted_at: AwareDatetime
    payment_mode: str = Field(min_length=1, max_length=PAYMENT_MODE_MAX_LENGTH)
    cod_amount_inr: int = Field(ge=0, le=POSTGRES_INT_MAX)
    city: str = Field(min_length=1, max_length=CITY_MAX_LENGTH)
    preferred_language: Language | None
    customer_name: str = Field(min_length=1, max_length=CUSTOMER_NAME_MAX_LENGTH, repr=False)
    customer_phone_hash: str = Field(pattern=PHONE_HASH_PATTERN, repr=False)
    # Only the evaluator API sets them (Phase 10, 15): the tenant whose TMS key the
    # case's every call uses.
    is_evaluation: bool = False
    eval_tenant_id: uuid.UUID | None = None

    @field_validator("*", mode="after")
    @classmethod
    def _reject_nul_characters(cls, value: object) -> object:
        # PostgreSQL text cannot hold NUL; fail here, not as a driver error at INSERT.
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("must not contain NUL characters")
        return value

    @model_validator(mode="after")
    def _a_tenant_case_is_an_evaluation_case(self) -> "NewCase":
        if self.eval_tenant_id is not None and not self.is_evaluation:
            raise ValueError("a case of an evaluator tenant must be an evaluation case")
        return self
