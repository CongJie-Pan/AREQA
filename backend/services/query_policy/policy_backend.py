"""Select which model owns the EDF teaching decision.

``decision`` (the default) asks the Decisions API model (``MODEL_DECISION``);
``gemini`` keeps the chat-completions classifier. Any other value, including
the retired ``jev``, ``shadow`` and ``jev_shadow``, serves the decision model.

With Bridge on, both backends also receive this conversation's last three
decision labels (``decision_history``); the read counts against the classifier
budget and an unreadable history behaves like a new conversation.

With Bridge on, a failed or late Bridge step is retried as one single-call
decision when enough of ``POLICY_CLASSIFIER_TIMEOUT_MS`` is left; otherwise the
turn falls back to the guarded default policy as before.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from time import perf_counter
from typing import Any, Awaitable, Callable

from config import settings
from services.query_policy.decision_history import DecisionRecord, same_diagnosis_label
from services.query_policy.learning_guardrails import _apply_learning_and_evidence_guardrails
from services.query_policy.models import (
    FollowupMode,
    LearningMode,
    PedagogicalAction,
    ResponsePolicy,
    TeachingIntention,
    default_response_policy,
)
from services.query_policy.pdf_guardrails import _apply_attachment_guardrails, _apply_pdf_auto_explain_guardrail
from services.query_policy.teaching_decision import (
    BridgeStepFailed,
    classify_teaching_decision,
    policy_from_decision,
    previous_turn,
)

logger = logging.getLogger(__name__)
GeminiClassifier = Callable[[list[DecisionRecord]], Awaitable[ResponsePolicy]]
HistoryLoader = Callable[[], Awaitable[list[DecisionRecord]]]

# Kept out of the Bridge steps' budget so a single-call retry still fits in the
# classifier timeout (one decision call measured ~190 ms locally, ~400 ms on Render).
_SINGLE_CALL_RESERVE_MS = 400
# Below this much time left the retry is skipped and the default policy serves.
_MIN_SINGLE_CALL_MS = 250
# Finish before the orchestration's own timeout cancels this task, so the outcome is logged.
_TIMEOUT_MARGIN_MS = 50


_PRACTICE_ACTIONS = {PedagogicalAction.HINT.value, PedagogicalAction.FEEDBACK.value}


def fallback_policy(history: list[DecisionRecord]) -> ResponsePolicy:
    """Policy served when the decision fails or runs late.

    The default policy is LEARN / EXPLAIN_PREREQ, which explains directly; served
    mid-practice it handed learners the work. When the last recorded decision
    was a practice move, that move is kept instead. Still not a model decision,
    so it is never recorded in the history.
    """

    policy = default_response_policy()
    last = history[-1].action if history else ""
    if last not in _PRACTICE_ACTIONS:
        return policy
    logger.info("policy.decision_fallback_kept_practice action=%s", last)
    return replace(
        policy,
        learning_mode=LearningMode.PRACTICE,
        pedagogical_action=PedagogicalAction(last),
        followup_mode=FollowupMode.REQUIRED,
        legacy_policy="PROBE_UNDERSTANDING",
        intention=TeachingIntention.SUPPORT_THINKING,
    )


def serves_gemini() -> bool:
    """Return whether the chat classifier, not the decision model, serves this turn."""

    return settings.policy_classifier_backend.strip().lower() == "gemini"


def _guarded(policy: ResponsePolicy, user_msg: str, has_pdf_attachment: bool) -> ResponsePolicy:
    policy = _apply_attachment_guardrails(policy, has_pdf_attachment=has_pdf_attachment)
    policy = _apply_pdf_auto_explain_guardrail(policy, user_msg=user_msg, has_pdf_attachment=has_pdf_attachment)
    return _apply_learning_and_evidence_guardrails(policy, user_msg=user_msg)


async def _load_history(load_history: HistoryLoader | None) -> list[DecisionRecord]:
    """Read the decision history only with Bridge on; any failure reads as no history."""

    if load_history is None or not settings.enable_bridge_decision:
        return []
    try:
        return list(await load_history())
    except Exception as exc:
        logger.warning("decision_history.failed stage=load reason=%s", type(exc).__name__)
        return []


async def classify_decision_policy(
    client: Any, user_msg: str, chat_history: list, *, has_pdf_attachment: bool,
    load_history: HistoryLoader | None = None,
) -> ResponsePolicy:
    """Return the decision model's guarded policy; fails soft to the guarded default.

    Side Effects:
        Logs ``policy.decision_selected`` (labels and timing) or
        ``policy.decision_failed`` (error type), both with ``bridge_fallback``
        (``none``, ``step_a`` or ``step_bc``) and ``history_len``. Never logs
        learner text.
    """

    started = perf_counter()
    bridge = settings.enable_bridge_decision
    budget_ms = settings.policy_classifier_timeout_ms
    context = previous_turn(chat_history)
    bridge_fallback = "none"

    def elapsed_ms() -> float:
        return (perf_counter() - started) * 1000

    # Read after ``started`` so the history read is paid out of the decision budget.
    history = await _load_history(load_history)
    try:
        try:
            bridge_budget_ms = budget_ms - elapsed_ms() - _SINGLE_CALL_RESERVE_MS
            decision = await classify_teaching_decision(
                client, user_msg, context, bridge=bridge,
                bridge_timeout_s=(bridge_budget_ms if bridge_budget_ms > 0 else budget_ms) / 1000,
                history=history,
            )
        except BridgeStepFailed as failed:
            bridge_fallback = failed.step
            remaining_ms = budget_ms - elapsed_ms() - _TIMEOUT_MARGIN_MS
            if remaining_ms < _MIN_SINGLE_CALL_MS:
                raise failed.cause from None
            decision = await asyncio.wait_for(
                classify_teaching_decision(client, user_msg, context, bridge=False, history=history),
                remaining_ms / 1000,
            )
        policy = policy_from_decision(decision)
    except Exception as exc:
        logger.warning(
            "policy.decision_failed reason=%s bridge=%s bridge_fallback=%s history_len=%s duration_ms=%.1f",
            type(exc).__name__, "on" if bridge else "off", bridge_fallback, len(history), elapsed_ms(),
        )
        return _guarded(fallback_policy(history), user_msg, has_pdf_attachment)
    logger.info(
        "policy.decision_selected model=%s move=%s_%s depth=%s diagnosis=%s intention=%s bridge=%s "
        "bridge_fallback=%s history_len=%s same_diagnosis_as_previous=%s duration_ms=%.1f",
        settings.model_decision,
        policy.learning_mode.value,
        policy.pedagogical_action.value,
        policy.answer_depth.value,
        policy.learner_diagnosis.value,
        policy.intention.value,
        "on" if bridge else "off",
        bridge_fallback,
        len(history),
        same_diagnosis_label(history, policy),
        elapsed_ms(),
    )
    return _guarded(policy, user_msg, has_pdf_attachment)


async def classify_with_backend(
    gemini: GeminiClassifier,
    client: Any,
    user_msg: str,
    chat_history: list,
    *,
    has_pdf_attachment: bool = False,
    load_history: HistoryLoader | None = None,
) -> ResponsePolicy:
    """Run the configured policy backend.

    Args:
        gemini: Starts the chat-completions EDF classifier with the decision history.
        client: OpenRouter client.
        user_msg: Current user message; sent to providers, never logged.
        chat_history: Recent messages; the decision model receives only the turn
            before the latest user message.
        has_pdf_attachment: Whether the turn carries a PDF.
        load_history: Reads this conversation's recent decision labels; read
            only with Bridge on.

    Returns:
        The policy that serves this turn.
    """

    if serves_gemini():
        return await gemini(await _load_history(load_history))
    return await classify_decision_policy(
        client, user_msg, chat_history, has_pdf_attachment=has_pdf_attachment, load_history=load_history,
    )
