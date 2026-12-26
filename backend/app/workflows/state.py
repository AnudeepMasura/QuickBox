"""A conversation's flow state, stored on `conversations` (stage, draft, unclear_count)."""

import datetime as dt

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.integrations.tms.schemas import Slot
from app.models.enums import ConversationStage, Language, TmsActionType


class Draft(BaseModel):
    """The change being collected, read back or written.

    Holds the address being confirmed (JSONB). The customer's message holding it
    is stored anyway, and the draft is cleared once the write is done.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    action: TmsActionType | None = None
    date: dt.date | None = None
    slot: Slot | None = None
    line1: str | None = Field(default=None, repr=False)
    landmark: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)
    # Set when the write is decided: the id of the message that decided it. Every
    # retry of the write reuses it, so the TMS only ever sees one Idempotency-Key.
    intent_id: str | None = None
    submitted_at: AwareDatetime | None = None
    # The bot message that read this change back. Only a customer message after it
    # (a higher id) can confirm it: a "yes" typed before the read-back arrived
    # answered something else (R-15).
    read_back_id: int | None = Field(default=None, ge=1)


class ConversationState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: ConversationStage = ConversationStage.OPEN
    draft: Draft = Draft()
    # The language the bot replies in: the customer's own, once they wrote (R-02).
    language: Language
    # Unclear messages in a row; the second one goes to the desk.
    unclear_count: int = Field(default=0, ge=0)
    # Pincode checks the TMS was asked for in this conversation (policy.MAX_PINCODE_CHECKS).
    # Outside the draft on purpose: a "no" or a new topic resets the draft, never this.
    pincode_checks: int = Field(default=0, ge=0)


# The parts of a change the customer gives, in the order a read-back names them.
DRAFT_PARTS = ("date", "slot", "line1", "landmark", "pincode")


def collected_parts(before: Draft, after: Draft) -> tuple[str, ...]:
    """The names of the parts `after` holds that are new or changed since `before`.

    Names only: the timeline never stores the values (an address, a pincode).
    """
    return tuple(
        part
        for part in DRAFT_PARTS
        if getattr(after, part) is not None and getattr(after, part) != getattr(before, part)
    )
