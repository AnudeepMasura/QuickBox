"""What the evaluator endpoints read and send (Phase 10, docs/13-evaluator-api.md).

Our own proposal: no source defines the challenge's evaluator contract. A test NDR
comes in exactly as the TMS feed sends one (TmsNdr). A case reads back as the
customer and the ops head would see it: never the phone hash, the draft (it may
hold an address being confirmed), a desk note or a TMS payload.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    Language,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from app.schemas.chat import ChatMessageIn


class EvalMessageIn(ChatMessageIn):
    """The customer's next message: the same rules as the customer chat."""


class EvalMessageOut(BaseModel):
    id: int  # its place in the conversation
    sender: MessageSender  # customer, bot or desk
    body: str = Field(repr=False)
    sent_at: datetime


class EvalTmsWriteOut(BaseModel):
    """One write to the TMS. What was written is on the shipment itself."""

    action_type: TmsActionType
    status: TmsActionStatus
    attempts: int
    last_error_code: str | None  # the TMS's error code, e.g. NOT_FOUND
    created_at: datetime
    completed_at: datetime | None


class EvalCaseOut(BaseModel):
    case_id: uuid.UUID
    ndr_id: str
    awb: str
    case_status: CaseStatus
    outcome: CaseOutcome | None
    customer_opted_out: bool
    # None while the customer has not been contacted (on the opt-out list: never).
    conversation_id: uuid.UUID | None
    language: Language | None
    handler: ConversationHandler | None
    stage: ConversationStage | None
    # Customer messages not handled yet: read the case again until this is 0.
    pending_customer_messages: int
    llm_calls: int
    messages: list[EvalMessageOut]
    tms_writes: list[EvalTmsWriteOut]
