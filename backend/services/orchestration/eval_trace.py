"""Offline-eval decision trace, never active in production.

With ``EVAL_DECISION_TRACE=true`` on a non-Render host, the stream emits one
``areqa_decision`` event per turn holding only enum labels, and anonymous
turns use a guest id derived from the conversation so the decision history
accumulates across eval turns. Render sets ``RENDER`` on every service, so the
flag fails closed there.
"""

from __future__ import annotations

import json
import logging
import os
import uuid

from services.query_policy.models import ResponsePolicy

logger = logging.getLogger(__name__)

EVENT_NAME = "areqa_decision"
PINNED_LABELS = frozenset({"self_summary", "confirm_direct_output", "direct_output", "none"})
_blocked_logged = False


def eval_trace_enabled() -> bool:
    global _blocked_logged
    from config import settings

    if not settings.eval_decision_trace:
        return False
    if os.environ.get("RENDER"):
        if not _blocked_logged:
            logger.warning("eval_trace.blocked reason=render_environment")
            _blocked_logged = True
        return False
    return True


def guest_user_id(conversation_id: str) -> str:
    """Anonymous chat stays ephemeral; only the eval trace keys it by conversation."""

    if conversation_id and eval_trace_enabled():
        return f"guest:eval:{conversation_id}"
    return f"guest:{uuid.uuid4()}"


def decision_payload(policy: ResponsePolicy, *, source: str, history_len: int, pinned: str) -> dict:
    """Allowlisted labels only: no decision_reason, prompt or any free text."""

    return {
        "learner_diagnosis": policy.learner_diagnosis.value,
        "pedagogical_action": policy.pedagogical_action.value,
        "intention": policy.intention.value,
        "learning_mode": policy.learning_mode.value,
        "source": source if source.isidentifier() else "unknown",
        "decided_by_model": bool(policy.decided_by_model),
        "history_len": int(history_len),
        "pinned": pinned if pinned in PINNED_LABELS else "none",
    }


def decision_event(payload: dict) -> str:
    return f"event: {EVENT_NAME}\ndata: {json.dumps(payload)}\n\n"
