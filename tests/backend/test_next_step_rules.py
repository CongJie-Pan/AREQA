"""Pure rules for the next-step panel."""

import pytest

from services.next_step.rules import NextStepCategory, build_options, decide_panel


def _decide(state, *, enabled=True, since=None):
    return decide_panel(enabled=enabled, state=state, turns_since_dismissed=since, cooldown=3)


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
def test_state_decides_panel_and_recommendation(state, expected):
    assert _decide(state) is expected


def test_dismissal_hides_the_panel_for_three_turns():
    assert [_decide("TINKERING", since=turns) is not None for turns in (0, 1, 2, 3, 4)] == [
        False, False, False, False, True,
    ]


def test_flag_off_shows_nothing():
    assert _decide("TINKERING", enabled=False) is None


@pytest.mark.parametrize("recommended", list(NextStepCategory))
@pytest.mark.parametrize("topic", ["", "病毒起源"])
def test_every_option_is_offered_once_with_the_recommended_one_first(recommended, topic):
    options = build_options(recommended, topic)
    assert options[0]["category"] == recommended.value
    assert {item["category"] for item in options} == {item.value for item in NextStepCategory}
    for option in options:
        assert "{topic}" not in option["text"] + option["prefill"]
        assert "或" not in option["prefill"]  # one intent per prefill
        assert "下一個主題" not in option["text"] + option["prefill"]
        if topic:
            assert topic in option["text"] and topic in option["prefill"]


def test_topic_with_braces_is_inserted_literally():
    assert "「f{x}」" in build_options(NextStepCategory.TRY_YOURSELF, "f{x}")[0]["prefill"]
