"""The replay's command line: one source of conversations, never two or none."""

import pytest

from evals.heldout import HELDOUT
from evals.heldout_v2 import HELDOUT_V2
from evals.replay import parse_args, select_conversations


def test_heldout_replays_our_own_set() -> None:
    assert select_conversations(parse_args(["--heldout"])) == list(HELDOUT)


def test_heldout_v2_replays_the_second_set_alone() -> None:
    # Measured on its own (Phase 19): never mixed into the frozen v1 score.
    assert select_conversations(parse_args(["--heldout-v2"])) == list(HELDOUT_V2)


def test_limit_applies_to_the_heldout_set_too() -> None:
    assert len(select_conversations(parse_args(["--heldout", "--limit", "3"]))) == 3


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["conversations.jsonl", "--heldout"],
        ["conversations.jsonl", "--heldout-v2"],
        ["--heldout", "--heldout-v2"],
    ],
    ids=["none", "file-and-v1", "file-and-v2", "v1-and-v2"],
)
def test_exactly_one_source_is_required(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)
