"""Brand policies (Phase 20): what the bot may do on its own for one brand's customers.

One row per configured brand; a brand without one gets `DEFAULT_BRAND_POLICY`. The
value lists are business invariants, so CHECK constraints hold them too: the opt-out
can never be listed (R-20), a bot always speaks at least one language, and a brand
cannot keep the bot guessing longer than the global limit.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger, String
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    ENUM_COLUMN_LENGTH,
    Base,
    TimestampsMixin,
    UuidPrimaryKeyMixin,
    str_enum,
)
from app.models.case import BRAND_MAX_LENGTH
from app.models.enums import MAX_UNCLEAR_BEFORE_HAND_OFF, BrandAction, Language, Tone


def _within(column: str, values: type[BrandAction] | type[Language]) -> str:
    listed = ", ".join(f"'{member.value}'" for member in values)
    return f"{column} <@ ARRAY[{listed}]::varchar[]"


class BrandPolicyRecord(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    __tablename__ = "brand_policies"
    __table_args__ = (
        CheckConstraint(_within("allowed_actions", BrandAction), name="allowed_actions_known"),
        CheckConstraint(_within("languages", Language), name="languages_known"),
        CheckConstraint("cardinality(languages) >= 1", name="speaks_a_language"),
        CheckConstraint(
            f"hand_off_after_unclear BETWEEN 1 AND {MAX_UNCLEAR_BEFORE_HAND_OFF}",
            name="hand_off_within_global_limit",
        ),
    )

    brand: Mapped[str] = mapped_column(String(BRAND_MAX_LENGTH), unique=True)
    tone: Mapped[Tone] = mapped_column(str_enum(Tone, "tone"))
    allowed_actions: Mapped[list[str]] = mapped_column(ARRAY(String(ENUM_COLUMN_LENGTH)))
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(ENUM_COLUMN_LENGTH)))
    hand_off_after_unclear: Mapped[int] = mapped_column(SmallInteger)
    # Who changed it last (the audit trail); staff, never a customer.
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ops_users.id"))
