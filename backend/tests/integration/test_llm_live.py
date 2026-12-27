"""Smoke test against the configured LLM. Opt-in: uv run pytest --run-llm-live -m llm_live

Three synthetic messages (no customer data), three billed calls. Proves what the
fakes cannot: that the provider accepts our JSON schema and answers in it.
"""

from collections.abc import AsyncIterator

import httpx2
import pytest

from app.agents.understanding import Intent, Source, UnderstandingAgent
from app.core.config import Settings
from app.integrations.llm.factory import build_llm_client

pytestmark = [pytest.mark.integration, pytest.mark.llm_live, pytest.mark.anyio]


@pytest.fixture
async def live_agent(live_settings: Settings) -> AsyncIterator[UnderstandingAgent]:
    async with httpx2.AsyncClient() as http:
        llm = build_llm_client(live_settings, http=http)
        if llm is None:
            pytest.skip("Selected LLM provider key or model not configured")
        yield UnderstandingAgent(llm)


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        # Wordings no rule settles (Phase 12 rules settle the plain ones first).
        ("Cash ka intezaam nahi ho paya, koi aur tareeka hai?", Intent.PAY_ONLINE),
        ("Ye maine kabhi manga hi nahi tha", Intent.RETURN_ORDER),
        ("Discount do toh le lunga", Intent.ASKS_DISCOUNT_OR_REFUND),
    ],
)
async def test_provider_classifies_in_our_schema(
    live_agent: UnderstandingAgent, message: str, intent: Intent
) -> None:
    understanding = await live_agent.understand(message)

    assert understanding.source is Source.LLM
    assert understanding.intent is intent
    assert understanding.usage is not None
    assert understanding.usage.total_tokens > 0
