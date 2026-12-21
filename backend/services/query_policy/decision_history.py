"""Recent EDF decision labels per conversation, kept in Redis.

The decision model reads its last few A/B/C labels so it can notice a learner
stuck in one state. Only enum labels are stored, never learner text, prompts,
model output or ``decision_reason``. Every entry point fails soft: a missing
or unreadable history behaves exactly like a new conversation.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

from services.query_policy.models import (
    LearnerDiagnosis,
    PedagogicalAction,
    ResponsePolicy,
    TeachingIntention,
)

logger = logging.getLogger(__name__)

KEY_PREFIX = "areqa:decision_history"
MAX_RECORDS = 3
TTL_SECONDS = 7 * 24 * 3600
LOAD_TIMEOUT_S = 0.1

HISTORY_CONTEXT_NOTE = (
    "recent_decisions is context only. Judge the latest user message on its own; "
    "do not carry over a previous diagnosis."
)
HISTORY_MOVE_NOTE = (
    "If the latest message still shows the same diagnosis that recent_decisions repeats, the current "
    "approach may not be working; consider a different move. This is a suggestion, not a rule."
)


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    diagnosis: str
    action: str
    intention: str


def history_key(user_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:{user_id}:{conversation_id}"


def _redis():
    from redis_client import get_redis

    return get_redis()


def _parse(raw: Any) -> DecisionRecord | None:
    try:
        data = json.loads(raw)
        return DecisionRecord(
            diagnosis=LearnerDiagnosis(data["d"]).value,
            action=PedagogicalAction(data["a"]).value,
            intention=TeachingIntention(data["i"]).value,
        )
    except Exception:
        return None


async def load_recent(user_id: str, conversation_id: str, *, timeout_s: float = LOAD_TIMEOUT_S) -> list[DecisionRecord]:
    """Return up to the last three decisions, oldest first, or [] on any failure."""

    if not user_id or not conversation_id:
        return []
    try:
        raw = await asyncio.wait_for(
            _redis().lrange(history_key(user_id, conversation_id), -MAX_RECORDS, -1), timeout_s,
        )
    except Exception as exc:
        logger.warning("decision_history.failed stage=load reason=%s", type(exc).__name__)
        return []
    return [record for record in (_parse(item) for item in raw or []) if record is not None]


async def record(user_id: str, conversation_id: str, policy: ResponsePolicy) -> None:
    """Append the served policy's A/B/C labels and keep only the last three."""

    if not user_id or not conversation_id:
        return
    entry = json.dumps({
        "d": policy.learner_diagnosis.value,
        "a": policy.pedagogical_action.value,
        "i": policy.intention.value,
    })
    key = history_key(user_id, conversation_id)
    try:
        pipe = _redis().pipeline(transaction=True)
        pipe.rpush(key, entry)
        pipe.ltrim(key, -MAX_RECORDS, -1)
        pipe.expire(key, TTL_SECONDS)
        await pipe.execute()
    except Exception as exc:
        logger.warning("decision_history.failed stage=record reason=%s", type(exc).__name__)


# Strong references so fire-and-forget writes are not garbage-collected mid-flight.
_pending_writes: set[asyncio.Task] = set()


def schedule_record(user_id: str, conversation_id: str, policy: ResponsePolicy) -> bool:
    """Record the served policy in the background when Bridge is on and a model decided it.

    Timeout, default and failure fallbacks are skipped so their labels never
    look like a real decision. Returns whether a write was scheduled.
    """

    from config import settings

    if not (settings.enable_bridge_decision and policy.decided_by_model and user_id and conversation_id):
        return False
    task = asyncio.get_running_loop().create_task(record(user_id, conversation_id, policy))
    _pending_writes.add(task)
    task.add_done_callback(_pending_writes.discard)
    return True


async def clear_conversation(user_id: str, conversation_id: str) -> None:
    try:
        await _redis().delete(history_key(user_id, conversation_id))
    except Exception as exc:
        logger.warning("decision_history.failed stage=clear_conversation reason=%s", type(exc).__name__)


async def clear_user(user_id: str, redis: Any = None) -> int:
    """Delete every decision history of one user. Returns the number of keys deleted."""

    try:
        redis = redis or _redis()
        keys = [key async for key in redis.scan_iter(match=f"{KEY_PREFIX}:{user_id}:*", count=200)]
        if keys:
            await redis.delete(*keys)
        return len(keys)
    except Exception as exc:
        logger.warning("decision_history.failed stage=clear_user reason=%s", type(exc).__name__)
        return 0


def render_history(records: list[DecisionRecord]) -> str:
    """Render labels oldest first, noting a diagnosis repeated in the last two turns."""

    text = "oldest→newest: " + "; ".join(f"{r.diagnosis}/{r.action}/{r.intention}" for r in records)
    if (
        len(records) >= 2
        and records[-1].diagnosis == records[-2].diagnosis
        and records[-1].diagnosis != LearnerDiagnosis.NO_ATTEMPT.value
    ):
        text += f". The last 2 turns were both diagnosed {records[-1].diagnosis}."
    return text


def same_diagnosis_label(records: list[DecisionRecord], policy: ResponsePolicy) -> str:
    """Log label: does this turn repeat the previous turn's diagnosis (yes/no, na without history)."""

    if not records:
        return "na"
    return "yes" if records[-1].diagnosis == policy.learner_diagnosis.value else "no"
