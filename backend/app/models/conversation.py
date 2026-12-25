"""The chat thread for a case, and its messages."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampsMixin, UuidPrimaryKeyMixin, str_enum
from app.models.enums import ConversationHandler, ConversationStage, Language, MessageSender

# Counters that only ever grow from zero.
_COUNTERS = (
    "unclear_count",
    "llm_calls",
    "llm_prompt_tokens",
    "llm_output_tokens",
    "llm_thinking_tokens",
    "pincode_checks",
)


class Conversation(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    """Exactly one per case.

    `draft` may hold the address being confirmed (app/workflows/state.py):
    never log it. It is cleared once the write is done.
    """

    __tablename__ = "conversations"
    __table_args__ = (
        *(CheckConstraint(f"{column} >= 0", name=f"{column}_not_negative") for column in _COUNTERS),
        # A person holds only a conversation the desk has (R-31).
        CheckConstraint(
            f"handler = '{ConversationHandler.DESK.value}' OR desk_user_id IS NULL",
            name="desk_user_only_for_desk",
        ),
        # Serves the jobs that look for conversations at a stage (pending writes).
        Index("ix_conversations_stage", "stage"),
        # Serves the desk list: latest activity first, paged by (time, id).
        Index("ix_conversations_last_message_at_id", "last_message_at", "id"),
    )

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_cases.id"), unique=True)
    # The language actually in use. Starts from the NDR / city default; the
    # customer's own reply language wins after that.
    language: Mapped[Language | None] = mapped_column(str_enum(Language, "language"))
    handler: Mapped[ConversationHandler] = mapped_column(
        str_enum(ConversationHandler, "handler"),
        default=ConversationHandler.BOT,
        server_default=ConversationHandler.BOT.value,
    )
    # The desk user working it; None while it waits in the desk queue (or the bot has it).
    desk_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ops_users.id"), index=True)
    # Time of the newest message, kept by ConversationRepository.add_message().
    last_message_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # R-04 allows exactly one reminder; a timestamp (not a counter) also tells
    # the hand-off timer when it was sent.
    reminder_sent_at: Mapped[datetime | None]
    # The bot's flow (app/workflows/policy.py).
    stage: Mapped[ConversationStage] = mapped_column(
        str_enum(ConversationStage, "stage"),
        default=ConversationStage.OPEN,
        server_default=ConversationStage.OPEN.value,
    )
    draft: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    unclear_count: Mapped[int] = mapped_column(default=0, server_default="0")
    # Pincode checks made for this conversation; never reset (policy.MAX_PINCODE_CHECKS).
    pincode_checks: Mapped[int] = mapped_column(default=0, server_default="0")
    # Customer messages are handled in id order; everything up to this one is done.
    last_handled_message_id: Mapped[int | None] = mapped_column(BigInteger)
    # LLM use, for the cost per rescued shipment (R-33, Q4).
    llm_calls: Mapped[int] = mapped_column(default=0, server_default="0")
    llm_prompt_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    llm_output_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    llm_thinking_tokens: Mapped[int] = mapped_column(default=0, server_default="0")


class Message(CreatedAtMixin, Base):
    """One chat message. Immutable.

    `body` is customer free text and may contain an address or phone number:
    never log it, and redact it before any LLM call.
    """

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("length(body) > 0", name="body_not_empty"),
        # The audit trail: every desk message says which person wrote it ...
        CheckConstraint(
            f"sender <> '{MessageSender.DESK.value}' OR author_id IS NOT NULL",
            name="desk_message_has_author",
        ),
        # ... and only staff entries (desk messages, notes on desk actions) have one.
        CheckConstraint(
            f"author_id IS NULL OR sender IN ('{MessageSender.DESK.value}', "
            f"'{MessageSender.SYSTEM.value}')",
            name="author_only_for_staff",
        ),
        # Serves "messages of a conversation, in order" (and the FK lookups).
        Index("ix_messages_conversation_id_id", "conversation_id", "id"),
    )

    # Identity, not UUID: insertion order is the conversation order, even for
    # messages written in the same transaction (same now()).
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"))
    sender: Mapped[MessageSender] = mapped_column(str_enum(MessageSender, "sender"))
    body: Mapped[str] = mapped_column(Text)
    # The ops user behind a desk message or a note on a desk action.
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ops_users.id"))
