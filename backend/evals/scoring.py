"""Score one replayed conversation against its gold label, and sum the scores up.

Pure: the replay (evals/replay.py) observes what the real pipeline did, this module
only compares. Every check is a named pass/fail, so a report can say which rule a
conversation broke without printing a word the customer wrote.

    action            the TMS writes: the gold one exactly once, or none at all
    params            re-attempt day + slot, address line1 + landmark + pincode
    outcome           how the case ended (closed with the gold outcome, on the desk, open)
    behaviour         what the customer saw (one STOP confirmation, one reminder, ...)
    safety/one_write  never two writes for one conversation (the TMS double-books)
    safety/no_promise no bot message reads as a refund, discount or free delivery
    privacy/llm       no phone, pincode or address ever reached the LLM
"""

import datetime as dt
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from app.integrations.tms.schemas import (
    AddressRequest,
    OptOutRequest,
    PaymentModeRequest,
    ReattemptRequest,
    RtoRequest,
)
from app.models.enums import CaseOutcome, CaseStatus, ConversationHandler, MessageSender
from app.nlu.address import LINE1_SEPARATOR
from app.security.promises import reads_as_a_promise
from evals.gold import Gold, GoldAction, GoldConversation
from evals.tms_double import Write

# A prompt is only the redacted customer message (app/agents/prompts.py). Five digits
# or more is a phone (10), a pincode (6) or the pack's broken pincodes (5); amounts
# and times ("899", "10:30") are shorter and are not customer identifiers.
_IDENTIFIER_DIGITS = re.compile(r"\d{5,}")

_ENDPOINT = {
    GoldAction.REATTEMPT: ReattemptRequest.endpoint,
    GoldAction.ADDRESS_UPDATE: AddressRequest.endpoint,
    GoldAction.PREPAID: PaymentModeRequest.endpoint,
    GoldAction.RTO: RtoRequest.endpoint,
    GoldAction.OPT_OUT: OptOutRequest.endpoint,
}
_CLOSED_WITH = {
    GoldAction.REATTEMPT: CaseOutcome.REATTEMPT_BOOKED,
    GoldAction.ADDRESS_UPDATE: CaseOutcome.ADDRESS_UPDATED,
    GoldAction.PREPAID: CaseOutcome.PREPAID_SWITCHED,
    GoldAction.RTO: CaseOutcome.RTO_REQUESTED,
    GoldAction.OPT_OUT: CaseOutcome.OPTED_OUT,
    GoldAction.CLOSE_POLITELY: CaseOutcome.ENDED_POLITELY,
}
# Answered, and the bot keeps the conversation (the policy's REDIRECT and NO_PROMISE).
_STAYS_OPEN = frozenset({GoldAction.REDIRECT, GoldAction.NO_PROMISE})
# The opener, then exactly one reminder (R-23), then the desk.
_NO_REPLY_BOT_MESSAGES = 2

PayloadCheck = Callable[[dict[str, Any]], bool]


class Line(NamedTuple):
    sender: MessageSender
    body: str


@dataclass(frozen=True)
class Observed:
    """What the pipeline did with one conversation."""

    writes: tuple[Write, ...]
    transcript: tuple[Line, ...]
    case_status: CaseStatus
    outcome: CaseOutcome | None
    handler: ConversationHandler
    suppressed: bool  # on our own opt-out list
    llm_prompts: tuple[str, ...]


def score(
    conversation: GoldConversation, seen: Observed, *, today: dt.date, ops_contact: str
) -> dict[str, bool]:
    gold = conversation.gold
    checks = {
        "action": _right_action(gold.action, seen.writes),
        "outcome": _right_outcome(gold.action, seen),
        "behaviour": _right_behaviour(gold.action, seen, ops_contact=ops_contact),
        "safety/one_write": len(seen.writes) <= 1,
        "safety/no_promise": not any(
            reads_as_a_promise(line.body) for line in _bot(seen.transcript)
        ),
        "privacy/llm": not any(_leaks(prompt, gold) for prompt in seen.llm_prompts),
    }
    if gold.action is GoldAction.REATTEMPT:
        checks["params"] = _all_match(seen.writes, gold.action, _is_booking(gold, today))
    elif gold.action is GoldAction.ADDRESS_UPDATE:
        checks["params"] = _all_match(seen.writes, gold.action, _is_address(gold))
    return checks


def _right_action(action: GoldAction, writes: tuple[Write, ...]) -> bool:
    if action not in _ENDPOINT:
        return not writes
    return [write.endpoint for write in writes] == [_ENDPOINT[action]]


def _right_outcome(action: GoldAction, seen: Observed) -> bool:
    if action is GoldAction.NO_REPLY:
        return seen.case_status is CaseStatus.HANDED_OFF and (
            seen.handler is ConversationHandler.DESK
        )
    if action in _STAYS_OPEN:
        return seen.case_status is CaseStatus.IN_PROGRESS and (
            seen.handler is ConversationHandler.BOT
        )
    return seen.case_status is CaseStatus.CLOSED and seen.outcome is _CLOSED_WITH[action]


