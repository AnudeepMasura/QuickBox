"""The evaluator API's way in (Phase 15, docs/13-evaluator-api.md).

An evaluator names a shipment and gives their own TMS sandbox key. Everything after runs
through the same services as a real customer, never a copy of their logic:

- The NDR is read from the evaluator's tenant with their key (`TmsClient.find_ndr`), and
  the key is stored sealed (`EvalTenants`): every later read and write of the case uses it,
  never the feed's key. The TMS keeps each tenant's shipments apart.
- The case is stored like a feed NDR (`new_case_from_ndr`: phone as an HMAC, in the
  tenant's own hash domain; no address) and contacted by OutreachService (the opt-out
  list is checked at the send).
- A message is stored by CustomerChatService (rate-limited, under its own count) and
  answered by ConversationService before the call returns, writes included.

Turns of one conversation are taken one at a time (a Redis lock per conversation): the
answers to a message are then exactly the bot messages stored after it, until the turn
ends. Nothing here logs: the services below log counts and ids only.
"""

import uuid
from dataclasses import dataclass

import anyio
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.errors import TmsConfigurationError
from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseOutcome, MessageSender
from app.repositories.cases import CaseRepository
from app.services.chat_rate_limit import ChatRateLimit
from app.services.conversation import ConversationService
from app.services.customer_chat import ChatRateLimitedError, CustomerChatService, OpenChat
from app.services.eval_tenants import EvalTenants
from app.services.ndr_ingestion import new_case_from_ndr
from app.services.outreach import OutreachService

EVAL_MESSAGES_KEY_PREFIX = "rf:eval-messages:"
EVAL_STARTS_KEY_PREFIX = "rf:eval-starts:"
UNVERIFIED_STARTS_SUBJECT = "unverified"  # keys the TMS has not accepted yet
TURN_LOCK_PREFIX = "rf:eval-turn:"
# A turn holds the lock while the bot answers: an LLM call plus TMS calls that may wait
# for rate-limit slots and retries. Long enough for that, short enough that a crashed
# process frees the conversation soon.
TURN_LOCK_TTL_SECONDS = 120.0
# How long a second message to the same conversation waits for the first one's turn.
TURN_WAIT_SECONDS = 60.0
TURN_POLL_SECONDS = 0.05
# Another process may hold the conversation (the worker's recovery, a desk action) and
# handle our message itself: wait this long for it.
ANSWER_WAIT_SECONDS = 30.0
ANSWER_POLL_SECONDS = 0.2
# The opener is the first message; a conversation started again returns it from here.
OPENING_MESSAGES_SCANNED = 10


class TenantKeyRejectedError(Exception):
    """The TMS refused the evaluator's key (401/403)."""


class ShipmentNotFoundError(Exception):
    """The evaluator's tenant has no NDR for this AWB."""


class NdrNotAcceptedError(Exception):
    """The NDR cannot become a case (e.g. the phone is not a 10-digit Indian number)."""


class CustomerOptedOutError(Exception):
    """The customer is on the opt-out list (of this tenant): never contacted."""


class ConversationNotFoundError(Exception):
    """No evaluator conversation has this id (feed customers' conversations included)."""


class ConversationBusyError(Exception):
    """Another message to this conversation took too long to be answered."""


class AnswerNotReadyError(Exception):
    """The message is stored, but another process has not answered it in time."""


@dataclass(frozen=True)
class StartedConversation:
    conversation_id: uuid.UUID
    messages: list[str]


