"""The brand-policy settings (Phase 20): what the ops head reads and sends.

A brand only narrows the bot (app/workflows/brand_policy.py): no field here can turn
off STOP, the read-back before a write, the no-promise rule or the PII rules.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.case import BRAND_MAX_LENGTH
from app.models.enums import MAX_UNCLEAR_BEFORE_HAND_OFF, BrandAction, Language, Tone
from app.workflows.brand_policy import BrandPolicy


class BrandPolicyIn(BaseModel):
    """A whole policy, every setting named: a PUT replaces, it never merges."""

    model_config = ConfigDict(extra="forbid")

    brand: str = Field(min_length=1, max_length=BRAND_MAX_LENGTH)
    tone: Tone
    allowed_actions: list[BrandAction] = Field(max_length=len(BrandAction))
    languages: list[Language] = Field(min_length=1, max_length=len(Language))
    hand_off_after_unclear: int = Field(ge=1, le=MAX_UNCLEAR_BEFORE_HAND_OFF)

    @field_validator("brand")
    @classmethod
    def _a_storable_name(cls, value: str) -> str:
        # NUL, other control characters and lone surrogates would fail at the database as
        # a 500; no brand name the feed sends holds one.
        if not value.isprintable():
            raise ValueError("The brand name contains characters that cannot be stored")
        return value

    def policy(self) -> BrandPolicy:
        return BrandPolicy(
            tone=self.tone,
            allowed_actions=frozenset(self.allowed_actions),
            languages=frozenset(self.languages),
            hand_off_after_unclear=self.hand_off_after_unclear,
        )


class BrandPolicyOut(BaseModel):
    brand: str
    tone: Tone
    allowed_actions: list[BrandAction]  # sorted: the same policy always reads the same
    languages: list[Language]
    hand_off_after_unclear: int
    configured: bool  # False: nothing stored, the default applies
    updated_at: datetime | None


class BrandPolicyList(BaseModel):
    brands: list[BrandPolicyOut]
