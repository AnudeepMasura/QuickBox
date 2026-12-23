"""Outbox of writes to the TMS: the double-booking guard."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampsMixin, UuidPrimaryKeyMixin, str_enum
from app.models.enums import TmsActionStatus, TmsActionType

IDEMPOTENCY_KEY_MAX_LENGTH = 128
TMS_ERROR_CODE_MAX_LENGTH = 64
LIVE_REATTEMPT_INDEX = "uq_tms_actions_live_reattempt_per_case"

_LIVE_REATTEMPT = (
    f"action_type = '{TmsActionType.REATTEMPT.value}' "
    f"AND status IN ('{TmsActionStatus.PENDING.value}', '{TmsActionStatus.SUCCEEDED.value}')"
)


class TmsAction(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    """One intended TMS write, recorded *before* the HTTP call.

    If the process crashes mid-call, the retry finds this row and re-sends the
    same Idempotency-Key, so the TMS deduplicates instead of booking twice.
    `payload` is the request body; for address updates it holds the address,
    so it is PII: never log it.
    """

    __tablename__ = "tms_actions"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        # Never double-book (R-11): at most one re-attempt per case that is
        # pending or done. A FAILED one may be replaced by a new request.
        Index(LIVE_REATTEMPT_INDEX, "case_id", unique=True, postgresql_where=text(_LIVE_REATTEMPT)),
    )

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_cases.id"), index=True)
    action_type: Mapped[TmsActionType] = mapped_column(str_enum(TmsActionType, "action_type"))
    idempotency_key: Mapped[str] = mapped_column(String(IDEMPOTENCY_KEY_MAX_LENGTH), unique=True)
    # Shape depends on action_type; validated by Pydantic before it gets here.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[TmsActionStatus] = mapped_column(
        str_enum(TmsActionStatus, "status"),
        default=TmsActionStatus.PENDING,
        server_default=TmsActionStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    last_http_status: Mapped[int | None]
    # The TMS error envelope's `error.code` (e.g. NOT_FOUND); never its message text.
    last_error_code: Mapped[str | None] = mapped_column(String(TMS_ERROR_CODE_MAX_LENGTH))
    completed_at: Mapped[datetime | None]
