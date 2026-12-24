"""Customer chat bodies (Phase 8). The customer's text is free text: it may hold an
address or a phone number, so it is never echoed in an error and never logged."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import Language

# Room for a full address with landmarks; past this it is a paste, not a reply,
# and every character is LLM input.
MAX_CHAT_MESSAGE_CHARS = 1000


class ChatMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    text: str = Field(repr=False)

    @field_validator("text")
    @classmethod
    def _a_storable_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Type a message first")
        if len(value) > MAX_CHAT_MESSAGE_CHARS:
            raise ValueError(f"Keep a message under {MAX_CHAT_MESSAGE_CHARS} characters")
        # Postgres text cannot hold NUL, and a lone surrogate (legal in JSON) has no
        # UTF-8 form: either would fail at the database as a 500.
        if "\x00" in value or _has_lone_surrogate(value):
            raise ValueError("The message contains characters that cannot be sent")
        return value


def _has_lone_surrogate(value: str) -> bool:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


class ChatStatus(StrEnum):
    """Who answers now, so the chat can say so (and show "typing" only for the bot)."""

    BOT = "bot"
    DESK = "desk"  # a person from the ops desk
    CLOSED = "closed"  # the case is finished, or the customer opted out


class ChatMessageOut(BaseModel):
    sender: Literal["customer", "bot", "desk"]
    body: str = Field(repr=False)
    sent_at: datetime


class ChatConversationOut(BaseModel):
    language: Language
    brand: str
    status: ChatStatus
    # Oldest first; the latest messages only (CustomerChatService's limit).
    messages: list[ChatMessageOut]
