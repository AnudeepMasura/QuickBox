"""The chat thread for a case, and its messages."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampsMixin, UuidPrimaryKeyMixin, str_enum
from app.models.enums import ConversationHandler, Language, MessageSender


class Conversation(UuidPrimaryKeyMixin, TimestampsMixin, Base):
    """Exactly one per case."""

    __tablename__ = "conversations"

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ndr_cases.id"), unique=True)
    # The language actually in use. Starts from the NDR / city default; the
    # customer's own reply language wins after that.
    language: Mapped[Language | None] = mapped_column(str_enum(Language, "language"))
    handler: Mapped[ConversationHandler] = mapped_column(
        str_enum(ConversationHandler, "handler"),
        default=ConversationHandler.BOT,
        server_default=ConversationHandler.BOT.value,
    )
    # R-04 allows exactly one reminder; a timestamp (not a counter) also tells
    # the hand-off timer when it was sent.
    reminder_sent_at: Mapped[datetime | None]


class Message(CreatedAtMixin, Base):
    """One chat message. Immutable.

    `body` is customer free text and may contain an address or phone number:
    never log it, and redact it before any LLM call.
    """

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("length(body) > 0", name="body_not_empty"),
        # Serves "messages of a conversation, in order" (and the FK lookups).
        Index("ix_messages_conversation_id_id", "conversation_id", "id"),
    )

    # Identity, not UUID: insertion order is the conversation order, even for
    # messages written in the same transaction (same now()).
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"))
    sender: Mapped[MessageSender] = mapped_column(str_enum(MessageSender, "sender"))
    body: Mapped[str] = mapped_column(Text)
