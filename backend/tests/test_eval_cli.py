"""The replay's command line: one source of conversations, never two or none."""

import pytest

from evals.heldout import HELDOUT
from evals.replay import parse_args, select_conversations


def test_heldout_replays_our_own_set() -> None:
    assert select_conversations(parse_args(["--heldout"])) == list(HELDOUT)


def test_limit_applies_to_the_heldout_set_too() -> None:
    assert len(select_conversations(parse_args(["--heldout", "--limit", "3"]))) == 3


@pytest.mark.parametrize("argv", [[], ["conversations.jsonl", "--heldout"]], ids=["none", "both"])
def test_exactly_one_source_is_required(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)
