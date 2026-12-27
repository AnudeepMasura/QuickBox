"""Customer messages in; bot replies and TMS writes out (R-10 to R-23).

Each customer message is handled once, in id order, under a per-conversation
advisory lock (so two messages typed fast are never handled at the same time):
1. Read the conversation, its case and the opt-out list.
2. Who answers: a customer on the opt-out list hears nothing (R-20); a
   conversation the desk took over, or a closed case, only honours STOP (R-31).
3. Understand the message (rules, then the redacted LLM), outside any transaction.
4. Decide (app/workflows/policy.py); check a pincode with the TMS if asked.
5. Apply the decision in one transaction: state, reply, desk note, opt-out list,
   case outcome or hand-off, and the message marked handled. A write is only
   recorded here (stage `submitting`, its intent in the draft) ...
6. ... and sent after that commit, through TmsWriteService. The result is applied
   in a second transaction. A crash in between leaves the stage at `submitting`:
   recover() sends the same intent again, so the TMS sees the same key.

Every reply checks the opt-out list first (K5). The opt-out confirmation is the
one message sent while the customer is being added to it.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, exists, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.understanding import MessageContext, Understanding, UnderstandingAgent
from app.core.locks import LockNamespace, advisory_lock
from app.integrations.llm import LlmUsage
from app.integrations.tms.client import TmsClient
from app.integrations.tms.errors import TmsProtocolError, TmsRejectedError, TmsTransientError
from app.integrations.tms.reattempt_window import ist_today
from app.integrations.tms.schemas import TmsWriteRequest
from app.models import Conversation, Message, NdrCase
from app.models.enums import (
    CaseEventKind,
    CaseOutcome,
    CaseStatus,
    ConversationHandler,
    ConversationStage,
    EscalationReason,
    MessageSender,
    TmsActionStatus,
    TmsActionType,
)
from app.nlu.opt_out import is_opt_out
from app.repositories.brand_policies import BrandPolicyRepository
from app.repositories.case_events import CaseEventRepository
from app.repositories.cases import CaseRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.suppressions import SuppressionRepository
from app.repositories.tms_actions import DuplicateReattemptError, IdempotencyKeyReuseError
from app.schemas.case_events import CaseEventDetail
from app.services.bot_messages import send_bot_message
from app.services.eval_tenants import TenantClients, client_for_case
from app.services.outreach_templates import FALLBACK_LANGUAGE
from app.services.tms_writes import (
    GUARD_DATE_NOT_BOOKABLE,
    PROTOCOL_ERROR,
    ActionStateConflictError,
    CaseNotFoundError,
    TmsWriteService,
)
from app.workflows.brand_policy import BrandPolicy
from app.workflows.policy import (
    Decision,
    PincodeResult,
    WriteResult,
    abandon_write,
    after_pincode_check,
    after_write,
    awaits_landmark,
    decide,
    opt_out,
    read_back_sent,
    write_request,
)
from app.workflows.replies import render
from app.workflows.state import ConversationState, Draft, collected_parts

logger = logging.getLogger(__name__)

# A customer message still unhandled after this was left by a crashed or busy
# process; recover() handles it. Longer than one LLM call plus a TMS write.
STALE_MESSAGE_AFTER = timedelta(minutes=2)
# Per recover() run; the rest follow on the next run.
RECOVERY_BATCH_SIZE = 50
# Answers one process works on at once. Each holds up to two lock connections (its
# conversation, then a TMS write: LOCK_POOL_OPTIONS) across LLM and TMS calls; the
# rest wait their turn before taking any connection, so a burst never stalls the pool.
MAX_CONCURRENT_ANSWERS = 5
NOTE_BOT_FAILED = "The bot failed on a message: handed to the ops desk."
NOTE_BOT_FAILED_ON_STOP = (
    "The bot failed on a STOP message. The customer is on our opt-out list and the case "
    "is closed; the TMS opt-out is retried automatically. No confirmation was sent."
)
# Raised by TmsWriteService for states that need a person, not a retry.
_NEEDS_A_PERSON = (
    DuplicateReattemptError,
    IdempotencyKeyReuseError,
    ActionStateConflictError,
    CaseNotFoundError,
)


class RecoveryResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    resumed: int = 0  # writes sent again
    drained: int = 0  # conversations whose waiting messages were handled


@dataclass(frozen=True)
class _Snapshot:
    state: ConversationState
    case_id: uuid.UUID
    bot_answers: bool
    suppressed: bool
    context: MessageContext
    # Read for every message (Phase 20): a read-back sent before a change confirms nothing
    # the brand no longer allows.
    brand_policy: BrandPolicy
    # Whose TMS key a pincode check uses (Phase 15): the feed's, or the evaluator's own.
    is_evaluation: bool = False
    eval_tenant_id: uuid.UUID | None = None

    @property
    def bot_owns(self) -> bool:
        return self.bot_answers and not self.suppressed


@dataclass(frozen=True)
class _Turn:
    """What the bot made of one customer message, for the timeline (Phase 17)."""

    understanding: Understanding
    # The draft's action and the parts this message gave (names only, never values).
    action: TmsActionType | None
    collected: tuple[str, ...]
    pincode: PincodeResult | None = None


class ConversationService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        agent: UnderstandingAgent,
        tms: TmsClient,
        writes: TmsWriteService,
        lock_engine: AsyncEngine,
        ops_contact: str,
        llm_call_limit: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        tenants: TenantClients | None = None,
    ) -> None:
        """`tms`: the feed's client. `tenants`: evaluator tenants' clients (Phase 15)."""
        self._sessions = sessions
        self._agent = agent
        self._tms = tms
        self._writes = writes
        self._lock_engine = lock_engine
        self._ops_contact = ops_contact
        self._llm_call_limit = llm_call_limit
        self._clock = clock
        self._tenants = tenants
        self._answering = anyio.CapacityLimiter(MAX_CONCURRENT_ANSWERS)

    async def receive(self, conversation_id: uuid.UUID, body: str) -> None:
        """Store a customer message, then handle it (and any before it)."""
        async with self._sessions.begin() as session:
            await ConversationRepository(session).add_message(
                conversation_id, sender=MessageSender.CUSTOMER, body=body
            )
        await self.drain(conversation_id)

    async def drain(self, conversation_id: uuid.UUID) -> bool:
        """Handle every waiting customer message in order. True if any was handled.

        If another process holds the conversation, return at once: it handles
        this message too, because it looks again after releasing the lock.
        """
        async with self._answering:
            return await self._drain(conversation_id)

    async def _drain(self, conversation_id: uuid.UUID) -> bool:
        handled = False
        while True:
            async with self._conversation_lock(conversation_id) as held:
                if not held:
                    return handled
                while (message := await self._next_unhandled(conversation_id)) is not None:
                    await self._handle_safely(conversation_id, message.id, message.body)
                    handled = True
            # Looked at after the release: a message stored while we held the lock,
            # whose own drain() found the lock taken, is ours to handle.
            if await self._next_unhandled(conversation_id) is None:
                return handled

    async def recover(self, *, stale_after: timedelta = STALE_MESSAGE_AFTER) -> RecoveryResult:
        """Worker job: send writes left at `submitting` again, handle stranded messages."""
        resumed = drained = 0
        for conversation_id in await self._submitting():
            try:
                resumed += await self._resume(conversation_id)
            except Exception:
                logger.exception(
                    "resuming a write failed", extra={"conversation_id": str(conversation_id)}
                )
        for conversation_id in await self._with_stale_messages(stale_after):
            try:
                drained += await self.drain(conversation_id)
            except Exception:
                logger.exception(
                    "handling waiting messages failed",
                    extra={"conversation_id": str(conversation_id)},
                )
        result = RecoveryResult(resumed=resumed, drained=drained)
        if result != RecoveryResult():
            logger.info(
                "conversation recovery",
                extra={"recovery_resumed": resumed, "recovery_drained": drained},
            )
        return result

    # ---------- one message ----------

    async def _handle_safely(self, conversation_id: uuid.UUID, message_id: int, body: str) -> None:
        try:
            await self._handle(conversation_id, message_id, body)
        except Exception:
            # A message that breaks the bot must not be retried forever: a person
            # takes over, and the message counts as handled.
            logger.exception(
                "message handling failed; handed to the desk",
                extra={"conversation_id": str(conversation_id)},
            )
            await self._give_up(conversation_id, message_id, body)

    async def _handle(self, conversation_id: uuid.UUID, message_id: int, body: str) -> None:
        now = self._clock()
        snapshot = await self._snapshot(conversation_id)
        usage: LlmUsage | None = None
        turn: _Turn | None = None
        if snapshot.suppressed:
            # On the opt-out list, maybe through another shipment: never message them again.
            decision = Decision(snapshot.state)
        elif not snapshot.bot_answers:
            # The desk or a closed case: the bot stays silent, but STOP always counts.
            if is_opt_out(body):
                decision = opt_out(snapshot.state, now=now, message_id=message_id)
            else:
                decision = Decision(snapshot.state)
        else:
            understanding = await self._agent.understand(body, context=snapshot.context)
            usage = understanding.usage
            decision = decide(
                snapshot.state,
                understanding,
                now=now,
                message_id=message_id,
                brand=snapshot.brand_policy,
            )
            # Before the pincode check: the parts the customer gave, even a pincode it refuses.
            turn = _Turn(
                understanding=understanding,
                action=decision.state.draft.action,
                collected=collected_parts(snapshot.state.draft, decision.state.draft),
            )
            if decision.check_pincode is not None:
                result = await self._check_pincode(decision.check_pincode, snapshot)
                decision = after_pincode_check(decision.state, result)
                turn = _Turn(turn.understanding, turn.action, turn.collected, pincode=result)
        applied = await self._apply(
            conversation_id,
            decision,
            now=now,
            handled=message_id,
            usage=usage,
            bot_decided=snapshot.bot_owns,
            turn=turn,
        )
        # Sent under the conversation lock (drain holds it): anything that takes the
        # conversation from the bot must take that lock too (docs/07).
        if applied and decision.write is not None:
            await self._send(conversation_id, snapshot.case_id, decision.state, first=True)

    async def _resume(self, conversation_id: uuid.UUID) -> bool:
        async with self._answering, self._conversation_lock(conversation_id) as held:
            if not held:
                return False  # a message is being handled; it may be sending this write
            snapshot = await self._snapshot(conversation_id)
            state = snapshot.state
            if state.stage is not ConversationStage.SUBMITTING:
                return False
            if state.draft.action is not TmsActionType.OPT_OUT and not snapshot.bot_owns:
                # The desk, a closed case or the opt-out list took it from the bot: a
                # person decides (R-31). STOP's own TMS write always goes out (R-20).
                abandoned = abandon_write(state)
                await self._apply(
                    conversation_id, abandoned, now=self._clock(), intent_id=state.draft.intent_id
                )
                return False
            await self._send(conversation_id, snapshot.case_id, state, first=False)
            return True

    async def _send(
        self,
        conversation_id: uuid.UUID,
        case_id: uuid.UUID,
        state: ConversationState,
        *,
        first: bool,
    ) -> None:
        intent_id = state.draft.intent_id
        if intent_id is None:
            raise ValueError("a submitted draft has no intent id")
        result, code = await self._write(case_id, write_request(state.draft), intent_id)
        now = self._clock()
        decision = after_write(state, result, now=now, first=first, error_code=code)
        await self._apply(conversation_id, decision, now=now, intent_id=intent_id)

    async def _write(
        self, case_id: uuid.UUID, request: TmsWriteRequest, intent_id: str
    ) -> tuple[WriteResult, str | None]:
        try:
            outcome = await self._writes.execute(case_id, request, intent_id=intent_id)
        except TmsTransientError:
            # Includes another write flow holding the case, and a missing TMS key.
            return WriteResult.PENDING, None
        except TmsProtocolError:
            return WriteResult.REFUSED, PROTOCOL_ERROR
        except _NEEDS_A_PERSON as error:
            logger.exception("TMS write needs a person", extra={"case_id": str(case_id)})
            return WriteResult.REFUSED, type(error).__name__
        if outcome.status is TmsActionStatus.SUCCEEDED:
            return WriteResult.DONE, None
        if outcome.error_code == GUARD_DATE_NOT_BOOKABLE:
            return WriteResult.DATE_GONE, outcome.error_code
        return WriteResult.REFUSED, outcome.error_code

    async def _check_pincode(self, pincode: str, snapshot: _Snapshot) -> PincodeResult:
        try:
            # An evaluation case with no key of its own (TmsConfigurationError, a
            # transient error) is never checked with the feed's key.
            tms = await client_for_case(
                self._tms,
                self._tenants,
                is_evaluation=snapshot.is_evaluation,
                eval_tenant_id=snapshot.eval_tenant_id,
            )
            check = await tms.check_pincode(pincode)
        except (TmsTransientError, TmsProtocolError):
            return PincodeResult.UNAVAILABLE
        except TmsRejectedError:
            # OBS: even a malformed pincode answers 200 with valid=false.
            return PincodeResult.INVALID
        if not check.valid:
            return PincodeResult.INVALID
        if not check.serviceable:
            return PincodeResult.NOT_SERVICEABLE
        return PincodeResult.OK

    # ---------- state in the database ----------

    async def _snapshot(self, conversation_id: uuid.UUID) -> _Snapshot:
        async with self._sessions() as session:
            conversation, case = (
                await session.execute(_with_case().where(Conversation.id == conversation_id))
            ).one()
            suppressed = await SuppressionRepository(session).is_suppressed(
                case.customer_phone_hash
            )
            state = _state_of(conversation)
            brand_policy = await BrandPolicyRepository(session).policy_for(case.brand)
            return _Snapshot(
                state=state,
                case_id=case.id,
                bot_answers=conversation.handler is ConversationHandler.BOT
                and case.status is CaseStatus.IN_PROGRESS,
                suppressed=suppressed,
                context=MessageContext(
                    customer_name=case.customer_name,
                    identifiers=(case.awb, case.tms_ndr_id),
                    # Collecting an address, reading it back or sending it (R-24).
                    expecting_address=state.draft.action is TmsActionType.ADDRESS_UPDATE,
                    expecting_landmark=awaits_landmark(state),
                    llm_allowed=conversation.llm_calls < self._llm_call_limit,
                    brand=case.brand,
                ),
                brand_policy=brand_policy,
                is_evaluation=case.is_evaluation,
                eval_tenant_id=case.eval_tenant_id,
            )

    async def _apply(
        self,
        conversation_id: uuid.UUID,
        decision: Decision,
        *,
        now: datetime,
        handled: int | None = None,
        usage: LlmUsage | None = None,
        intent_id: str | None = None,
        bot_decided: bool = False,
        turn: _Turn | None = None,
    ) -> bool:
        """Apply `decision` in one transaction. False if it was dropped.

        `bot_decided`: the bot answered a customer message. If it lost the
        conversation meanwhile (desk, closed case, opt-out list), only the message
        counts as handled: no state, reply or write (R-31). STOP is never dropped.

        A STOP that arrived while this was decided counts as lost too (R-20): a bot
        decision is dropped, and a write result is stored without its reply.
        """
        async with self._sessions.begin() as session:
            conversation, case = (
                await session.execute(
                    _with_case().where(Conversation.id == conversation_id).with_for_update()
                )
            ).one()
            if intent_id is not None and conversation.draft.get("intent_id") != intent_id:
                # The flow moved on while this write ran; its result changes nothing.
                logger.warning(
                    "write result for an earlier intent ignored",
                    extra={"conversation_id": str(conversation_id)},
                )
                return False
            events = CaseEventRepository(session)
            if handled is not None:
                conversation.last_handled_message_id = handled
                await events.add(case.id, CaseEventKind.CUSTOMER_REPLIED)
            if usage is not None:
                _count_llm_use(conversation, usage)
            stop_waiting = not decision.suppress and await _stop_waiting(session, conversation)
            if (
                bot_decided
                and not decision.suppress
                and (stop_waiting or not await _bot_owns(session, conversation, case))
            ):
                return False
            before = _state_of(conversation)
            state = decision.state
            if turn is not None:
                await _record_turn(events, case.id, turn)
            messages = ConversationRepository(session)
            if decision.note is not None:
                await messages.add_message(
                    conversation.id, sender=MessageSender.SYSTEM, body=decision.note
                )
            # The desk's conversations hear nothing from the bot (R-31), except the one
            # STOP confirmation (R-20); send_bot_message() checks the opt-out list.
            bot_may_speak = decision.suppress or (
                conversation.handler is ConversationHandler.BOT and not stop_waiting
            )
            if decision.replies and bot_may_speak:
                body = render(
                    decision.replies,
                    decision.state.language,
                    topic=decision.topic,
                    today=ist_today(now),
                    brand=case.brand,
                    ops_contact=self._ops_contact,
                )
                reply = await send_bot_message(session, conversation, case, body)
                if reply is not None and state.stage is ConversationStage.CONFIRMING:
                    # Only a customer message after this one confirms it (R-15).
                    state = read_back_sent(state, message_id=reply.id)
                    await events.add(
                        case.id,
                        CaseEventKind.CONFIRMATION_REQUESTED,
                        CaseEventDetail(action=state.draft.action),
                    )
            if (
                before.stage is ConversationStage.CONFIRMING
                and state.stage is ConversationStage.SUBMITTING
                and not decision.suppress  # a STOP during a read-back confirms nothing
            ):
                await events.add(
                    case.id, CaseEventKind.CONFIRMED, CaseEventDetail(action=state.draft.action)
                )
            _store_state(conversation, state)
            if decision.suppress:
                # After the reply above: its confirmation is the last message they get.
                await SuppressionRepository(session).add(
                    case.customer_phone_hash, source_case_id=case.id
                )
                await events.add(case.id, CaseEventKind.OPTED_OUT)
            if decision.close is not None:
                await CaseRepository(session).close(case.id, decision.close)
            elif decision.hand_off and case.status is not CaseStatus.CLOSED:
                conversation.handler = ConversationHandler.DESK
                case.status = CaseStatus.HANDED_OFF
                await events.add(
                    case.id, CaseEventKind.ESCALATED, CaseEventDetail(reason=decision.escalation)
                )
            return True

    async def _give_up(self, conversation_id: uuid.UUID, message_id: int, body: str) -> None:
        """A message broke the bot: it counts as handled, and a person takes over.

        STOP is still honoured, with as little code as possible (R-20): the opt-out
        list and the case close here, and recover() sends the TMS opt-out. No
        confirmation is sent, since the reply path may be what broke. If this
        transaction fails too, the message stays unhandled and recover() retries it.
        """
        now = self._clock()
        async with self._sessions.begin() as session:
            conversation, case = (
                await session.execute(
                    _with_case().where(Conversation.id == conversation_id).with_for_update()
                )
            ).one()
            conversation.last_handled_message_id = message_id
            events = CaseEventRepository(session)
            await events.add(case.id, CaseEventKind.CUSTOMER_REPLIED)
            messages = ConversationRepository(session)
            if is_opt_out(body):
                await SuppressionRepository(session).add(
                    case.customer_phone_hash, source_case_id=case.id
                )
                await events.add(case.id, CaseEventKind.OPTED_OUT)
                await CaseRepository(session).close(case.id, CaseOutcome.OPTED_OUT)
                # Built afresh: the stored state may be what broke the bot.
                fresh = ConversationState(
                    language=conversation.language or FALLBACK_LANGUAGE,
                    pincode_checks=conversation.pincode_checks,
                )
                _store_state(conversation, opt_out(fresh, now=now, message_id=message_id).state)
                await messages.add_message(
                    conversation.id, sender=MessageSender.SYSTEM, body=NOTE_BOT_FAILED_ON_STOP
                )
                return
            await messages.add_message(
                conversation.id, sender=MessageSender.SYSTEM, body=NOTE_BOT_FAILED
            )
            if case.status is CaseStatus.IN_PROGRESS:
                conversation.handler = ConversationHandler.DESK
                case.status = CaseStatus.HANDED_OFF
                await events.add(
                    case.id,
                    CaseEventKind.ESCALATED,
                    CaseEventDetail(reason=EscalationReason.BOT_FAILED),
                )

    async def _next_unhandled(self, conversation_id: uuid.UUID) -> Message | None:
        async with self._sessions() as session:
            return await ConversationRepository(session).next_unhandled_message(conversation_id)

    async def _submitting(self) -> list[uuid.UUID]:
        query = (
            select(Conversation.id)
            .where(Conversation.stage == ConversationStage.SUBMITTING)
            .order_by(Conversation.updated_at)
            .limit(RECOVERY_BATCH_SIZE)
        )
        async with self._sessions() as session:
            return list((await session.scalars(query)).all())

    async def _with_stale_messages(self, stale_after: timedelta) -> list[uuid.UUID]:
        # The database clock on both sides: message times are written by it.
        waiting = exists().where(
            Message.conversation_id == Conversation.id,
            Message.sender == MessageSender.CUSTOMER,
            Message.id > func.coalesce(Conversation.last_handled_message_id, 0),
            Message.created_at <= func.now() - stale_after,
        )
        query = select(Conversation.id).where(waiting).limit(RECOVERY_BATCH_SIZE)
        async with self._sessions() as session:
            return list((await session.scalars(query)).all())

    @asynccontextmanager
    async def _conversation_lock(self, conversation_id: uuid.UUID) -> AsyncIterator[bool]:
        async with advisory_lock(
            self._lock_engine, LockNamespace.CONVERSATION, str(conversation_id)
        ) as held:
            yield held


async def _bot_owns(session: AsyncSession, conversation: Conversation, case: NdrCase) -> bool:
    """The bot may still act here: its conversation, an open case, not on the opt-out list."""
    if conversation.handler is not ConversationHandler.BOT:
        return False
    if case.status is not CaseStatus.IN_PROGRESS:
        return False
    return not await SuppressionRepository(session).is_suppressed(case.customer_phone_hash)


async def _stop_waiting(session: AsyncSession, conversation: Conversation) -> bool:
    """A customer STOP stored after the message being handled, not handled yet.

    Reads after `last_handled_message_id` as set in this transaction (autoflush)."""
    texts = await ConversationRepository(session).unhandled_customer_texts(conversation.id)
    return any(is_opt_out(text) for text in texts)


def _with_case() -> Select[tuple[Conversation, NdrCase]]:
    return select(Conversation, NdrCase).join(NdrCase, NdrCase.id == Conversation.case_id)


def _state_of(conversation: Conversation) -> ConversationState:
    return ConversationState(
        stage=conversation.stage,
        draft=Draft.model_validate(conversation.draft),
        language=conversation.language or FALLBACK_LANGUAGE,
        unclear_count=conversation.unclear_count,
        pincode_checks=conversation.pincode_checks,
    )


def _store_state(conversation: Conversation, state: ConversationState) -> None:
    conversation.stage = state.stage
    # Unset parts are left out: a finished flow stores {}.
    conversation.draft = state.draft.model_dump(mode="json", exclude_none=True)
    conversation.language = state.language
    conversation.unclear_count = state.unclear_count
    conversation.pincode_checks = state.pincode_checks


def _count_llm_use(conversation: Conversation, usage: LlmUsage) -> None:
    conversation.llm_calls += 1
    conversation.llm_prompt_tokens += usage.prompt_tokens
    conversation.llm_output_tokens += usage.output_tokens
    conversation.llm_thinking_tokens += usage.thinking_tokens


async def _record_turn(events: CaseEventRepository, case_id: uuid.UUID, turn: _Turn) -> None:
    understood = turn.understanding
    await events.add(
        case_id,
        CaseEventKind.INTENT_UNDERSTOOD,
        CaseEventDetail(intent=understood.intent, source=understood.source),
    )
    if turn.collected:
        await events.add(
            case_id,
            CaseEventKind.DETAILS_COLLECTED,
            CaseEventDetail.model_validate({"action": turn.action, "parts": turn.collected}),
        )
    if turn.pincode is not None:
        await events.add(
            case_id, CaseEventKind.PINCODE_CHECKED, CaseEventDetail(pincode_result=turn.pincode)
        )
