"""Pure rules for the recommended next-step action.

The learner state from the EDF evaluation of the same conversation decides
whether there is an action and which one. A model may name the topic, but never
chooses or changes the action.
"""

from __future__ import annotations

import re
from enum import Enum


class NextStepCategory(str, Enum):
    SWITCH_APPROACH = "SWITCH_APPROACH"
    TRY_YOURSELF = "TRY_YOURSELF"
    MOVE_FORWARD = "MOVE_FORWARD"


_STATE_TO_CATEGORY = {
    "RUN_REPEAT": NextStepCategory.SWITCH_APPROACH,
    "GIVING_UP": NextStepCategory.SWITCH_APPROACH,
    "TINKERING": NextStepCategory.TRY_YOURSELF,
    "MASTERY": NextStepCategory.MOVE_FORWARD,
}

# The learner integrates what they mastered in their own words (KELE's rule
# construction stage). Offered as an option only; AREQA never asks for it.
SUMMARY_ACTION = ("用自己的話總結{topic}", "我想先用自己的話總結{topic}，請等我說完再幫我檢查有沒有遺漏。")
SUMMARY_VARIANT = 3

# (button label, message it sends). ``{topic}`` becomes 「topic」, or a generic
# phrase when there is none. Variants of one category rotate so a learner who
# stays in the same state is not shown the same sentence after every answer.
# Each message carries exactly one intent so the existing teaching-policy
# classifier can route it to a single learning mode. The topic may be a concept,
# a skill, a literary work or an event, so no copy may assume it is "used".
_VARIANTS: dict[NextStepCategory, tuple[tuple[str, str], ...]] = {
    NextStepCategory.SWITCH_APPROACH: (
        ("換個方式，用更基礎的例子重講{topic}", "可以用更基礎的例子，重新講一次{topic}嗎？"),
        ("用生活中的比喻來理解{topic}", "請用一個生活中的比喻說明{topic}。"),
        ("把{topic}拆成小步驟慢慢看", "請把{topic}拆成小步驟，先只講第一步。"),
    ),
    NextStepCategory.TRY_YOURSELF: (
        ("自己試答一題關於{topic}的問題", "出一題關於{topic}的問題給我，先不要給答案。"),
        ("用自己的話解釋{topic}", "我想用自己的話解釋{topic}，請先問我一個引導問題。"),
        ("換個新例子，檢查自己對{topic}的理解", "給我一個和{topic}有關的新例子，讓我自己判斷，先不要給答案。"),
    ),
    NextStepCategory.MOVE_FORWARD: (
        ("做一題檢核，確認真的懂了{topic}", "出一題檢核題，確認我真的懂了{topic}。"),
        ("找出關於{topic}的錯誤說法", "給我一個關於{topic}的常見錯誤說法，讓我找出哪裡錯了。"),
        ("挑戰一題更深入的{topic}問題", "出一題更深入的{topic}問題給我，先不要給答案。"),
        SUMMARY_ACTION,
    ),
}
_GENERIC_TOPIC = "剛剛這個概念"
# The answer to a practice or check message is a question waiting for the
# learner, so recommending yet another question would not make sense.
HINT_ACTION = ("先自己想想看，卡住就拿一個提示", "請針對剛剛那一題給我一個提示，先不要給答案。")


def _message_pattern(message: str) -> re.Pattern[str]:
    return re.compile(re.escape(message).replace(re.escape("{topic}"), ".+"))


_QUESTION_MESSAGES = tuple(
    _message_pattern(message)
    for category in (NextStepCategory.TRY_YOURSELF, NextStepCategory.MOVE_FORWARD)
    for _label, message in _VARIANTS[category]
    if (_label, message) != SUMMARY_ACTION
)
# After the summary request AREQA invites the learner to speak; a hint or another
# question would interrupt the summary, so no action is offered on that turn.
_SUMMARY_MESSAGE = _message_pattern(SUMMARY_ACTION[1])


def category_for_state(state: str | None) -> NextStepCategory | None:
    return _STATE_TO_CATEGORY.get(str(state or "").upper())


def variant_count(category: NextStepCategory) -> int:
    return len(_VARIANTS[category])


def is_awaiting_answer(latest_user_text: str) -> bool:
    """True when the learner's latest message was one of our practice or check actions."""
    text = latest_user_text.strip()
    return any(pattern.fullmatch(text) for pattern in _QUESTION_MESSAGES)


def is_awaiting_summary(latest_user_text: str) -> bool:
    """True when the learner's latest message was the self-summary action."""
    return bool(_SUMMARY_MESSAGE.fullmatch(latest_user_text.strip()))


def build_action(
    category: NextStepCategory, topic: str = "", *, variant: int = 0, awaiting_answer: bool = False
) -> dict[str, str]:
    """Return the action's label and message, naming the topic when there is one."""
    variants = _VARIANTS[category]
    text, message = HINT_ACTION if awaiting_answer else variants[variant % len(variants)]
    phrase = f"「{topic}」" if topic else _GENERIC_TOPIC
    # str.replace, not str.format: the topic is learner text and may contain braces.
    return {
        "category": category.value,
        "text": text.replace("{topic}", phrase),
        "message": message.replace("{topic}", phrase),
    }
