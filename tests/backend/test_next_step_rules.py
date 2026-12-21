"""Pure rules for the recommended next-step action."""

import pytest

from services.next_step.rules import (
    SUMMARY_VARIANT,
    NextStepCategory,
    build_action,
    category_for_state,
    is_awaiting_answer,
    is_awaiting_summary,
    variant_count,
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
        ("SOMETHING_ELSE", None),
        (None, None),
    ],
)
def test_state_decides_the_action(state, expected):
    assert category_for_state(state) is expected


@pytest.mark.parametrize("category", list(NextStepCategory))
@pytest.mark.parametrize("topic", ["", "病毒起源"])
def test_action_copy(category, topic):
    count = variant_count(category)
    actions = [build_action(category, topic, variant=i) for i in range(count + 1)]
    assert len({action["text"] for action in actions}) == count
    assert actions[count] == actions[0]
    for action in actions:
        assert action["category"] == category.value
        assert "{topic}" not in action["text"] + action["message"]
        assert "或" not in action["message"]  # one intent per message
        assert "下一個主題" not in action["text"] + action["message"]
        assert topic in action["text"] and topic in action["message"]


@pytest.mark.parametrize("topic", ["", "病毒起源", "f(x)"])
def test_practice_and_check_messages_await_an_answer(topic):
    for category in (NextStepCategory.TRY_YOURSELF, NextStepCategory.MOVE_FORWARD):
        for variant in range(3):
            assert is_awaiting_answer(build_action(category, topic, variant=variant)["message"])
    assert not is_awaiting_answer(build_action(NextStepCategory.SWITCH_APPROACH, topic)["message"])
    assert not is_awaiting_answer("什麼是練習題？")


def test_awaiting_answer_offers_a_hint_instead_of_another_question():
    action = build_action(NextStepCategory.TRY_YOURSELF, "病毒起源", awaiting_answer=True)
    assert "提示" in action["text"] and "提示" in action["message"]
    assert not is_awaiting_answer(action["message"])


def test_topic_with_braces_is_inserted_literally():
    assert "「f{x}」" in build_action(NextStepCategory.TRY_YOURSELF, "f{x}")["message"]


@pytest.mark.parametrize("category", list(NextStepCategory))
@pytest.mark.parametrize("variant", range(3))
def test_copy_fits_any_kind_of_topic(category, variant):
    """A topic can be a literary work or an event, not only a skill: "判斷怎麼用「The Tempest」" made no sense."""
    action = build_action(category, "The Tempest", variant=variant)
    for skill_only in ("怎麼用", "應用", "的練習"):
        assert skill_only not in action["text"]
        assert skill_only not in action["message"]


def test_move_forward_offers_a_self_summary():
    assert variant_count(NextStepCategory.MOVE_FORWARD) == 4
    action = build_action(NextStepCategory.MOVE_FORWARD, "甲午戰爭", variant=SUMMARY_VARIANT)
    assert action["text"] == "用自己的話總結「甲午戰爭」"
    assert action["message"] == "我想先用自己的話總結「甲午戰爭」，請等我說完再幫我檢查有沒有遺漏。"


@pytest.mark.parametrize("topic", ["", "甲午戰爭", "f(x)"])
def test_summary_message_awaits_the_summary_not_an_answer(topic):
    message = build_action(NextStepCategory.MOVE_FORWARD, topic, variant=SUMMARY_VARIANT)["message"]
    assert is_awaiting_summary(message)
    # A hint for "剛剛那一題" would make no sense: there is no question yet.
    assert not is_awaiting_answer(message)
    assert not is_awaiting_summary(build_action(NextStepCategory.MOVE_FORWARD, topic, variant=0)["message"])
    assert not is_awaiting_summary("我想總結一下")
