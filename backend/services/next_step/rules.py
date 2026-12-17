"""Pure rules for the recommended next-step action.

The learner state from the EDF evaluation of the same conversation decides
whether there is an action and which one. A model may name the topic, but never
chooses or changes the action.
"""

from __future__ import annotations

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

# Button label and the message it sends, without and with a topic. Each message
# carries exactly one intent so the existing teaching-policy classifier can
# route it to a single learning mode.
FALLBACK_COPY: dict[NextStepCategory, dict[str, str]] = {
    NextStepCategory.SWITCH_APPROACH: {
        "text": "換個方式，用更基礎的例子重講一次",
        "message": "可以用更基礎的例子，重新講一次剛剛這個概念嗎？",
    },
    NextStepCategory.TRY_YOURSELF: {
        "text": "自己試一題練習",
        "message": "出一題剛剛這個概念的練習題給我，先不要給答案。",
    },
    NextStepCategory.MOVE_FORWARD: {
        "text": "做一題檢核，確認這部分真的懂了",
        "message": "出一題檢核題，確認我真的懂了這部分。",
    },
}
TOPIC_COPY: dict[NextStepCategory, dict[str, str]] = {
    NextStepCategory.SWITCH_APPROACH: {
        "text": "換個方式，用更基礎的例子重講「{topic}」",
        "message": "可以用更基礎的例子，重新講一次「{topic}」嗎？",
    },
    NextStepCategory.TRY_YOURSELF: {
        "text": "自己試一題「{topic}」的練習",
        "message": "出一題「{topic}」的練習題給我，先不要給答案。",
    },
    NextStepCategory.MOVE_FORWARD: {
        "text": "做一題檢核，確認真的懂了「{topic}」",
        "message": "出一題檢核題，確認我真的懂了「{topic}」。",
    },
}


def category_for_state(state: str | None) -> NextStepCategory | None:
    return _STATE_TO_CATEGORY.get(str(state or "").upper())


def build_action(category: NextStepCategory, topic: str = "") -> dict[str, str]:
    """Return the action's label and message, naming the topic when there is one."""
    copy = (TOPIC_COPY if topic else FALLBACK_COPY)[category]
    # str.replace, not str.format: the topic is learner text and may contain braces.
    return {
        "category": category.value,
        "text": copy["text"].replace("{topic}", topic),
        "message": copy["message"].replace("{topic}", topic),
    }
