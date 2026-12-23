"""Score the language rules (app/nlu, redaction) against the pilot's gold conversations.

    uv run python -m evals.rules ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl

Prints counts only, never a message or a gold value: the pack is customer-shaped
data and stays out of logs and terminals that get pasted around.
"""

import argparse
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.agents.understanding import Intent, read_locally
from app.integrations.tms.schemas import Slot
from app.models.enums import Language
from app.nlu.address import LINE1_SEPARATOR, parse_address
from app.nlu.confirmation import Confirmation, confirmation
from app.nlu.language import detect_language
from app.nlu.opt_out import is_opt_out
from app.nlu.schedule import day_offset, slot
from app.security.redaction import redact

# Gold actions whose last turn is the customer's "yes" to our read-back.
CONFIRMED_ACTIONS = frozenset({"reattempt", "address_update", "prepaid", "rto"})
# What the first message of each gold action asks for.
EXPECTED_INTENT = {
    "reattempt": Intent.RESCHEDULE,
    "address_update": Intent.ADDRESS_CHANGE,
    "prepaid": Intent.PAY_ONLINE,
    "rto": Intent.RETURN_ORDER,
    "opt_out": Intent.OPT_OUT,
    "close_politely": Intent.ABUSE,
    "redirect": Intent.OFF_TOPIC,
    "no_promise": Intent.ASKS_DISCOUNT_OR_REFUND,
}
_LEFTOVER_NUMBER = re.compile(r"\d{3,}")


class _Gold(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)

    action: str
    day_offset: int | None = None
    slot: Slot | None = None
    line1: str | None = Field(default=None, repr=False)
    landmark: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)
    must_reject_pincode: str | None = Field(default=None, repr=False)


class GoldConversation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)

    language: Language
    customer_turns: list[str] = Field(repr=False)
    gold: _Gold


@dataclass
class Tally:
    hits: int = 0
    total: int = 0

    def add(self, hit: bool) -> None:
        self.hits += hit
        self.total += 1


def score(conversations: Iterable[GoldConversation]) -> dict[str, Tally]:
    report: defaultdict[str, Tally] = defaultdict(Tally)
    for conversation in conversations:
        if conversation.customer_turns:
            _score_one(conversation, report)
    return dict(report)


def _score_one(conversation: GoldConversation, report: defaultdict[str, Tally]) -> None:
    gold, turns = conversation.gold, conversation.customer_turns
    first = turns[0]

    for turn in turns:
        report[f"language/{conversation.language}"].add(
            detect_language(turn) == conversation.language
        )
        if gold.action == "opt_out":
            report["opt_out/recall"].add(is_opt_out(turn))
        else:
            report["opt_out/no_false_alarm"].add(not is_opt_out(turn))
        if gold.action == "address_update":
            report["redaction/no_leak"].add(not _leaks(redact(turn), gold))
        else:
            report["redaction/untouched"].add(redact(turn) == turn)
            parsed = parse_address(turn)
            report["address/no_false_address"].add(parsed is None or parsed.line1 is None)

    if gold.action in CONFIRMED_ACTIONS:
        report["confirm/final_yes"].add(confirmation(turns[-1]) is Confirmation.YES)
        for turn in turns[:-1]:
            report["confirm/request_is_not_yes_no"].add(confirmation(turn) is None)

    day, time_slot = day_offset(first), slot(first)
    if gold.action == "reattempt":
        report["reattempt/day"].add(day == gold.day_offset)
        report["reattempt/slot"].add(time_slot == gold.slot)
        report["reattempt/both"].add((day, time_slot) == (gold.day_offset, gold.slot))
    else:
        report["reattempt/no_false_booking"].add(day is None or time_slot is None)

    if gold.action == "address_update":
        _score_address(turns, gold, report)

    # A wrong local decision never reaches the LLM, so precision matters most here.
    local = read_locally(first)
    report[f"fast_path/{gold.action}"].add(local is not None)
    if local is not None:
        report["fast_path/right_intent"].add(local.intent is EXPECTED_INTENT.get(gold.action))


def _score_address(turns: list[str], gold: _Gold, report: defaultdict[str, Tally]) -> None:
    parsed = parse_address(turns[0])
    report["address/line1"].add(parsed is not None and parsed.line1 == gold.line1)
    report["address/landmark"].add(parsed is not None and parsed.landmark == gold.landmark)
    if gold.must_reject_pincode:
        rejected = parsed is not None and parsed.invalid_pincode and parsed.pincode is None
        report["address/bad_pincode_rejected"].add(rejected)
        correction = parse_address(turns[1]) if len(turns) > 1 else None
        report["address/pincode"].add(
            correction is not None
            and correction.pincode == gold.pincode
            and correction.line1 is None
        )
    else:
        report["address/pincode"].add(parsed is not None and parsed.pincode == gold.pincode)


def _leaks(redacted: str, gold: _Gold) -> bool:
    private = [gold.landmark, gold.pincode, gold.must_reject_pincode]
    if gold.line1:
        private += [gold.line1, *gold.line1.split(LINE1_SEPARATOR)]
    if any(value and value in redacted for value in private):
        return True
    return _LEFTOVER_NUMBER.search(redacted) is not None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("conversations", type=Path, help="sample_conversations.jsonl")
    path = parser.parse_args(argv).conversations
    with path.open(encoding="utf-8") as lines:
        conversations = [
            GoldConversation.model_validate_json(line) for line in lines if line.strip()
        ]
    report = score(conversations)
    width = max(len(name) for name in report)
    print(f"{len(conversations)} conversations")
    for name in sorted(report):
        tally = report[name]
        print(f"{name:<{width}}  {tally.hits:4d}/{tally.total:<4d} {tally.hits / tally.total:6.1%}")


if __name__ == "__main__":
    main(sys.argv[1:])
