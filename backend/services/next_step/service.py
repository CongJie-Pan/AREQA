"""Per-conversation next-step action state in Redis.

This is short-lived UI state, not memory: a turn counter, the topics just
recommended, how often each category was recommended to the learner, and at most
one staged action that expires. Every entry point fails soft so chat never
depends on it. Logs carry only labels and counts, never action text, prompts or
model output.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from services.next_step.rules import (
    SUMMARY_VARIANT,
    NextStepCategory,
    build_action,
    category_for_state,
    is_awaiting_answer,
    is_awaiting_summary,
    variant_count,
)
from services.next_step.topic import find_topic

logger = logging.getLogger(__name__)

KEY_PREFIX = "areqa:next_step"
STATE_TTL_SECONDS = 7 * 24 * 3600
MAX_RECENT_TOPICS = 3
# The action is staged while the answer is still streaming, so this must outlast
# a long answer. The client only reads within seconds of the answer's end.
PENDING_TTL_SECONDS = 300

# Process-wide counters so the llm/fallback ratio is visible straight from logs.
_phrase_counts = {"llm": 0, "fallback": 0}


def state_key(user_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:{user_id}:{conversation_id}"


def pending_key(user_id: str, conversation_id: str) -> str:
    """Kept apart from the state key so reading an action never overwrites the turn counter."""
    return f"{state_key(user_id, conversation_id)}:pending"


def rotation_key(user_id: str) -> str:
    """Per learner, so a new conversation does not start over with the same sentence."""
    return f"{KEY_PREFIX}:{user_id}:_rotation"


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
    """Advance the conversation's turn counter and maybe stage an action."""
    if not _enabled() or not user_id or not conversation_id:
        return
    try:
        redis = _redis()
        key = state_key(user_id, conversation_id)
        data = await _load(redis, key)
        turn = int(data.get("turn_seq", 0)) + 1
        topics = [str(item) for item in data.get("topics") or []][-MAX_RECENT_TOPICS:]
        summary_offered = bool(data.get("summary_offered"))
        seen_topics = set(topics)
        category = category_for_state(learner_state)
        latest_user_text = next(
            (str(item.get("content") or "") for item in reversed(recent_messages or []) if item.get("role") == "user"),
            "",
        )
        awaiting_answer = is_awaiting_answer(latest_user_text)

        def conversation_state() -> dict[str, Any]:
            return {"turn_seq": turn, "topics": topics, "summary_offered": summary_offered}

        await _save(redis, key, conversation_state(), STATE_TTL_SECONDS)
        # Whatever an earlier turn staged is out of date now.
        await redis.delete(pending_key(user_id, conversation_id))

        if is_awaiting_summary(latest_user_text):
            # The learner is about to write their summary; any action would interrupt it.
            logger.info(
                "next_step.skipped conversation_id=%s state=%s reason=awaiting_summary",
                conversation_id,
                learner_state,
            )
            return
        if category is None:
            return
        # The first mastery of a conversation offers the self-summary before checks.
        summary_first = (
            category is NextStepCategory.MOVE_FORWARD and not summary_offered and not awaiting_answer
        )

        rotation = await _load(redis, rotation_key(user_id))
        # Conversations from before the rotation existed have already shown variant 0.
        variant = int(rotation.get(category.value, 1 if turn > 1 else 0))
        if awaiting_answer:
            topic, fallback_reason = "", ""
        else:
            if summary_first:
                # Leave the learner's rotation where it is for the next mastery turn.
                variant = SUMMARY_VARIANT
                summary_offered = True
            else:
                rotation[category.value] = variant + 1
                await _save(redis, rotation_key(user_id), rotation, STATE_TTL_SECONDS)
            # A stuck learner needs the same concept again, not a different one.
            stuck = category is NextStepCategory.SWITCH_APPROACH
            topic, fallback_reason = await find_topic(
                client, model, recent_messages, [] if stuck else topics, stuck=stuck
            )
            if topic:
                topics = [*(item for item in topics if item != topic), topic][-MAX_RECENT_TOPICS:]
            await _save(redis, key, conversation_state(), STATE_TTL_SECONDS)
        if awaiting_answer:
            variant_label = "hint"
        elif summary_first:
            variant_label = "summary_first"
        else:
            variant_label = variant % variant_count(category)
        phrased = "hint" if awaiting_answer else "llm" if topic else "fallback"
        if phrased in _phrase_counts:
            _phrase_counts[phrased] += 1
        await _save(
            redis,
            pending_key(user_id, conversation_id),
            {
                "suggestion": {
                    **build_action(category, topic, variant=variant, awaiting_answer=awaiting_answer),
                    "state": str(learner_state),
                },
                # Log labels for next_step.served; not returned to the client.
                "variant": variant_label,
                "phrased": phrased,
                "turn": turn,
                "staged_at": time.time(),
            },
            PENDING_TTL_SECONDS,
        )
        logger.info(
            "next_step.proposed conversation_id=%s state=%s category=%s variant=%s "
            "phrased=%s fallback_reason=%s trigger_proactive=%s topic_is_new=%s phrased_llm_total=%s phrased_fallback_total=%s",
            conversation_id,
            learner_state,
            category.value,
            variant_label,
            phrased,
            fallback_reason or "none",
            bool(trigger_proactive),
            bool(topic) and topic not in seen_topics,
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
    """Hand out the staged action once, or None. Never raises.

    ``max_age_seconds`` is how long ago the caller's turn started. An action staged
    before that belongs to the previous turn and is dropped.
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
        suggestion = pending["suggestion"]
        # Denominator of the adoption rate: next_step.feedback action=adopted / next_step.served.
        logger.info(
            "next_step.served conversation_id=%s category=%s state=%s variant=%s phrased=%s",
            conversation_id,
            suggestion["category"],
            suggestion["state"],
            pending.get("variant", "unknown"),
            pending.get("phrased", "unknown"),
        )
        return suggestion
    except Exception as exc:
        logger.warning(
            "next_step.failed stage=get_suggestion conversation_id=%s reason=%s",
            conversation_id,
            type(exc).__name__,
        )
        return None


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
