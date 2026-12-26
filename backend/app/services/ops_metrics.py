"""The ops head's numbers (R-32, R-33; docs/10-ops-dashboard.md).

- Rescued (Q3): the case closed with a write that saves the delivery (re-attempt,
  address, prepaid). A case the desk closed by hand is counted apart: nothing of
  ours proves it was saved.
- Cost per rescued shipment (Q4): every LLM token spent, on any conversation,
  priced from Settings, divided by the rescued count. Failed conversations cost
  too, and the rescues carry them. Without prices the cost is unknown, not zero.
- The funnel (Phase 17): contacted = the customer got a message (bot or desk; a blocked
  opener is not a contact). Rescue rates name their denominator. A rescue is a recovery
  action written to the TMS, not a delivery: the TMS reports no deliveries.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Float, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import Conversation, Message, NdrCase
from app.models.enums import CaseOutcome, CaseStatus, ConversationHandler, MessageSender
from app.schemas.ops import OpsMetrics

RESCUE_OUTCOMES = (
    CaseOutcome.REATTEMPT_BOOKED,
    CaseOutcome.ADDRESS_UPDATED,
    CaseOutcome.PREPAID_SWITCHED,
)
TOKENS_PER_PRICE_UNIT = 1_000_000
PAISA = Decimal("0.01")
SECONDS_PER_MINUTE = 60
# Messages the customer sees: the first one is the contact.
CUSTOMER_FACING = (MessageSender.BOT, MessageSender.DESK)


class LlmPrices(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_inr_per_million: Decimal
    output_inr_per_million: Decimal

    @classmethod
    def from_settings(cls, settings: Settings) -> "LlmPrices | None":
        """None unless both prices are set (Settings refuses one without the other)."""
        input_price = settings.llm_inr_per_million_input_tokens
        output_price = settings.llm_inr_per_million_output_tokens
        if input_price is None or output_price is None:
            return None
        return cls(input_inr_per_million=input_price, output_inr_per_million=output_price)

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        """Exact, unrounded rupees."""
        return (
            Decimal(input_tokens) * self.input_inr_per_million
            + Decimal(output_tokens) * self.output_inr_per_million
        ) / TOKENS_PER_PRICE_UNIT


class OpsMetricsService:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, prices: LlmPrices | None
    ) -> None:
        self._sessions = sessions
        self._prices = prices

    async def snapshot(self) -> OpsMetrics:
        async with self._sessions() as session:
            by_status = await _by_status(session)
            by_outcome = await _by_outcome(session)
            calls, input_tokens, output_tokens = (
                await session.execute(
                    select(
                        func.coalesce(func.sum(Conversation.llm_calls), 0),
                        func.coalesce(func.sum(Conversation.llm_prompt_tokens), 0),
                        func.coalesce(
                            func.sum(
                                Conversation.llm_output_tokens + Conversation.llm_thinking_tokens
                            ),
                            0,
                        ),
                    )
                )
            ).one()
            median = await session.scalar(
                select(_median_seconds(NdrCase.closed_at - NdrCase.attempted_at)).where(
                    NdrCase.outcome.in_(RESCUE_OUTCOMES)
                )
            )
            to_resolve = await session.scalar(
                select(_median_seconds(NdrCase.closed_at - NdrCase.attempted_at)).where(
                    NdrCase.status == CaseStatus.CLOSED
                )
            )
            first_contact = (
                select(
                    Conversation.case_id.label("case_id"),
                    func.min(Message.created_at).label("first_at"),
                )
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Message.sender.in_(CUSTOMER_FACING))
                .group_by(Conversation.case_id)
                .subquery()
            )
            contacted, to_contact = (
                await session.execute(
                    select(
                        func.count(),
                        _median_seconds(first_contact.c.first_at - NdrCase.attempted_at),
                    )
                    .select_from(first_contact)
                    .join(NdrCase, NdrCase.id == first_contact.c.case_id)
                )
            ).one()
            escalated = await session.scalar(
                select(func.count())
                .select_from(Conversation)
                .where(Conversation.handler == ConversationHandler.DESK)
            )
        rescued = sum(by_outcome[outcome] for outcome in RESCUE_OUTCOMES)
        cases = sum(by_status.values())
        cost = None if self._prices is None else self._prices.cost(input_tokens, output_tokens)
        return OpsMetrics(
            cases=cases,
            by_status=by_status,
            by_outcome=by_outcome,
            rescued=rescued,
            llm_calls=calls,
            llm_input_tokens=input_tokens,
            llm_output_tokens=output_tokens,
            llm_cost_inr=None if cost is None else _rupees(cost),
            cost_per_rescue_inr=None if cost is None or rescued == 0 else _rupees(cost / rescued),
            median_minutes_to_rescue=_minutes(median),
            contacted=contacted,
            resolved=by_status[CaseStatus.CLOSED],
            escalated=escalated or 0,
            rto_confirmed=by_outcome[CaseOutcome.RTO_REQUESTED],
            rescued_share_of_contacted=_share(rescued, contacted),
            rescued_share_of_cases=_share(rescued, cases),
            median_minutes_to_resolve=_minutes(to_resolve),
            median_minutes_to_first_contact=_minutes(to_contact),
        )


async def _by_status(session: AsyncSession) -> dict[CaseStatus, int]:
    rows = await session.execute(select(NdrCase.status, func.count()).group_by(NdrCase.status))
    return dict.fromkeys(CaseStatus, 0) | {status: count for status, count in rows}


async def _by_outcome(session: AsyncSession) -> dict[CaseOutcome, int]:
    rows = await session.execute(
        select(NdrCase.outcome, func.count())
        .where(NdrCase.outcome.is_not(None))
        .group_by(NdrCase.outcome)
    )
    counted = dict.fromkeys(CaseOutcome, 0)
    for outcome, count in rows:
        if outcome is not None:  # excluded by the query; narrows the type
            counted[outcome] = count
    return counted


def _rupees(amount: Decimal) -> Decimal:
    return amount.quantize(PAISA, rounding=ROUND_HALF_UP)


def _median_seconds(interval: Any) -> Any:
    return func.percentile_cont(0.5).within_group(cast(func.extract("epoch", interval), Float))


def _minutes(seconds: float | None) -> float | None:
    return None if seconds is None else seconds / SECONDS_PER_MINUTE


def _share(part: int, whole: int) -> float | None:
    """`part` of `whole`, or None: a rate over nothing is unknown, not zero."""
    return None if whole == 0 else part / whole
