"""Per-conversation direct-output state: AREQA asks once, then does the work.

AREQA teaches by default. When a learner explicitly asks for the finished work,
AREQA replies with one confirmation question; if the learner confirms, the rest
of the conversation is answered directly until they ask to learn again.

Only a state label (``offered`` or ``on``) is stored in Redis, never learner
text. Every entry point fails soft: an unreadable state behaves like a new
conversation, which keeps the learner in learning mode.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from enum import Enum
from typing import Any

from services.query_policy.models import (
    AnswerDepth,
    DirectOutputRequest,
    EvidenceMode,
    FollowupMode,
    LearnerDiagnosis,
    LearningMode,
    LearningTechnique,
    OutputMode,
    PedagogicalAction,
    ResponsePolicy,
    ResponseStructure,
    ResponseTone,
    TaskIntent,
    TeachingIntention,
    VisualReason,
    VisualSupport,
)

logger = logging.getLogger(__name__)

KEY_PREFIX = "areqa:direct_output"
TTL_SECONDS = 7 * 24 * 3600
LOAD_TIMEOUT_S = 0.1
CONFIRM_QUESTION_ZH = "要我直接寫完整版，還是陪你一起寫？"
CONFIRM_QUESTION_EN = "Do you want me to write the full version, or work through it with you?"


class DirectState(str, Enum):
    NONE = "none"
    OFFERED = "offered"
    ON = "on"


def state_key(user_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:{user_id}:{conversation_id}"


def next_state(current: DirectState, request: DirectOutputRequest | None) -> tuple[DirectState, OutputMode]:
    """Return the new state and how this turn answers.

    ``request`` is None when no decision model labelled the turn (timeout or
    fallback): the state then stays as it is, so a late decision never drops
    a confirmed conversation back to teaching or skips the confirmation.
    """

    wants_work = request in {DirectOutputRequest.REQUESTS_FINISHED_WORK, DirectOutputRequest.CONFIRMS_FINISHED_WORK}
    if current is DirectState.ON:
        if request is DirectOutputRequest.WANTS_TO_LEARN:
            return DirectState.NONE, OutputMode.LEARNING
        return DirectState.ON, OutputMode.DIRECT
    if current is DirectState.OFFERED:
        if request is None:
            return DirectState.OFFERED, OutputMode.LEARNING
        if wants_work:
            return DirectState.ON, OutputMode.DIRECT
        return DirectState.NONE, OutputMode.LEARNING
    if request is DirectOutputRequest.CONFIRMS_FINISHED_WORK:
        # The label already means the previous reply was the confirmation
        # question, so no stored state is needed. Anonymous chat gets a new
        # guest id every turn and a Redis outage reads as NONE; asking again
        # there would loop forever.
        return DirectState.ON, OutputMode.DIRECT
    if wants_work:
        return DirectState.OFFERED, OutputMode.CONFIRM_DIRECT
    return DirectState.NONE, OutputMode.LEARNING


def _redis():
    from redis_client import get_redis

    return get_redis()


async def load_state(user_id: str, conversation_id: str, *, timeout_s: float = LOAD_TIMEOUT_S) -> DirectState:
    if not user_id or not conversation_id:
        return DirectState.NONE
    try:
        raw = await asyncio.wait_for(_redis().get(state_key(user_id, conversation_id)), timeout_s)
    except Exception as exc:
        logger.warning("direct_output.failed stage=load reason=%s", type(exc).__name__)
        return DirectState.NONE
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "ignore")
    try:
        return DirectState(raw) if raw else DirectState.NONE
    except ValueError:
        return DirectState.NONE


async def save_state(user_id: str, conversation_id: str, state: DirectState) -> None:
    if not user_id or not conversation_id:
        return
    key = state_key(user_id, conversation_id)
    try:
        if state is DirectState.NONE:
            await _redis().delete(key)
        else:
            await _redis().set(key, state.value, ex=TTL_SECONDS)
    except Exception as exc:
        logger.warning("direct_output.failed stage=save reason=%s", type(exc).__name__)


async def clear_conversation(user_id: str, conversation_id: str) -> None:
    await save_state(user_id, conversation_id, DirectState.NONE)


async def clear_user(user_id: str, redis: Any = None) -> int:
    """Delete every direct-output state of one user. Returns the number of keys deleted."""

    try:
        redis = redis or _redis()
        keys = [key async for key in redis.scan_iter(match=f"{KEY_PREFIX}:{user_id}:*", count=200)]
        if keys:
            await redis.delete(*keys)
        return len(keys)
    except Exception as exc:
        logger.warning("direct_output.failed stage=clear_user reason=%s", type(exc).__name__)
        return 0


def confirm_policy(policy: ResponsePolicy) -> ResponsePolicy:
    """The confirmation turn: one fixed question, no content. Not a model decision."""

    return replace(
        policy,
        task_intent=TaskIntent.GENERAL_QA,
        answer_depth=AnswerDepth.DIRECT,
        tone=ResponseTone.PLAIN,
        structure=ResponseStructure.SHORT,
        followup_mode=FollowupMode.NONE,
        visual_support=VisualSupport.NONE,
        visual_reason=VisualReason.NOT_NEEDED,
        learning_technique=LearningTechnique.NONE,
        learning_mode=LearningMode.PRACTICE,
        pedagogical_action=PedagogicalAction.DIAGNOSTIC_QUESTION,
        evidence_mode=EvidenceMode.NONE,
        legacy_policy="NORMAL",
        learner_diagnosis=LearnerDiagnosis.NO_ATTEMPT,
        intention=TeachingIntention.DIAGNOSE,
        decision_reason="",
        decided_by_model=False,
        output_mode=OutputMode.CONFIRM_DIRECT,
    )


def direct_policy(policy: ResponsePolicy) -> ResponsePolicy:
    """Direct output: produce the finished work. Visual and evidence choices are kept."""

    return replace(
        policy,
        tone=ResponseTone.PLAIN,
        followup_mode=FollowupMode.NONE,
        learning_mode=LearningMode.REFERENCE,
        pedagogical_action=PedagogicalAction.ANSWER,
        legacy_policy="NORMAL",
        learner_diagnosis=LearnerDiagnosis.NO_ATTEMPT,
        intention=TeachingIntention.PROVIDE_INFO,
        decision_reason="",
        decided_by_model=False,
        output_mode=OutputMode.DIRECT,
    )


async def apply(policy: ResponsePolicy, *, user_id: str, conversation_id: str) -> ResponsePolicy:
    """Run one turn of the flow: read the state, pin the policy, write the new state.

    Side Effects:
        Logs ``direct_output.transition`` with the two state labels only.
    """

    current = await load_state(user_id, conversation_id)
    request = policy.direct_output_request if policy.decided_by_model else None
    new_state, mode = next_state(current, request)
    if new_state is not current:
        await save_state(user_id, conversation_id, new_state)
        logger.info(
            "direct_output.transition conversation_id=%s from=%s to=%s",
            conversation_id, current.value, new_state.value,
        )
    if mode is OutputMode.CONFIRM_DIRECT:
        return confirm_policy(policy)
    if mode is OutputMode.DIRECT:
        return direct_policy(policy)
    return policy
