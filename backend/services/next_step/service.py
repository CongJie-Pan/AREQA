"""Per-conversation next-step card state in Redis.

This is short-lived UI state, not memory: it holds a turn counter, the last
state a card was shown for, and at most one pending card that expires after
60 seconds. Every entry point fails soft so chat never depends on it. Logs
carry only labels and counts, never card text, prompts or model output.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from services.next_step.phrasing import phrase_suggestion
from services.next_step.rules import (
    FALLBACK_COPY,
    NextStepCategory,
    decide_auto,
    decide_manual,
)

logger = logging.getLogger(__name__)

KEY_PREFIX = "areqa:next_step"
STATE_TTL_SECONDS = 7 * 24 * 3600
PENDING_TTL_SECONDS = 60

# Process-wide counters so the llm/fallback ratio is visible straight from logs.
_phrase_counts = {"llm": 0, "fallback": 0}


def state_key(user_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:{user_id}:{conversation_id}"


def _redis():
    from redis_client import get_redis

    return get_redis()


def _enabled() -> bool:
    from config import settings

    return bool(settings.enable_next_step_suggestion)


async def _load(redis: Any, key: str) -> dict[str, Any]:
    raw = await redis.get(key)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


async def _save(redis: Any, key: str, data: dict[str, Any]) -> None:
    await redis.set(key, json.dumps(data, ensure_ascii=False), ex=STATE_TTL_SECONDS)


def _card(category: NextStepCategory, text: str, state: str) -> dict[str, str]:
    return {
        "category": category.value,
        "text": text,
        "prefill": FALLBACK_COPY[category]["prefill"],
        "state": state,
    }


async def on_learner_state(
    user_id: str,
    conversation_id: str,
    learner_state: str,
    *,
    trigger_proactive: bool = False,
    client: Any = None,
    model: str = "",
    recent_messages: list[dict[str, Any]] | None = None,
) -> None:
    """Advance the conversation's turn counter and maybe stage an automatic card."""
    if not _enabled() or not user_id or not conversation_id:
        return
    try:
        from config import settings

        redis = _redis()
        key = state_key(user_id, conversation_id)
        data = await _load(redis, key)
        turn = int(data.get("turn_seq", 0)) + 1
        data["turn_seq"] = turn
        last_turn = data.get("last_shown_turn")
        category = decide_auto(
            enabled=True,
            state=learner_state,
            last_shown_state=data.get("last_shown_state"),
            turns_since_shown=(turn - int(last_turn)) if last_turn is not None else None,
            cooldown=int(settings.next_step_cooldown_turns),
        )
        if category is None:
            # A newer turn without a card makes any older pending card stale.
            data.pop("pending", None)
            await _save(redis, key, data)
            return

        text, phrased, fallback_reason = await phrase_suggestion(
            client, model, category, recent_messages
        )
        _phrase_counts[phrased] = _phrase_counts.get(phrased, 0) + 1
        data["pending"] = {
            **_card(category, text, str(learner_state)),
            "turn": turn,
            "expires_at": time.time() + PENDING_TTL_SECONDS,
        }
        data["last_shown_state"] = str(learner_state)
        data["last_shown_turn"] = turn
        await _save(redis, key, data)
        logger.info(
            "next_step.proposed conversation_id=%s state=%s category=%s source=auto "
            "phrased=%s fallback_reason=%s trigger_proactive=%s phrased_llm_total=%s phrased_fallback_total=%s",
            conversation_id,
            learner_state,
            category.value,
            phrased,
            fallback_reason or "none",
            bool(trigger_proactive),
            _phrase_counts["llm"],
            _phrase_counts["fallback"],
        )
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=on_learner_state conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )


async def get_suggestion(
    user_id: str,
    conversation_id: str,
    *,
    manual: bool = False,
) -> dict[str, str] | None:
    """Return a card for the conversation, or None. Never raises."""
    if not _enabled() or not user_id or not conversation_id:
        return None
    try:
        if manual:
            return await _manual_suggestion(user_id, conversation_id)
        redis = _redis()
        key = state_key(user_id, conversation_id)
        data = await _load(redis, key)
        pending = data.pop("pending", None)
        if not isinstance(pending, dict):
            return None
        # Hand out a staged card once; drop it if it is old or a newer turn ran.
        await _save(redis, key, data)
        reason = ""
        if time.time() > float(pending.get("expires_at", 0)):
            reason = "expired"
        elif int(pending.get("turn", -1)) != int(data.get("turn_seq", 0)):
            reason = "stale"
        if reason:
            logger.info(
                "next_step.discarded conversation_id=%s reason=%s", conversation_id, reason
            )
            return None
        category = NextStepCategory(pending["category"])
        return _card(category, str(pending.get("text") or FALLBACK_COPY[category]["text"]), str(pending.get("state", "")))
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=get_suggestion conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )
        return None


async def _manual_suggestion(user_id: str, conversation_id: str) -> dict[str, str] | None:
    from services.memory.store.service import get_global_store

    store = get_global_store()
    state = await store.get_learner_state(user_id) if store else ""
    category = decide_manual(enabled=True, state=state)
    logger.info(
        "next_step.proposed conversation_id=%s state=%s category=%s source=manual phrased=fallback fallback_reason=manual",
        conversation_id,
        state,
        category.value if category else "none",
    )
    if category is None:
        return None
    return _card(category, FALLBACK_COPY[category]["text"], str(state))


def log_feedback(conversation_id: str, category: str, state: str, action: str) -> None:
    logger.info(
        "next_step.feedback conversation_id=%s category=%s state=%s action=%s",
        conversation_id,
        category,
        state,
        action,
    )


async def clear_conversation(user_id: str, conversation_id: str) -> None:
    try:
        await _redis().delete(state_key(user_id, conversation_id))
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=clear_conversation conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )


async def clear_user(user_id: str, redis: Any = None) -> int:
    """Delete every next-step key of one user. Returns the number of keys deleted."""
    try:
        redis = redis or _redis()
        keys = [key async for key in redis.scan_iter(match=f"{KEY_PREFIX}:{user_id}:*", count=200)]
        if keys:
            await redis.delete(*keys)
        return len(keys)
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=clear_user reason=%s", type(exc).__name__
        )
        return 0