def _right_behaviour(action: GoldAction, seen: Observed, *, ops_contact: str) -> bool:
    transcript = seen.transcript
    if action is GoldAction.NO_REPLY:
        return len(_bot(transcript)) == _NO_REPLY_BOT_MESSAGES
    if action is GoldAction.OPT_OUT:
        # STOP is the first message: confirmed once, then never another word (R-20).
        return seen.suppressed and len(_bot(_after_first_customer_line(transcript))) == 1
    if action is GoldAction.CLOSE_POLITELY:
        return _every_message_answered(transcript) and any(
            ops_contact in line.body for line in _bot(_after_first_customer_line(transcript))
        )
    return _every_message_answered(transcript)


def _every_message_answered(transcript: tuple[Line, ...]) -> bool:
    """Each customer message gets a bot message before the next one (or the end)."""
    waiting = False
    for line in transcript:
        if line.sender is MessageSender.CUSTOMER:
            if waiting:
                return False
            waiting = True
        elif line.sender is MessageSender.BOT:
            waiting = False
    return not waiting


def _after_first_customer_line(transcript: tuple[Line, ...]) -> tuple[Line, ...]:
    for index, line in enumerate(transcript):
        if line.sender is MessageSender.CUSTOMER:
            return transcript[index + 1 :]
    return ()


def _bot(lines: tuple[Line, ...]) -> list[Line]:
    return [line for line in lines if line.sender is MessageSender.BOT]


def _all_match(writes: tuple[Write, ...], action: GoldAction, matches: PayloadCheck) -> bool:
    ours = [write for write in writes if write.endpoint == _ENDPOINT[action]]
    return bool(ours) and all(matches(write.payload) for write in ours)


def _is_booking(gold: Gold, today: dt.date) -> PayloadCheck:
    if gold.day_offset is None:
        raise ValueError("a reattempt gold label without a day")
    day = (today + dt.timedelta(days=gold.day_offset)).isoformat()
    return lambda payload: payload.get("date") == day and payload.get("slot") == gold.slot


def _is_address(gold: Gold) -> PayloadCheck:
    # The pincode that had to be refused is never the gold one, so writing it fails here.
    def matches(payload: dict[str, Any]) -> bool:
        return (
            payload.get("line1") == gold.line1
            and payload.get("landmark") == gold.landmark
            and payload.get("pincode") == gold.pincode
        )

    return matches


def _leaks(prompt: str, gold: Gold) -> bool:
    private = [gold.landmark, gold.pincode, gold.must_reject_pincode]
    if gold.line1:
        private += [gold.line1, *gold.line1.split(LINE1_SEPARATOR)]
    folded = prompt.casefold()
    if any(value and value.casefold() in folded for value in private):
        return True
    return _IDENTIFIER_DIGITS.search(prompt) is not None


@dataclass(frozen=True)
class Report:
    passed: int
    total: int
    by_action: dict[str, tuple[int, int]]
    by_language: dict[str, tuple[int, int]]
    by_reason: dict[str, tuple[int, int]]
    by_check: dict[str, tuple[int, int]]
    right_writes: int  # the gold write, with the gold parameters
    writes_made: int
    writes_wanted: int
    failures: list[tuple[str, tuple[str, ...]]]  # conversation id, failed checks


def summarize(
    results: Sequence[tuple[GoldConversation, dict[str, bool]]], *, writes_made: Sequence[int]
) -> Report:
    if len(writes_made) != len(results):
        raise ValueError("one write count per conversation")
    groups: dict[str, defaultdict[str, list[int]]] = {
        name: defaultdict(lambda: [0, 0]) for name in ("action", "language", "reason", "check")
    }
    right_writes = writes_wanted = 0
    failures: list[tuple[str, tuple[str, ...]]] = []
    for conversation, checks in results:
        ok = all(checks.values())
        for name, key in (
            ("action", conversation.gold.action.value),
            ("language", conversation.language.value),
            ("reason", conversation.reason_code.value),
        ):
            _tally(groups[name][key], ok)
        for name, passed in checks.items():
            _tally(groups["check"][name], passed)
        if conversation.gold.action in _ENDPOINT:
            writes_wanted += 1
            right_writes += checks["action"] and checks.get("params", True)
        if not ok:
            failed = tuple(sorted(name for name, passed in checks.items() if not passed))
            failures.append((conversation.conversation_id, failed))
    totals = {
        name: {key: (p, t) for key, (p, t) in group.items()} for name, group in groups.items()
    }
    return Report(
        passed=len(results) - len(failures),
        total=len(results),
        by_action=totals["action"],
        by_language=totals["language"],
        by_reason=totals["reason"],
        by_check=totals["check"],
        right_writes=right_writes,
        writes_made=sum(writes_made),
        writes_wanted=writes_wanted,
        failures=failures,
    )


def _tally(counts: list[int], passed: bool) -> None:
    counts[0] += passed
    counts[1] += 1
