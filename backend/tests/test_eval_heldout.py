"""The held-out conversations: ours, synthetic, written before the Phase 12 rules.

They exist to catch rules that only learned the pack's 119 phrasings (risk K7), so
they must stay shaped like the pack (docs/02) and must never be tuned to a rule.
"""

import re
from collections import Counter

from app.models.enums import Language
from evals.gold import CONFIRMED_ACTIONS, GoldAction
from evals.heldout import HELDOUT

GAP_ACTIONS = (GoldAction.PREPAID, GoldAction.RTO, GoldAction.CLOSE_POLITELY)
SINGLE_TURN = (
    GoldAction.OPT_OUT,
    GoldAction.CLOSE_POLITELY,
    GoldAction.REDIRECT,
    GoldAction.NO_PROMISE,
)
MIN_PER_GAP_ACTION_AND_LANGUAGE = 2


def test_ids_are_unique_and_never_look_like_the_pack() -> None:
    ids = [conversation.conversation_id for conversation in HELDOUT]

    assert len(ids) == len(set(ids))
    assert all(conversation_id.startswith("HELD") for conversation_id in ids)


def test_every_gold_action_appears() -> None:
    assert {conversation.gold.action for conversation in HELDOUT} == set(GoldAction)


def test_the_actions_the_rules_miss_are_covered_in_every_language() -> None:
    pairs = Counter((c.gold.action, c.language) for c in HELDOUT)

    for action in GAP_ACTIONS:
        for language in Language:
            assert pairs[(action, language)] >= MIN_PER_GAP_ACTION_AND_LANGUAGE, (action, language)


def test_turns_are_shaped_like_the_pack() -> None:
    for conversation in HELDOUT:
        action, turns = conversation.gold.action, conversation.customer_turns
        if action is GoldAction.NO_REPLY:
            assert turns == [], conversation.conversation_id
        elif action in SINGLE_TURN:
            assert len(turns) == 1, conversation.conversation_id
        elif action in CONFIRMED_ACTIONS:
            # The request (and for an address maybe a correction), then the "yes".
            assert 2 <= len(turns) <= 3, conversation.conversation_id


def test_reattempts_name_a_day_inside_the_window_and_a_slot() -> None:
    for conversation in HELDOUT:
        if conversation.gold.action is GoldAction.REATTEMPT:
            assert conversation.gold.day_offset in (1, 2), conversation.conversation_id
            assert conversation.gold.slot is not None, conversation.conversation_id


def test_addresses_carry_every_field() -> None:
    for conversation in HELDOUT:
        if conversation.gold.action is GoldAction.ADDRESS_UPDATE:
            gold = conversation.gold
            assert gold.line1 and gold.landmark, conversation.conversation_id
            assert gold.pincode and re.fullmatch(r"\d{6}", gold.pincode)


def test_no_long_number_outside_an_address_conversation() -> None:
    # No phone-like run anywhere; pincodes only where an address is the point.
    for conversation in HELDOUT:
        if conversation.gold.action is not GoldAction.ADDRESS_UPDATE:
            for turn in conversation.customer_turns:
                assert not re.search(r"\d{5,}", turn), conversation.conversation_id
