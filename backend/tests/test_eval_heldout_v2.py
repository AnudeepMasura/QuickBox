"""The second held-out set (Phase 19): synthetic, shaped like the pack, frozen.

It is measured on its own, so it must stay apart from v1 (no shared id or line) and
must never be tuned to a rule: the fingerprint below fails on any change.
"""

import calendar
import datetime as dt
import hashlib
import json
import re
from collections import Counter

from app.models.enums import Language
from evals.gold import CONFIRMED_ACTIONS, GoldAction
from evals.heldout import HELDOUT
from evals.heldout_v2 import HELDOUT_V2
from evals.replay import REFERENCE_NOW

SINGLE_TURN = (
    GoldAction.OPT_OUT,
    GoldAction.CLOSE_POLITELY,
    GoldAction.REDIRECT,
    GoldAction.NO_PROMISE,
)
# Written and committed before the set was first run. Never update this to make a rule
# pass: a changed line is a new case, and a new case goes into a new set.
FROZEN_FINGERPRINT = "2c566ec88dbd3eb3bdb8d7042bd0df51f1e9d78d1a0be2fea0db7be9545d3964"
LAST_DAY_OFFSET = 3  # the re-attempt window: today to +3 days (docs/01)


def test_the_set_is_frozen() -> None:
    canonical = json.dumps(
        [conversation.model_dump(mode="json") for conversation in HELDOUT_V2],
        ensure_ascii=False,
        sort_keys=True,
    )

    assert hashlib.sha256(canonical.encode()).hexdigest() == FROZEN_FINGERPRINT


def test_ids_are_unique_and_never_look_like_the_pack_or_v1() -> None:
    ids = [conversation.conversation_id for conversation in HELDOUT_V2]

    assert len(ids) == len(set(ids))
    assert all(conversation_id.startswith("HV2-") for conversation_id in ids)
    assert not set(ids) & {conversation.conversation_id for conversation in HELDOUT}


def test_no_line_is_borrowed_from_v1() -> None:
    v1_lines = {turn for conversation in HELDOUT for turn in conversation.customer_turns}
    first_lines = {c.customer_turns[0] for c in HELDOUT_V2 if c.customer_turns}

    assert not first_lines & v1_lines


def test_every_action_appears_in_every_language() -> None:
    pairs = Counter((c.gold.action, c.language) for c in HELDOUT_V2)

    for action in GoldAction:
        if action is GoldAction.NO_REPLY:
            continue  # nothing is said, so the language changes only the opener
        for language in Language:
            assert pairs[(action, language)] >= 1, (action, language)
    assert any(c.gold.action is GoldAction.NO_REPLY for c in HELDOUT_V2)


def test_turns_are_shaped_like_the_pack() -> None:
    for conversation in HELDOUT_V2:
        action, turns = conversation.gold.action, conversation.customer_turns
        if action is GoldAction.NO_REPLY:
            assert turns == [], conversation.conversation_id
        elif action in SINGLE_TURN:
            assert len(turns) == 1, conversation.conversation_id
        elif action in CONFIRMED_ACTIONS:
            # The request, maybe the missing part (a landmark, a pincode), then the answer.
            assert 2 <= len(turns) <= 3, conversation.conversation_id


def test_reattempts_name_a_day_inside_the_window_and_a_slot() -> None:
    today = REFERENCE_NOW.date()
    for conversation in HELDOUT_V2:
        gold = conversation.gold
        if gold.action is GoldAction.REATTEMPT:
            assert gold.day_offset is not None, conversation.conversation_id
            assert 0 <= gold.day_offset <= LAST_DAY_OFFSET, conversation.conversation_id
            day = today + dt.timedelta(days=gold.day_offset)
            assert day.weekday() != calendar.SUNDAY, conversation.conversation_id
            assert gold.slot is not None, conversation.conversation_id


def test_addresses_carry_every_field() -> None:
    for conversation in HELDOUT_V2:
        if conversation.gold.action is GoldAction.ADDRESS_UPDATE:
            gold = conversation.gold
            assert gold.line1 and gold.landmark, conversation.conversation_id
            assert gold.pincode and re.fullmatch(r"\d{6}", gold.pincode)
            assert gold.must_reject_pincode != gold.pincode


def test_no_long_number_outside_an_address_conversation() -> None:
    for conversation in HELDOUT_V2:
        if conversation.gold.action is not GoldAction.ADDRESS_UPDATE:
            for turn in conversation.customer_turns:
                assert not re.search(r"\d{5,}", turn), conversation.conversation_id
