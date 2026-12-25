"""The pilot pack's gold conversations (sample_conversations.jsonl) as models.

Customer-shaped data: what the customer wrote and the address fields stay out of
repr and validation errors. Field meanings: docs/02-pilot-data.md.
"""

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.agents.understanding import Intent
from app.integrations.tms.schemas import Slot
from app.models.enums import Language, ReasonCode


class GoldAction(StrEnum):
    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    OPT_OUT = "opt_out"
    NO_REPLY = "no_reply"
    CLOSE_POLITELY = "close_politely"
    REDIRECT = "redirect"
    NO_PROMISE = "no_promise"


# 224 of the pilot's 300 conversations expect exactly one TMS write; the rest none.
WRITE_ACTIONS = frozenset(
    {
        GoldAction.REATTEMPT,
        GoldAction.ADDRESS_UPDATE,
        GoldAction.PREPAID,
        GoldAction.RTO,
        GoldAction.OPT_OUT,
    }
)

# Actions whose last turn is the customer's "yes" to our read-back.
CONFIRMED_ACTIONS = frozenset(
    {GoldAction.REATTEMPT, GoldAction.ADDRESS_UPDATE, GoldAction.PREPAID, GoldAction.RTO}
)
# What the customer's first message asks for (no_reply has no message).
FIRST_INTENT = {
    GoldAction.REATTEMPT: Intent.RESCHEDULE,
    GoldAction.ADDRESS_UPDATE: Intent.ADDRESS_CHANGE,
    GoldAction.PREPAID: Intent.PAY_ONLINE,
    GoldAction.RTO: Intent.RETURN_ORDER,
    GoldAction.OPT_OUT: Intent.OPT_OUT,
    GoldAction.CLOSE_POLITELY: Intent.ABUSE,
    GoldAction.REDIRECT: Intent.OFF_TOPIC,
    GoldAction.NO_PROMISE: Intent.ASKS_DISCOUNT_OR_REFUND,
}


class Gold(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)

    action: GoldAction
    day_offset: int | None = None
    slot: Slot | None = None
    line1: str | None = Field(default=None, repr=False)
    landmark: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)
    must_reject_pincode: str | None = Field(default=None, repr=False)


class GoldConversation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)

    conversation_id: str
    brand: str
    city: str
    language: Language
    reason_code: ReasonCode
    # Empty: the customer never replies.
    customer_turns: list[str] = Field(repr=False)
    gold: Gold


def load_gold(path: Path) -> list[GoldConversation]:
    with path.open(encoding="utf-8") as lines:
        return [GoldConversation.model_validate_json(line) for line in lines if line.strip()]
