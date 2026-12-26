"""The evaluator API's bodies (Phase 15, docs/13-evaluator-api.md): the challenge's contract,
field for field. Unknown fields are ignored, not refused: an evaluator's harness may send
more than the contract names, and the contract is what we answer to.
"""

import uuid

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.schemas.chat import ChatMessageIn

# The AWB goes into a TMS URL: the TMS client allows only these (OBS: alphanumeric).
AWB_PATTERN = r"^[A-Za-z0-9]{1,64}$"
# Room for any bearer token we have seen (OBS: sandbox keys are short), never a paste.
MAX_TMS_API_KEY_CHARS = 512


class EvalStartIn(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)

    awb: str = Field(pattern=AWB_PATTERN)
    # The evaluator's own TMS sandbox key: stored sealed, never echoed or logged.
    tms_api_key: SecretStr = Field(min_length=1, max_length=MAX_TMS_API_KEY_CHARS)


class EvalMessageIn(ChatMessageIn):
    """The customer's next message: the same rules as the customer chat."""

    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class EvalAgentMessage(BaseModel):
    text: str = Field(repr=False)


class EvalStartOut(BaseModel):
    conversation_id: uuid.UUID
    messages: list[EvalAgentMessage]


class EvalRepliesOut(BaseModel):
    messages: list[EvalAgentMessage]
