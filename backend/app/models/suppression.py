"""Customers who opted out (STOP). Checked before every outbound message (R-20)."""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    PHONE_HASH_LENGTH,
    Base,
    CreatedAtMixin,
    UuidPrimaryKeyMixin,
    phone_hash_check,
)


class Suppression(UuidPrimaryKeyMixin, CreatedAtMixin, Base):
    """Keyed by customer (phone HMAC), not by shipment.

    The TMS opt-out is per AWB, but "never message them again" (CALL:25) must
    also cover the customer's future shipments.
    """

    __tablename__ = "suppressions"
    __table_args__ = (CheckConstraint(phone_hash_check("phone_hash"), name="phone_hash_is_hmac"),)

    phone_hash: Mapped[str] = mapped_column(String(PHONE_HASH_LENGTH), unique=True)
    source_case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ndr_cases.id"))
