"""Pure rules for the recommended next-step action."""

import pytest

from services.next_step.rules import NextStepCategory, build_action, category_for_state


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
    action = build_action(category, topic)
    assert action["category"] == category.value
    assert "{topic}" not in action["text"] + action["message"]
    assert "或" not in action["message"]  # one intent per message
    assert "下一個主題" not in action["text"] + action["message"]
    assert topic in action["text"] and topic in action["message"]


def test_topic_with_braces_is_inserted_literally():
    assert "「f{x}」" in build_action(NextStepCategory.TRY_YOURSELF, "f{x}")["message"]
