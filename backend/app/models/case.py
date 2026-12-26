"""One row per NDR event received from the TMS."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    PHONE_HASH_LENGTH,
    Base,
    TimestampsMixin,
    UuidPrimaryKeyMixin,
    phone_hash_check,
    str_enum,
)
from app.models.enums import CaseOutcome, CaseStatus, Language, ReasonCode

TMS_ID_MAX_LENGTH = 64
BRAND_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 200
PAYMENT_MODE_MAX_LENGTH = 16
CITY_MAX_LENGTH = 100
CUSTOMER_NAME_MAX_LENGTH = 200

_CLOSED = f"(status = '{CaseStatus.CLOSED.value}')"


class NdrCase(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    """A failed delivery we try to rescue.

    PII policy (docs/05-data-model.md): the customer's name is stored (chat
    greeting, desk view) but never sent to the LLM; the phone is stored only as
    an HMAC; the address is not stored at all, because the TMS shipment is
    re-read right before any address write.
    """

    __tablename__ = "ndr_cases"
    __table_args__ = (
        CheckConstraint("attempt_no >= 1", name="attempt_no_positive"),
        CheckConstraint("cod_amount_inr >= 0", name="cod_amount_not_negative"),
        CheckConstraint(
            phone_hash_check("customer_phone_hash"), name="customer_phone_hash_is_hmac"
        ),
        # A closed case always records how and when it ended; an open one has no outcome.
        CheckConstraint(f"{_CLOSED} = (outcome IS NOT NULL)", name="outcome_iff_closed"),
        CheckConstraint(f"{_CLOSED} = (closed_at IS NOT NULL)", name="closed_at_iff_closed"),
        # Retention only ever touches a closed case (app/services/retention.py).
        CheckConstraint(
            "personal_data_removed_at IS NULL OR closed_at IS NOT NULL",
            name="personal_data_removed_only_when_closed",
        ),
        # Phase 15: the tenant picks the TMS key of every call the case makes.
        CheckConstraint(
            "eval_tenant_id IS NULL OR is_evaluation", name="tenant_case_is_evaluation"
        ),
        # Two live conversations on one shipment could each confirm a re-attempt: an
        # evaluator who starts the same AWB again gets the open one back.
        Index(
            "uq_ndr_cases_open_evaluation_shipment",
            "eval_tenant_id",
            "awb",
            unique=True,
            postgresql_where=text(f"eval_tenant_id IS NOT NULL AND NOT {_CLOSED}"),
        ),
    )

    # Polling and the webhook can deliver the same NDR twice; uniqueness here
    # is what keeps it one case.
    tms_ndr_id: Mapped[str] = mapped_column(String(TMS_ID_MAX_LENGTH), unique=True)
    awb: Mapped[str] = mapped_column(String(TMS_ID_MAX_LENGTH), index=True)
    brand: Mapped[str] = mapped_column(String(BRAND_MAX_LENGTH))
    reason_code: Mapped[ReasonCode] = mapped_column(str_enum(ReasonCode, "reason_code"))
    courier_remark: Mapped[str] = mapped_column(String(REMARK_MAX_LENGTH))
    attempt_no: Mapped[int]
    attempted_at: Mapped[datetime]
    # Stored as the TMS reports it ("COD" for every pilot NDR); no CHECK, since
    # the full value set is not documented.
    payment_mode: Mapped[str] = mapped_column(String(PAYMENT_MODE_MAX_LENGTH))
    cod_amount_inr: Mapped[int]
    city: Mapped[str] = mapped_column(String(CITY_MAX_LENGTH))
    preferred_language: Mapped[Language | None] = mapped_column(
        str_enum(Language, "preferred_language")
    )
    customer_name: Mapped[str] = mapped_column(String(CUSTOMER_NAME_MAX_LENGTH))
    customer_phone_hash: Mapped[str] = mapped_column(String(PHONE_HASH_LENGTH), index=True)

    status: Mapped[CaseStatus] = mapped_column(
        str_enum(CaseStatus, "status"),
        default=CaseStatus.PENDING,
        server_default=CaseStatus.PENDING.value,
        index=True,
    )
    outcome: Mapped[CaseOutcome | None] = mapped_column(str_enum(CaseOutcome, "outcome"))
    closed_at: Mapped[datetime | None]
    # When retention removed the name, the remark and the message text (docs/05).
    personal_data_removed_at: Mapped[datetime | None]
    # Created through the evaluator API: never one of the TMS feed's cases
    # (docs/13-evaluator-api.md).
    is_evaluation: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Phase 15: the evaluator tenant whose own TMS key every read and write of this case
    # uses. None: the feed's key (TMS_API_KEY); Phase 10's evaluator cases have none too.
    eval_tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("eval_tenants.id"), index=True
    )
