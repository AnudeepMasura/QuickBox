"""send_bot_message: the one way a bot message reaches a customer (K4, K5)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message, NdrCase
from app.models.enums import (
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    Language,
    MessageSender,
)
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.services.bot_messages import NOTE_PROMISE_BLOCKED, send_bot_message
from tests.factories import make_new_case

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def started(session: AsyncSession) -> tuple[Conversation, NdrCase]:
    case, _ = await CaseRepository(session).add_if_new(make_new_case())
    case.status = CaseStatus.IN_PROGRESS
    conversation = await ConversationRepository(session).open(case.id, language=Language.EN)
    return conversation, case


async def bodies(
    session: AsyncSession, conversation_id: uuid.UUID, sender: MessageSender
) -> list[str]:
    query = (
        select(Message.body)
        .where(Message.conversation_id == conversation_id, Message.sender == sender)
        .order_by(Message.id)
    )
    return list((await session.scalars(query)).all())


async def test_a_message_is_stored_for_a_customer_who_may_be_messaged(
    db_session: AsyncSession,
) -> None:
    conversation, case = await started(db_session)

    message = await send_bot_message(db_session, conversation, case, "Hello from us.")

    assert message is not None and message.id is not None
    assert await bodies(db_session, conversation.id, MessageSender.BOT) == ["Hello from us."]


async def test_a_customer_on_the_opt_out_list_is_never_messaged(db_session: AsyncSession) -> None:
    conversation, case = await started(db_session)
    await SuppressionRepository(db_session).add(case.customer_phone_hash)

    assert await send_bot_message(db_session, conversation, case, "Hello from us.") is None
    assert await bodies(db_session, conversation.id, MessageSender.BOT) == []


async def test_a_message_that_reads_as_a_promise_goes_to_the_desk_instead(
    db_session: AsyncSession,
) -> None:
    conversation, case = await started(db_session)

    assert await send_bot_message(db_session, conversation, case, "We will refund you.") is None

    assert await bodies(db_session, conversation.id, MessageSender.BOT) == []
    assert await bodies(db_session, conversation.id, MessageSender.SYSTEM) == [NOTE_PROMISE_BLOCKED]
    assert (conversation.handler, case.status) == (
        ConversationHandler.DESK,
        CaseStatus.HANDED_OFF,
    )


async def test_a_blocked_message_on_a_closed_case_leaves_it_closed(
    db_session: AsyncSession,
) -> None:
    conversation, case = await started(db_session)
    await CaseRepository(db_session).close(case.id, CaseOutcome.REATTEMPT_BOOKED)
    await db_session.refresh(case)

    assert await send_bot_message(db_session, conversation, case, "Free delivery!") is None

    assert case.status is CaseStatus.CLOSED
    assert await bodies(db_session, conversation.id, MessageSender.SYSTEM) == [NOTE_PROMISE_BLOCKED]
