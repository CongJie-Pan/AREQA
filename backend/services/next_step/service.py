"""Per-conversation next-step panel state in Redis.

This is short-lived UI state, not memory: a turn counter, the turn the learner
last dismissed the panel, and at most one staged panel that expires after 60
seconds. Every entry point fails soft so chat never depends on it. Logs carry
only labels and counts, never panel text, prompts or model output.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from services.next_step.rules import build_options, decide_panel
from services.next_step.topic import find_topic

logger = logging.getLogger(__name__)

KEY_PREFIX = "areqa:next_step"
STATE_TTL_SECONDS = 7 * 24 * 3600
PENDING_TTL_SECONDS = 60

# Process-wide counters so the llm/fallback ratio is visible straight from logs.
_phrase_counts = {"llm": 0, "fallback": 0}


def state_key(user_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:{user_id}:{conversation_id}"


def pending_key(user_id: str, conversation_id: str) -> str:
    """Kept apart from the state key so reading a panel never overwrites the turn counter."""
    return f"{state_key(user_id, conversation_id)}:pending"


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


async def _save(redis: Any, key: str, data: dict[str, Any], ttl: int) -> None:
    await redis.set(key, json.dumps(data, ensure_ascii=False), ex=ttl)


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
    """Advance the conversation's turn counter and maybe stage a panel."""
    if not _enabled() or not user_id or not conversation_id:
        return
    try:
        from config import settings

        redis = _redis()
        key = state_key(user_id, conversation_id)
        data = await _load(redis, key)
        turn = int(data.get("turn_seq", 0)) + 1
        dismissed_turn = data.get("dismissed_turn")
        state: dict[str, Any] = {"turn_seq": turn}
        if dismissed_turn is not None:
            state["dismissed_turn"] = int(dismissed_turn)
        await _save(redis, key, state, STATE_TTL_SECONDS)
        # Whatever an earlier turn staged is out of date now.
        await redis.delete(pending_key(user_id, conversation_id))

        recommended = decide_panel(
            enabled=True,
            state=learner_state,
            turns_since_dismissed=(turn - int(dismissed_turn)) if dismissed_turn is not None else None,
            cooldown=int(settings.next_step_cooldown_turns),
        )
        if recommended is None:
            return

        topic, fallback_reason = await find_topic(client, model, recent_messages)
        phrased = "llm" if topic else "fallback"
        _phrase_counts[phrased] += 1
        await _save(
            redis,
            pending_key(user_id, conversation_id),
            {
                "suggestion": {
                    "state": str(learner_state),
                    "recommended": recommended.value,
                    "options": build_options(recommended, topic),
                },
                "turn": turn,
                "staged_at": time.time(),
            },
            PENDING_TTL_SECONDS,
        )
        logger.info(
            "next_step.proposed conversation_id=%s state=%s category=%s "
            "phrased=%s fallback_reason=%s trigger_proactive=%s phrased_llm_total=%s phrased_fallback_total=%s",
            conversation_id,
            learner_state,
            recommended.value,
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
    max_age_seconds: float = PENDING_TTL_SECONDS,
) -> dict[str, Any] | None:
    """Hand out the staged panel once, or None. Never raises.

    ``max_age_seconds`` is how long ago the caller's answer finished. A panel
    staged before that belongs to the previous turn and is dropped.
    """
    if not _enabled() or not user_id or not conversation_id:
        return None
    try:
        redis = _redis()
        key = pending_key(user_id, conversation_id)
        pending = await _load(redis, key)
        if not pending:
            return None
        await redis.delete(key)
        age = time.time() - float(pending["staged_at"])
        state = await _load(redis, state_key(user_id, conversation_id))
        reason = ""
        if age > PENDING_TTL_SECONDS:
            reason = "expired"
        elif age > max_age_seconds or int(pending["turn"]) != int(state.get("turn_seq", 0)):
            reason = "stale"
        if reason:
            logger.info(
                "next_step.discarded conversation_id=%s reason=%s", conversation_id, reason
            )
            return None
        return pending["suggestion"]
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=get_suggestion conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )
        return None


async def record_feedback(
    user_id: str, conversation_id: str, category: str, state: str, action: str
) -> None:
    """Log the learner's choice; a dismissal also starts the cooldown."""
    logger.info(
        "next_step.feedback conversation_id=%s category=%s state=%s action=%s",
        conversation_id,
        category,
        state,
        action,
    )
    if action != "dismissed" or not _enabled():
        return
    try:
        redis = _redis()
        key = state_key(user_id, conversation_id)
        data = await _load(redis, key)
        if not data:
            return
        data["dismissed_turn"] = int(data.get("turn_seq", 0))
        await _save(redis, key, data, STATE_TTL_SECONDS)
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=record_feedback conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )


async def clear_conversation(user_id: str, conversation_id: str) -> None:
    try:
        await _redis().delete(
            state_key(user_id, conversation_id), pending_key(user_id, conversation_id)
        )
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