class EvaluatorService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        tenants: EvalTenants,
        outreach: OutreachService,
        chat: CustomerChatService,
        conversations: ConversationService,
        redis: Redis,
        starts: ChatRateLimit,
        pii_hash_key: SecretStr,
        answer_wait_seconds: float = ANSWER_WAIT_SECONDS,
    ) -> None:
        self._sessions = sessions
        self._tenants = tenants
        self._outreach = outreach
        self._chat = chat
        self._conversations = conversations
        self._redis = redis
        self._starts = starts
        self._pii_hash_key = pii_hash_key
        self._answer_wait_seconds = answer_wait_seconds

    async def start(self, awb: str, api_key: SecretStr) -> StartedConversation:
        """Open (or, if one is open, return) the conversation about this shipment.

        Raises ChatRateLimitedError, TenantKeyRejectedError, ShipmentNotFoundError,
        NdrNotAcceptedError, CustomerOptedOutError, and the TMS client's
        TmsTransientError / TmsProtocolError.
        """
        # A key the TMS accepted before has a start budget of its own; keys nobody has
        # checked yet share one. So made-up keys can neither use up a known evaluator's
        # starts nor turn this route into an unmetered relay of TMS requests.
        known = await self._tenants.known(api_key)
        retry_after = await self._starts.reserve(
            known if known is not None else UNVERIFIED_STARTS_SUBJECT
        )
        if retry_after is not None:
            raise ChatRateLimitedError(retry_after)
        try:
            # Checked before anything is stored: a wrong key leaves no trace.
            ndr = await self._tenants.client_with(api_key).find_ndr(awb)
        except TmsConfigurationError:
            raise TenantKeyRejectedError from None
        if ndr is None:
            raise ShipmentNotFoundError
        tenant_id = await self._tenants.register(api_key)
        try:
            new_case = new_case_from_ndr(
                ndr, pii_hash_key=self._pii_hash_key, eval_tenant_id=tenant_id
            )
        except ValueError:
            raise NdrNotAcceptedError from None
        async with self._sessions.begin() as session:
            case_id = await CaseRepository(session).open_evaluation_case(new_case)
        # A no-op unless the case is still pending: a known one keeps its conversation.
        await self._outreach.open_for([case_id])
        return await self._opening(case_id)

    async def reply(self, conversation_id: str, text: str) -> list[str]:
        """Store `text` as the customer's next message; the agent's answers to it.

        Raises ConversationNotFoundError, ChatRateLimitedError, ConversationBusyError,
        AnswerNotReadyError.
        """
        found = await self._evaluation_conversation(conversation_id)
        lock = self._redis.lock(
            f"{TURN_LOCK_PREFIX}{found}",
            timeout=TURN_LOCK_TTL_SECONDS,
            sleep=TURN_POLL_SECONDS,
            blocking_timeout=TURN_WAIT_SECONDS,
            thread_local=False,  # asyncio: every task shares the thread
            raise_on_release_error=False,  # expired after the TTL: nothing left to free
        )
        if not await lock.acquire():
            raise ConversationBusyError
        try:
            message_id = await self._chat.send(OpenChat(found), text)
            await self._conversations.drain(found)
            await self._wait_until_handled(found, message_id)
            return await self._bot_messages_after(found, message_id)
        finally:
            await lock.release()

    # ---------- reads ----------

    async def _evaluation_conversation(self, conversation_id: str) -> uuid.UUID:
        try:
            wanted = uuid.UUID(conversation_id)
        except ValueError:
            raise ConversationNotFoundError from None
        async with self._sessions() as session:
            found = await session.scalar(
                select(Conversation.id)
                .join(NdrCase, NdrCase.id == Conversation.case_id)
                # Only a case with a tenant: never a feed customer's, nor Phase 10's.
                .where(Conversation.id == wanted, NdrCase.eval_tenant_id.is_not(None))
            )
        if found is None:
            raise ConversationNotFoundError
        return found

    async def _opening(self, case_id: uuid.UUID) -> StartedConversation:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(Conversation.id, NdrCase.outcome)
                    .select_from(NdrCase)
                    .outerjoin(Conversation, Conversation.case_id == NdrCase.id)
                    .where(NdrCase.id == case_id)
                )
            ).one()
            if row.id is None:
                if row.outcome is CaseOutcome.SUPPRESSED:
                    raise CustomerOptedOutError
                raise RuntimeError("the evaluator's case could not be contacted")
            first = await session.execute(
                select(Message.sender, Message.body)
                .where(Message.conversation_id == row.id)
                .order_by(Message.id)
                .limit(OPENING_MESSAGES_SCANNED)
            )
            opening: list[str] = []
            for sender, body in first:
                if sender is MessageSender.CUSTOMER:
                    break
                if sender is MessageSender.BOT:
                    opening.append(body)
        return StartedConversation(conversation_id=row.id, messages=opening)

    async def _wait_until_handled(self, conversation_id: uuid.UUID, message_id: int) -> None:
        # drain() returns at once if another process holds the conversation; that
        # process handles our message too, because it looks again before letting go.
        waited = 0.0
        while True:
            async with self._sessions() as session:
                handled = await session.scalar(
                    select(Conversation.last_handled_message_id).where(
                        Conversation.id == conversation_id
                    )
                )
            if handled is not None and handled >= message_id:
                return
            if waited >= self._answer_wait_seconds:
                raise AnswerNotReadyError
            await anyio.sleep(ANSWER_POLL_SECONDS)
            waited += ANSWER_POLL_SECONDS

    async def _bot_messages_after(self, conversation_id: uuid.UUID, message_id: int) -> list[str]:
        # The turn lock keeps the evaluator's next message out until this returns, so
        # every bot message after ours answers it. Desk and SYSTEM messages are not the
        # agent's.
        async with self._sessions() as session:
            bodies = await session.scalars(
                select(Message.body)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.sender == MessageSender.BOT,
                    Message.id > message_id,
                )
                .order_by(Message.id)
            )
            return list(bodies.all())
