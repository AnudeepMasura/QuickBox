"""The one way a bot message reaches a customer (K4, K5).

Every bot message (opener, reminder, conversation reply) is stored by
send_bot_message(), inside the caller's transaction, after two checks:
1. The opt-out list (K5): a customer on it is never messaged, whichever path sends.
2. No promise (K4): a message that reads as a refund, discount or free-delivery
   promise is not sent. The templates are tested against the same words; this
   check also covers what fills them (brand, OPS_CONTACT, customer name, an address
   read back). A blocked message hands the conversation to the desk with a note.

`tests/test_promises.py` fails if any other module stores a bot message.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message, NdrCase
from app.models.enums import (
    CaseEventKind,
    CaseStatus,
    ConversationHandler,
    EscalationReason,
    MessageSender,
)
from app.repositories.case_events import CaseEventRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.case_events import CaseEventDetail
from app.security.promises import reads_as_a_promise

logger = logging.getLogger(__name__)

# Internal (sender "system"): shown to the desk, never to the customer.
NOTE_PROMISE_BLOCKED = (
    "A bot message was not sent: it read as a promise of a refund, discount or free "
    "delivery (maybe a false alarm from a name, brand or street in it). Please carry "
    "on with the customer yourself."
)


async def send_bot_message(
    session: AsyncSession, conversation: Conversation, case: NdrCase, body: str
) -> Message | None:
    """Store `body` as the bot's message, or None if it must not be sent.

    `conversation` and `case` should be row-locked by the caller: on a blocked
    message their handler and status change here.
    """
    messages = ConversationRepository(session)
    if await SuppressionRepository(session).is_suppressed(case.customer_phone_hash):
        return None
    if reads_as_a_promise(body):
        # Never log the text: it holds the customer's name.
        logger.warning(
            "bot message blocked: it reads as a promise",
            extra={"conversation_id": str(conversation.id)},
        )
        await messages.add_message(
            conversation.id, sender=MessageSender.SYSTEM, body=NOTE_PROMISE_BLOCKED
        )
        if case.status is not CaseStatus.CLOSED:
            conversation.handler = ConversationHandler.DESK
            case.status = CaseStatus.HANDED_OFF
            await CaseEventRepository(session).add(
                case.id,
                CaseEventKind.ESCALATED,
                CaseEventDetail(reason=EscalationReason.PROMISE_BLOCKED),
            )
        return None
    return await messages.add_message(conversation.id, sender=MessageSender.BOT, body=body)
