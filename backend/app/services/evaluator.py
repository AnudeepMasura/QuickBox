"""The evaluator's way in (Phase 10, docs/13-evaluator-api.md): a test NDR goes through
the same services as a real one, never a copy of their logic.

- An NDR is stored by NdrIngestionService (one case per NDR id) and contacted by
  OutreachService (the opt-out list is checked at the send).
- A message is stored by CustomerChatService (its rate limit included) and answered
  by ConversationService before the call returns.

The key reaches only cases created here (`NdrCase.is_evaluation`), and those never share
an identifier with a real customer: their NDR ids carry EVALUATION_NDR_PREFIX and their
phones are hashed in EVALUATION_PHONE_DOMAIN (own opt-out entries). A shipment that has a
case from the TMS feed is refused, at the submit and again before every message: otherwise
the evaluator could confirm writes on a real shipment.

Nothing here logs: the services below log counts and ids only.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.tms.schemas import TmsNdr
from app.models import Conversation, Message, NdrCase, TmsAction
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.schemas.evaluator import EvalCaseOut, EvalMessageOut, EvalTmsWriteOut
from app.services.conversation import ConversationService
from app.services.customer_chat import (
    CUSTOMER_VISIBLE_SENDERS,
    DEFAULT_MESSAGE_LIMIT,
    CustomerChatService,
    OpenChat,
    answer_in_background,
)
from app.services.ndr_ingestion import EVALUATION_NDR_PREFIX, NdrIngestionService
from app.services.outreach import OutreachService


class EvalCaseNotFoundError(Exception):
    pass


class NdrNotAcceptedError(Exception):
    """The NDR cannot become a case (e.g. the phone is not a 10-digit Indian number)."""


class NdrNotAvailableError(Exception):
    """The shipment (or a namespaced NDR id) belongs to a case from the TMS feed."""


class NoConversationError(Exception):
    """The case was never contacted (the customer is on the opt-out list)."""


@dataclass(frozen=True)
class SubmittedNdr:
    case: EvalCaseOut
    created: bool  # False: the NDR id was a case already


class EvaluatorService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        ingestion: NdrIngestionService,
        outreach: OutreachService,
        chat: CustomerChatService,
        conversations: ConversationService,
        message_limit: int = DEFAULT_MESSAGE_LIMIT,
    ) -> None:
        self._sessions = sessions
        self._ingestion = ingestion
        self._outreach = outreach
        self._chat = chat
        self._conversations = conversations
        self._message_limit = message_limit

    async def submit(self, ndr: TmsNdr) -> SubmittedNdr:
        async with self._sessions() as session:
            if await _shipment_has_a_feed_case(session, ndr.awb):
                raise NdrNotAvailableError
        ingested = await self._ingestion.ingest([ndr], is_evaluation=True)
        if ingested.skipped:
            raise NdrNotAcceptedError
        async with self._sessions() as session:
            query = select(NdrCase.id, NdrCase.is_evaluation).where(
                NdrCase.tms_ndr_id == f"{EVALUATION_NDR_PREFIX}{ndr.ndr_id}"
            )
            case_id, is_evaluation = (await session.execute(query)).one()  # stored or found
        if not is_evaluation:  # a feed NDR id that happens to carry our prefix
            raise NdrNotAvailableError
        # A no-op unless the case is still pending: a known NDR keeps its conversation.
        await self._outreach.open_for([case_id])
        return SubmittedNdr(case=await self.case(case_id), created=ingested.created == 1)

    async def send(self, case_id: uuid.UUID, text: str) -> EvalCaseOut:
        """Store `text` as the customer's message and answer it before returning.

        Raises ChatRateLimitedError like the customer chat. If another process holds
        the conversation, or answering fails, the message waits for it or for the
        worker's recover(): `pending_customer_messages` then says so.
        """
        async with self._sessions() as session:
            query = (
                select(Conversation.id, NdrCase.awb)
                .select_from(NdrCase)
                .outerjoin(Conversation, Conversation.case_id == NdrCase.id)
                .where(NdrCase.id == case_id, NdrCase.is_evaluation.is_(True))
            )
            found = (await session.execute(query)).one_or_none()
            if found is None:
                raise EvalCaseNotFoundError
            # The feed may have brought this shipment in since the submit.
            if await _shipment_has_a_feed_case(session, found.awb):
                raise NdrNotAvailableError
        conversation_id = found.id
        if conversation_id is None:
            raise NoConversationError
        # The evaluator's key stands in for the chat link here.
        await self._chat.send(OpenChat(conversation_id), text)
        await answer_in_background(self._conversations, conversation_id)
        return await self.case(case_id)

    async def case(self, case_id: uuid.UUID) -> EvalCaseOut:
        async with self._sessions() as session:
            case = await session.get(NdrCase, case_id)
            if case is None or not case.is_evaluation:  # another case looks the same
                raise EvalCaseNotFoundError
            conversation = await session.scalar(
                select(Conversation).where(Conversation.case_id == case_id)
            )
            opted_out = await SuppressionRepository(session).is_suppressed(case.customer_phone_hash)
            messages: list[Message] = []
            pending = 0
            if conversation is not None:
                repository = ConversationRepository(session)
                messages = await repository.latest_messages(
                    conversation.id, senders=CUSTOMER_VISIBLE_SENDERS, limit=self._message_limit
                )
                pending = len(await repository.unhandled_customer_texts(conversation.id))
            writes = (
                await session.scalars(
                    select(TmsAction)
                    .where(TmsAction.case_id == case_id)
                    .order_by(TmsAction.created_at, TmsAction.id)
                )
            ).all()
        return EvalCaseOut(
            case_id=case.id,
            ndr_id=case.tms_ndr_id.removeprefix(EVALUATION_NDR_PREFIX),  # as sent
            awb=case.awb,
            case_status=case.status,
            outcome=case.outcome,
            customer_opted_out=opted_out,
            conversation_id=conversation.id if conversation else None,
            language=conversation.language if conversation else None,
            handler=conversation.handler if conversation else None,
            stage=conversation.stage if conversation else None,
            pending_customer_messages=pending,
            llm_calls=conversation.llm_calls if conversation else 0,
            messages=[
                EvalMessageOut(id=m.id, sender=m.sender, body=m.body, sent_at=m.created_at)
                for m in messages
            ],
            tms_writes=[
                EvalTmsWriteOut(
                    action_type=w.action_type,
                    status=w.status,
                    attempts=w.attempts,
                    last_error_code=w.last_error_code,
                    created_at=w.created_at,
                    completed_at=w.completed_at,
                )
                for w in writes
            ],
        )


async def _shipment_has_a_feed_case(session: AsyncSession, awb: str) -> bool:
    has_one = exists().where(NdrCase.awb == awb, NdrCase.is_evaluation.is_(False))
    return bool(await session.scalar(select(has_one)))
