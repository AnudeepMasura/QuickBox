"""The ops head's numbers (R-32, R-33; docs/10-ops-dashboard.md).

- Rescued (Q3): the case closed with a write that saves the delivery (re-attempt,
  address, prepaid). A case the desk closed by hand is counted apart: nothing of
  ours proves it was saved.
- Cost per rescued shipment (Q4): every LLM token spent, on any conversation,
  priced from Settings, divided by the rescued count. Failed conversations cost
  too, and the rescues carry them. Without prices the cost is unknown, not zero.
"""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import Conversation, NdrCase
from app.models.enums import CaseOutcome, CaseStatus
from app.schemas.ops import OpsMetrics

RESCUE_OUTCOMES = (
    CaseOutcome.REATTEMPT_BOOKED,
    CaseOutcome.ADDRESS_UPDATED,
    CaseOutcome.PREPAID_SWITCHED,
)
TOKENS_PER_PRICE_UNIT = 1_000_000
PAISA = Decimal("0.01")
SECONDS_PER_MINUTE = 60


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
                select(
                    func.percentile_cont(0.5).within_group(
                        func.extract("epoch", NdrCase.closed_at - NdrCase.attempted_at)
                    )
                ).where(NdrCase.outcome.in_(RESCUE_OUTCOMES))
            )
        rescued = sum(by_outcome[outcome] for outcome in RESCUE_OUTCOMES)
        cost = None if self._prices is None else self._prices.cost(input_tokens, output_tokens)
        return OpsMetrics(
            cases=sum(by_status.values()),
            by_status=by_status,
            by_outcome=by_outcome,
            rescued=rescued,
            llm_calls=calls,
            llm_input_tokens=input_tokens,
            llm_output_tokens=output_tokens,
            llm_cost_inr=None if cost is None else _rupees(cost),
            cost_per_rescue_inr=None if cost is None or rescued == 0 else _rupees(cost / rescued),
            median_minutes_to_rescue=None if median is None else median / SECONDS_PER_MINUTE,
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
