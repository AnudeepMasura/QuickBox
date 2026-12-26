"""The harness's printed report: counts and ids only, and an honest label per mode."""

from decimal import Decimal
from typing import Any

from app.integrations.llm import LlmUsage
from app.services.ops_metrics import LlmPrices
from evals.replay import LlmMode, render
from evals.scoring import Report

USAGE = LlmUsage(prompt_tokens=100_000, output_tokens=20_000, thinking_tokens=5_000)


def report(**values: Any) -> Report:
    base: dict[str, Any] = {
        "passed": 1,
        "total": 2,
        "by_action": {"reattempt": (1, 2)},
        "by_language": {"en": (1, 2)},
        "by_reason": {"CUSTOMER_NOT_REACHABLE": (1, 2)},
        "by_check": {"action": (2, 2), "params": (1, 2)},
        "right_writes": 1,
        "writes_made": 2,
        "writes_wanted": 2,
        "failures": [("conv_test_002", ("params",))],
    }
    return Report(**(base | values))


def test_an_oracle_run_says_it_is_an_upper_bound() -> None:
    assert "upper bound" in render(report(), mode=LlmMode.ORACLE, llm_calls=3)


def test_a_rules_only_run_says_so() -> None:
    assert "rules only" in render(report(), mode=LlmMode.NONE, llm_calls=0)


def test_no_writes_at_all_reads_as_not_applicable() -> None:
    empty = report(right_writes=0, writes_made=0, writes_wanted=0)

    assert "n/a" in render(empty, mode=LlmMode.NONE, llm_calls=0)


def test_each_failing_conversation_is_listed_with_the_checks_it_failed() -> None:
    assert "conv_test_002: params" in render(report(), mode=LlmMode.NONE, llm_calls=0)


def test_a_run_shows_its_tokens_and_failed_calls() -> None:
    # Phase 19: usage, and the calls that failed (each one left a message unclear).
    text = render(report(), mode=LlmMode.GEMINI, llm_calls=3, usage=USAGE, llm_failures=1)

    assert "LLM tokens  prompt 100000, output 20000, thinking 5000" in text
    assert "LLM calls failed  1" in text


def test_without_prices_the_cost_says_why_it_is_missing() -> None:
    text = render(report(), mode=LlmMode.GEMINI, llm_calls=3, usage=USAGE)

    assert "LLM cost  not computed: no prices set" in text


def test_with_prices_the_cost_is_in_rupees_thinking_billed_as_output() -> None:
    prices = LlmPrices(input_inr_per_million=Decimal(10), output_inr_per_million=Decimal(40))

    text = render(report(), mode=LlmMode.GEMINI, llm_calls=3, usage=USAGE, prices=prices)

    # 100 000 x 10 / 1M + (20 000 + 5 000) x 40 / 1M = 1.00 + 1.00
    assert "LLM cost  INR 2.0000" in text
