"""What the ops dashboard reads and sends (Phase 9, docs/10-ops-dashboard.md).

Staff see the customer's name and the conversation; never the phone hash, the
draft (it may hold an address being confirmed) or anything about other staff
beyond a username.
"""

import base64
import binascii
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    Language,
    MessageSender,
    ReasonCode,
)
from app.schemas.chat import ChatMessageIn

# An encoded cursor is about 90 characters; anything far longer is not ours.
MAX_CURSOR_LENGTH = 128
_CURSOR_ALPHABET = re.compile(r"[A-Za-z0-9_-]+")
_CURSOR_SEPARATOR = "|"


class InvalidCursorError(ValueError):
    pass


class PageCursor(BaseModel):
    """Where the next page starts: after this conversation in (time, id) order.

    Keyset, not an offset: conversations move to the top as messages arrive, and
    an offset would then skip or repeat rows between pages.
    """

    model_config = ConfigDict(frozen=True)

    last_message_at: AwareDatetime
    conversation_id: uuid.UUID

    def encode(self) -> str:
        instant = self.last_message_at.astimezone(UTC).isoformat()
        raw = f"{instant}{_CURSOR_SEPARATOR}{self.conversation_id}".encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, encoded: str) -> "PageCursor":
        if len(encoded) > MAX_CURSOR_LENGTH or not _CURSOR_ALPHABET.fullmatch(encoded):
            raise InvalidCursorError
        try:
            raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
            instant, conversation_id = raw.split(_CURSOR_SEPARATOR)
            return cls(
                last_message_at=datetime.fromisoformat(instant),
                conversation_id=uuid.UUID(conversation_id),
            )
        except (binascii.Error, UnicodeDecodeError, ValueError, ValidationError) as error:
            raise InvalidCursorError from error


class ConversationView(StrEnum):
    """The desk list's tabs."""

    QUEUE = "queue"  # the desk has it and nobody holds it (R-34)
    MINE = "mine"  # open, held by the signed-in user
    BOT = "bot"  # the bot is talking
    CLOSED = "closed"
    ALL = "all"  # every conversation (R-30)


class ConversationSummary(BaseModel):
    conversation_id: uuid.UUID
    awb: str
    brand: str
    customer_name: str = Field(repr=False)
    city: str
    reason_code: ReasonCode
    attempt_no: int
    case_status: CaseStatus
    outcome: CaseOutcome | None
    handler: ConversationHandler
    desk_user: str | None  # username of the person holding it
    language: Language | None
    last_message_at: datetime


class ViewCounts(BaseModel):
    queue: int
    mine: int
    bot: int
    closed: int
    all: int


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    next_cursor: str | None
    counts: ViewCounts


class DeskMessageOut(BaseModel):
    id: int
    sender: MessageSender
    body: str = Field(repr=False)
    sent_at: datetime
    author: str | None  # the ops user behind a desk message or a desk note


class ConversationDetail(ConversationSummary):
    courier_remark: str
    attempted_at: datetime
    payment_mode: str
    cod_amount_inr: int
    stage: ConversationStage
    customer_opted_out: bool
    llm_calls: int
    # Lets the desk send the customer their chat again; it opens the chat for anyone.
    chat_url: str = Field(repr=False)
    chat_link_expires_at: datetime
    messages: list[DeskMessageOut]


class DeskMessageIn(ChatMessageIn):
    """A desk reply: the same rules as a customer message (length, no NUL)."""


class OpsMetrics(BaseModel):
    """The ops head's numbers (R-32, R-33). Money is exact (Decimal, sent as a string)."""

    cases: int
    by_status: dict[CaseStatus, int]
    by_outcome: dict[CaseOutcome, int]
    rescued: int
    llm_calls: int
    llm_input_tokens: int
    llm_output_tokens: int  # thinking tokens included: billed at the output price
    llm_cost_inr: Decimal | None  # None until both prices are configured
    cost_per_rescue_inr: Decimal | None
    median_minutes_to_rescue: float | None  # failed attempt → case closed by a rescue
