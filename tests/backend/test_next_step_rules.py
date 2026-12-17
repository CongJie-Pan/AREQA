"""Pure rules for the next-step suggestion card."""

import pytest

from services.next_step.rules import (
    FALLBACK_COPY,
    NextStepCategory,
    category_for_state,
    decide_auto,
    decide_manual,
)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("NOT_STARTED", None),
        ("STARTING", None),
        ("TINKERING", NextStepCategory.TRY_YOURSELF),
        ("RUN_REPEAT", NextStepCategory.SWITCH_APPROACH),
        ("GIVING_UP", NextStepCategory.SWITCH_APPROACH),
        ("MASTERY", NextStepCategory.MOVE_FORWARD),
        ("CHITCHAT", None),
    ],
)
def test_each_state_maps_to_expected_auto_card(state, expected):
    assert category_for_state(state) is expected
    assert decide_auto(
        enabled=True, state=state, last_shown_state=None, turns_since_shown=None, cooldown=3
    ) is expected


def test_unknown_state_shows_nothing():
    assert category_for_state("SOMETHING_ELSE") is None
    assert category_for_state(None) is None


def test_same_state_as_last_shown_is_not_repeated():
    assert decide_auto(
        enabled=True, state="TINKERING", last_shown_state="TINKERING", turns_since_shown=10, cooldown=3
    ) is None


def test_cooldown_blocks_until_three_turns_have_passed():
    common = dict(enabled=True, state="MASTERY", last_shown_state="TINKERING", cooldown=3)
    assert decide_auto(turns_since_shown=1, **common) is None
    assert decide_auto(turns_since_shown=2, **common) is None
    assert decide_auto(turns_since_shown=3, **common) is NextStepCategory.MOVE_FORWARD


def test_first_card_is_not_held_back_by_cooldown():
    assert decide_auto(
        enabled=True, state="GIVING_UP", last_shown_state=None, turns_since_shown=None, cooldown=3
    ) is NextStepCategory.SWITCH_APPROACH


@pytest.mark.parametrize("state", ["TINKERING", "RUN_REPEAT", "MASTERY"])
def test_flag_off_shows_nothing(state):
    assert decide_auto(
        enabled=False, state=state, last_shown_state=None, turns_since_shown=None, cooldown=3
    ) is None
    assert decide_manual(enabled=False, state=state) is None


def test_manual_ignores_cooldown_and_repeat_but_keeps_state_rule():
    assert decide_manual(enabled=True, state="TINKERING") is NextStepCategory.TRY_YOURSELF
    assert decide_manual(enabled=True, state="CHITCHAT") is None


def test_fallback_copy_has_single_intent_prefill_and_no_next_topic_claim():
    for category in NextStepCategory:
        copy = FALLBACK_COPY[category]
        assert copy["text"] and copy["prefill"]
        assert "或" not in copy["prefill"]
        assert "下一個主題" not in copy["text"] + copy["prefill"]
    assert FALLBACK_COPY[NextStepCategory.MOVE_FORWARD]["text"] == "要不要先做一題檢核，確認這部分真的懂了？"
