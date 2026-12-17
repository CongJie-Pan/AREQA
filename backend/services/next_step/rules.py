"""Pure rules that decide whether and what kind of next-step card to show.

The learner state comes from the EDF snapshot. Only these rules pick the
category; a model may later reword the card text but never changes the
category or the prefill.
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

# Card text and composer prefill. Each prefill carries exactly one intent so the
# existing teaching-policy classifier can route it to a single learning mode.
FALLBACK_COPY: dict[NextStepCategory, dict[str, str]] = {
    NextStepCategory.SWITCH_APPROACH: {
        "text": "好像卡住了，要不要換個方式？先回到前一個概念，用更基礎的例子重新看一次。",
        "prefill": "可以用更基礎的例子，重新講一次前一個概念嗎？",
    },
    NextStepCategory.TRY_YOURSELF: {
        "text": "要不要自己試一題？動手做做看最能確認理解。",
        "prefill": "出一題剛剛這個概念的練習題給我，先不要給答案。",
    },
    NextStepCategory.MOVE_FORWARD: {
        "text": "要不要先做一題檢核，確認這部分真的懂了？",
        "prefill": "出一題檢核題，確認我真的懂了這部分。",
    },
}

# Generic words that appear in the fixed copy. A reworded card may use them even
# when the conversation never did; anything else must come from the conversation.
GENERIC_TERMS: frozenset[str] = frozenset({
    "練習", "練習題", "檢核", "檢核題", "概念", "例子", "基礎", "理解", "方式", "換個方式",
    "前一個", "這部分", "這個", "剛剛", "題目", "一題", "試試", "試一題", "自己", "重新",
    "確認", "答案", "卡住", "動手", "做做看", "回到", "更基礎", "真的", "懂了", "一次",
    "要不要", "先", "看看", "部分", "內容", "問題", "觀念", "步驟", "一下", "我們", "你",
})


def category_for_state(state: str | None) -> NextStepCategory | None:
    return _STATE_TO_CATEGORY.get(str(state or "").upper())


def decide_auto(
    *,
    enabled: bool,
    state: str | None,
    last_shown_state: str | None,
    turns_since_shown: int | None,
    cooldown: int,
) -> NextStepCategory | None:
    """Return the category for an automatic card, or None.

    ``turns_since_shown`` is None when no card has been shown in this
    conversation yet; the first card is not held back by the cooldown.
    """
    if not enabled:
        return None
    category = category_for_state(state)
    if category is None:
        return None
    if last_shown_state and str(state).upper() == str(last_shown_state).upper():
        return None
    if turns_since_shown is not None and turns_since_shown < cooldown:
        return None
    return category


def decide_manual(*, enabled: bool, state: str | None) -> NextStepCategory | None:
    """The learner asked: ignore cooldown and state change, keep the state rule."""
    if not enabled:
        return None
    return category_for_state(state)
