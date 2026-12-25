"""The harness's printed report: counts and ids only, and an honest label per mode."""

from typing import Any

from evals.replay import LlmMode, render
from evals.scoring import Report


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
