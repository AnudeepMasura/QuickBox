"""A brand's policy (Phase 20): what the bot may do on its own for the brand's customers.

A brand can only narrow the bot. An action or a language its policy leaves out goes to
a person (the ops desk), and it may hand off sooner after a message not understood.
Global safety is never a brand setting, so no policy can change it: STOP is honoured
(R-20), nothing is promised (R-21), every write is read back and confirmed (R-15),
abuse ends politely (R-22), and no phone number or address reaches the LLM (R-24).

Pure data: the conversation policy takes it as an argument, so every rule is a unit test.
"""

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    MAX_UNCLEAR_BEFORE_HAND_OFF,
    BrandAction,
    Language,
    TmsActionType,
    Tone,
)

_BRAND_ACTION: dict[TmsActionType, BrandAction] = {
    TmsActionType.REATTEMPT: BrandAction.REATTEMPT,
    TmsActionType.ADDRESS_UPDATE: BrandAction.ADDRESS_UPDATE,
    TmsActionType.PAYMENT_MODE: BrandAction.PREPAID_SWITCH,
    TmsActionType.RTO: BrandAction.RTO,
}


class BrandPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tone: Tone = Tone.FRIENDLY
    allowed_actions: frozenset[BrandAction] = frozenset(BrandAction)
    languages: frozenset[Language] = Field(default=frozenset(Language), min_length=1)
    hand_off_after_unclear: int = Field(
        default=MAX_UNCLEAR_BEFORE_HAND_OFF, ge=1, le=MAX_UNCLEAR_BEFORE_HAND_OFF
    )

    def allows(self, action: TmsActionType) -> bool:
        """The opt-out is no brand action: it is always allowed."""
        brand_action = _BRAND_ACTION.get(action)
        return brand_action is None or brand_action in self.allowed_actions


DEFAULT_BRAND_POLICY = BrandPolicy()
