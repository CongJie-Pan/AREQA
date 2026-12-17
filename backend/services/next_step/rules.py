"""Pure rules for the next-step panel: when it appears, what it recommends, what it offers.

The learner state comes from the EDF evaluation of the same conversation. The
panel always offers the same three options; the state only decides whether the
panel appears and which option is recommended. A model may name the topic, but
never changes the options.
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

# Option label and composer prefill, without and with a topic. Each prefill
# carries exactly one intent so the existing teaching-policy classifier can
# route it to a single learning mode.
FALLBACK_COPY: dict[NextStepCategory, dict[str, str]] = {
    NextStepCategory.SWITCH_APPROACH: {
        "text": "換個方式，用更基礎的例子重講一次",
        "prefill": "可以用更基礎的例子，重新講一次剛剛這個概念嗎？",
    },
    NextStepCategory.TRY_YOURSELF: {
        "text": "自己試一題練習",
        "prefill": "出一題剛剛這個概念的練習題給我，先不要給答案。",
    },
    NextStepCategory.MOVE_FORWARD: {
        "text": "做一題檢核，確認這部分真的懂了",
        "prefill": "出一題檢核題，確認我真的懂了這部分。",
    },
}
TOPIC_COPY: dict[NextStepCategory, dict[str, str]] = {
    NextStepCategory.SWITCH_APPROACH: {
        "text": "換個方式，用更基礎的例子重講「{topic}」",
        "prefill": "可以用更基礎的例子，重新講一次「{topic}」嗎？",
    },
    NextStepCategory.TRY_YOURSELF: {
        "text": "自己試一題「{topic}」的練習",
        "prefill": "出一題「{topic}」的練習題給我，先不要給答案。",
    },
    NextStepCategory.MOVE_FORWARD: {
        "text": "做一題檢核，確認真的懂了「{topic}」",
        "prefill": "出一題檢核題，確認我真的懂了「{topic}」。",
    },
}


def category_for_state(state: str | None) -> NextStepCategory | None:
    return _STATE_TO_CATEGORY.get(str(state or "").upper())


def decide_panel(
    *,
    enabled: bool,
    state: str | None,
    turns_since_dismissed: int | None,
    cooldown: int,
) -> NextStepCategory | None:
    """Return the recommended option when the panel should appear, else None.

    The panel appears after every answer in an eligible state. Dismissing it
    hides it for the next ``cooldown`` turns; ``turns_since_dismissed`` is None
    when it was never dismissed in this conversation.
    """
    if not enabled:
        return None
    if turns_since_dismissed is not None and turns_since_dismissed <= cooldown:
        return None
    return category_for_state(state)


def build_options(recommended: NextStepCategory, topic: str = "") -> list[dict[str, str]]:
    """Return all options, the recommended one first."""
    ordered = [recommended, *(item for item in NextStepCategory if item is not recommended)]
    copy = TOPIC_COPY if topic else FALLBACK_COPY
    return [
        {
            "category": category.value,
            # str.replace, not str.format: the topic is learner text and may contain braces.
            "text": copy[category]["text"].replace("{topic}", topic),
            "prefill": copy[category]["prefill"].replace("{topic}", topic),
        }
        for category in ordered
    ]
