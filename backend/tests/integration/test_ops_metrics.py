"""The ops head's numbers (R-32, R-33): how many were rescued, and at what cost."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
from app.services.ops_metrics import RESCUE_OUTCOMES, LlmPrices, OpsMetricsService
from tests.factories import make_new_case

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]

ATTEMPT = datetime(2026, 12, 23, 6, 0, tzinfo=UTC)
PRICES = LlmPrices(input_inr_per_million=Decimal("10.00"), output_inr_per_million=Decimal("40.00"))


class Operation:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions

    async def case(
        self,
        status: CaseStatus = CaseStatus.PENDING,
        outcome: CaseOutcome | None = None,
        minutes_to_close: int = 30,
    ) -> uuid.UUID:
        async with self.sessions.begin() as session:
            case, _ = await CaseRepository(session).add_if_new(make_new_case())
            values: dict[str, object] = {"status": status, "attempted_at": ATTEMPT}
            if outcome is not None:
                values |= {
                    "outcome": outcome,
                    "closed_at": ATTEMPT + timedelta(minutes=minutes_to_close),
                }
            await session.execute(update(NdrCase).where(NdrCase.id == case.id).values(values))
            return case.id

    async def llm_use(self, case_id: uuid.UUID, prompt: int, output: int, thinking: int) -> None:
        async with self.sessions.begin() as session:
            conversation = await ConversationRepository(session).open(case_id, language=Language.EN)
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(
                    llm_calls=1,
                    llm_prompt_tokens=prompt,
                    llm_output_tokens=output,
                    llm_thinking_tokens=thinking,
                )
            )

    async def contact(
        self,
        case_id: uuid.UUID,
        *,
        minutes_after_attempt: int = 10,
        sender: MessageSender = MessageSender.BOT,
        handler: ConversationHandler = ConversationHandler.BOT,
    ) -> None:
        """A conversation whose first message (the opener) came this long after the attempt."""
        async with self.sessions.begin() as session:
            conversation = await ConversationRepository(session).open(case_id, language=Language.EN)
            message = await ConversationRepository(session).add_message(
                conversation.id, sender=sender, body="Hello"
            )
            await session.execute(
                update(Message)
                .where(Message.id == message.id)
                .values(created_at=ATTEMPT + timedelta(minutes=minutes_after_attempt))
            )
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(handler=handler)
            )

    async def rescued(self, minutes_to_close: int = 30) -> uuid.UUID:
        return await self.case(
            CaseStatus.CLOSED, CaseOutcome.REATTEMPT_BOOKED, minutes_to_close=minutes_to_close
        )


@pytest.fixture
async def operation(db_sessions: Sessions) -> AsyncIterator[Operation]:
    yield Operation(db_sessions)


def _service(operation: Operation, prices: LlmPrices | None = PRICES) -> OpsMetricsService:
    return OpsMetricsService(operation.sessions, prices=prices)


async def test_only_a_rescue_write_counts_as_rescued(operation: Operation) -> None:
    # Q3: rescued = the case closed with a write that saves the delivery.
    for outcome in CaseOutcome:
        await operation.case(CaseStatus.CLOSED, outcome)

    metrics = await _service(operation).snapshot()

    assert set(RESCUE_OUTCOMES) == {
        CaseOutcome.REATTEMPT_BOOKED,
        CaseOutcome.ADDRESS_UPDATED,
        CaseOutcome.PREPAID_SWITCHED,
    }
    assert metrics.rescued == len(RESCUE_OUTCOMES)
    assert metrics.by_outcome == dict.fromkeys(CaseOutcome, 1)


async def test_cases_are_counted_by_status(operation: Operation) -> None:
    for status in (CaseStatus.PENDING, CaseStatus.PENDING, CaseStatus.IN_PROGRESS):
        await operation.case(status)
    await operation.rescued()

    metrics = await _service(operation).snapshot()

    assert metrics.cases == 4
    assert metrics.by_status == {
        CaseStatus.PENDING: 2,
        CaseStatus.IN_PROGRESS: 1,
        CaseStatus.HANDED_OFF: 0,
        CaseStatus.CLOSED: 1,
    }


async def test_the_cost_per_rescue_comes_from_every_token_spent(operation: Operation) -> None:
    # Failed conversations cost too: their tokens are carried by the rescues.
    await operation.llm_use(await operation.rescued(), prompt=300_000, output=100_000, thinking=0)
    await operation.llm_use(await operation.rescued(), prompt=0, output=50_000, thinking=50_000)
    await operation.llm_use(await operation.case(), prompt=200_000, output=0, thinking=0)

    metrics = await _service(operation).snapshot()

    assert (metrics.llm_calls, metrics.llm_input_tokens, metrics.llm_output_tokens) == (
        3,
        500_000,
        200_000,
    )
    # 0.5 M input at 10 + 0.2 M output (thinking included) at 40 = 5 + 8 rupees.
    assert metrics.llm_cost_inr == Decimal("13.00")
    assert metrics.cost_per_rescue_inr == Decimal("6.50")


async def test_without_prices_the_cost_is_unknown_not_zero(operation: Operation) -> None:
    await operation.llm_use(await operation.rescued(), prompt=1_000, output=1_000, thinking=0)

    metrics = await _service(operation, prices=None).snapshot()

    assert metrics.llm_input_tokens == 1_000
    assert metrics.llm_cost_inr is None
    assert metrics.cost_per_rescue_inr is None


async def test_without_a_rescue_there_is_no_cost_per_rescue(operation: Operation) -> None:
    await operation.llm_use(await operation.case(), prompt=1_000_000, output=0, thinking=0)

    metrics = await _service(operation).snapshot()

    assert metrics.llm_cost_inr == Decimal("10.00")
    assert metrics.cost_per_rescue_inr is None


async def test_money_is_rounded_to_the_paisa(operation: Operation) -> None:
    await operation.llm_use(await operation.rescued(), prompt=1_234, output=0, thinking=0)

    metrics = await _service(operation).snapshot()

    assert metrics.llm_cost_inr == Decimal("0.01")  # 0.01234 rupees


async def test_the_median_time_runs_from_the_failed_attempt_to_the_rescue(
    operation: Operation,
) -> None:
    for minutes in (30, 60, 120):
        await operation.rescued(minutes_to_close=minutes)
    await operation.case(CaseStatus.CLOSED, CaseOutcome.RTO_REQUESTED, minutes_to_close=5)

    metrics = await _service(operation).snapshot()

    assert metrics.median_minutes_to_rescue == 60


async def test_an_empty_operation_has_zeros_and_no_averages(operation: Operation) -> None:
    metrics = await _service(operation).snapshot()

    assert (metrics.cases, metrics.rescued, metrics.llm_calls) == (0, 0, 0)
    assert metrics.by_outcome == dict.fromkeys(CaseOutcome, 0)
    assert metrics.llm_cost_inr == Decimal("0.00")
    assert metrics.cost_per_rescue_inr is None
    assert metrics.median_minutes_to_rescue is None
    assert (metrics.contacted, metrics.resolved, metrics.escalated, metrics.rto_confirmed) == (
        0,
        0,
        0,
        0,
    )
    assert (metrics.rescued_share_of_contacted, metrics.rescued_share_of_cases) == (None, None)
    assert metrics.median_minutes_to_resolve is None
    assert metrics.median_minutes_to_first_contact is None


# ---------- Phase 17: the funnel, with its denominators ----------


async def test_contacted_counts_customers_who_got_a_message(operation: Operation) -> None:
    contacted = await operation.case(CaseStatus.IN_PROGRESS)
    await operation.contact(contacted)
    await operation.case()  # pending: nobody contacted yet
    blocked = await operation.case(CaseStatus.HANDED_OFF)
    # The opener was blocked (K4): only an internal note, the customer heard nothing.
    await operation.contact(blocked, sender=MessageSender.SYSTEM, handler=ConversationHandler.DESK)

    metrics = await _service(operation).snapshot()

    assert (metrics.cases, metrics.contacted) == (3, 1)


async def test_the_rescue_rate_names_its_denominator(operation: Operation) -> None:
    rescued = await operation.rescued()
    await operation.contact(rescued)
    for _ in range(3):
        await operation.contact(await operation.case(CaseStatus.IN_PROGRESS))
    for _ in range(4):
        await operation.case()  # not contacted

    metrics = await _service(operation).snapshot()

    assert (metrics.rescued, metrics.contacted, metrics.cases) == (1, 4, 8)
    assert metrics.rescued_share_of_contacted == 0.25
    assert metrics.rescued_share_of_cases == 0.125


async def test_resolved_escalated_and_returns_confirmed_are_counted(operation: Operation) -> None:
    await operation.rescued()
    await operation.case(CaseStatus.CLOSED, CaseOutcome.RTO_REQUESTED)
    await operation.case(CaseStatus.CLOSED, CaseOutcome.RTO_REQUESTED)
    desk = await operation.case(CaseStatus.HANDED_OFF)
    await operation.contact(desk, handler=ConversationHandler.DESK)
    closed_by_desk = await operation.case(CaseStatus.CLOSED, CaseOutcome.CLOSED_BY_DESK)
    await operation.contact(closed_by_desk, handler=ConversationHandler.DESK)
    await operation.case(CaseStatus.IN_PROGRESS)

    metrics = await _service(operation).snapshot()

    assert (metrics.resolved, metrics.escalated, metrics.rto_confirmed) == (4, 2, 2)


async def test_the_median_time_to_resolve_covers_every_outcome(operation: Operation) -> None:
    await operation.rescued(minutes_to_close=30)
    await operation.case(CaseStatus.CLOSED, CaseOutcome.OPTED_OUT, minutes_to_close=60)
    await operation.case(CaseStatus.CLOSED, CaseOutcome.CLOSED_BY_DESK, minutes_to_close=240)
    await operation.case(CaseStatus.IN_PROGRESS)  # open: not resolved

    metrics = await _service(operation).snapshot()

    assert metrics.median_minutes_to_resolve == 60


async def test_the_median_time_to_first_contact_runs_from_the_failed_attempt(
    operation: Operation,
) -> None:
    for minutes in (5, 20, 90):
        await operation.contact(
            await operation.case(CaseStatus.IN_PROGRESS), minutes_after_attempt=minutes
        )
    await operation.case()  # never contacted: no time to count

    metrics = await _service(operation).snapshot()

    assert metrics.median_minutes_to_first_contact == 20
