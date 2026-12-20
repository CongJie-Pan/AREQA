"""Select which model owns the EDF teaching decision.

``decision`` (the default) asks the Decisions API model (``MODEL_DECISION``);
``gemini`` keeps the chat-completions classifier. Any other value, including
the retired ``jev``, ``shadow`` and ``jev_shadow``, serves the decision model.
"""

from __future__ import annotations

import logging
from time import perf_counter
from typing import Any, Awaitable, Callable

from config import settings
from services.query_policy.learning_guardrails import _apply_learning_and_evidence_guardrails
from services.query_policy.models import ResponsePolicy, default_response_policy
from services.query_policy.pdf_guardrails import _apply_attachment_guardrails, _apply_pdf_auto_explain_guardrail
from services.query_policy.teaching_decision import classify_teaching_decision, policy_from_decision, previous_turn

logger = logging.getLogger(__name__)
GeminiClassifier = Callable[[], Awaitable[ResponsePolicy]]


def serves_gemini() -> bool:
    """Return whether the chat classifier, not the decision model, serves this turn."""

    return settings.policy_classifier_backend.strip().lower() == "gemini"


def _guarded(policy: ResponsePolicy, user_msg: str, has_pdf_attachment: bool) -> ResponsePolicy:
    policy = _apply_attachment_guardrails(policy, has_pdf_attachment=has_pdf_attachment)
    policy = _apply_pdf_auto_explain_guardrail(policy, user_msg=user_msg, has_pdf_attachment=has_pdf_attachment)
    return _apply_learning_and_evidence_guardrails(policy, user_msg=user_msg)


async def classify_decision_policy(
    client: Any, user_msg: str, chat_history: list, *, has_pdf_attachment: bool,
) -> ResponsePolicy:
    """Return the decision model's guarded policy; fails soft to the guarded default.

    Side Effects:
        Logs ``policy.decision_selected`` (labels and timing) or
        ``policy.decision_failed`` (error type). Never logs learner text.
    """

    started = perf_counter()
    bridge = settings.enable_bridge_decision
    try:
        decision = await classify_teaching_decision(client, user_msg, previous_turn(chat_history), bridge=bridge)
        policy = policy_from_decision(decision)
    except Exception as exc:
        logger.warning(
            "policy.decision_failed reason=%s bridge=%s duration_ms=%.1f",
            type(exc).__name__, "on" if bridge else "off", (perf_counter() - started) * 1000,
        )
        return _guarded(default_response_policy(), user_msg, has_pdf_attachment)
    logger.info(
        "policy.decision_selected model=%s move=%s_%s depth=%s diagnosis=%s intention=%s bridge=%s duration_ms=%.1f",
        settings.model_decision,
        policy.learning_mode.value,
        policy.pedagogical_action.value,
        policy.answer_depth.value,
        policy.learner_diagnosis.value,
        policy.intention.value,
        "on" if bridge else "off",
        (perf_counter() - started) * 1000,
    )
    return _guarded(policy, user_msg, has_pdf_attachment)


async def classify_with_backend(
    gemini: GeminiClassifier,
    client: Any,
    user_msg: str,
    chat_history: list,
    *,
    has_pdf_attachment: bool = False,
) -> ResponsePolicy:
    """Run the configured policy backend.

    Args:
        gemini: Starts the chat-completions EDF classifier when called.
        client: OpenRouter client.
        user_msg: Current user message; sent to providers, never logged.
        chat_history: Recent messages; the decision model receives only the turn
            before the latest user message.
        has_pdf_attachment: Whether the turn carries a PDF.

    Returns:
        The policy that serves this turn.
    """

    if serves_gemini():
        return await gemini()
    return await classify_decision_policy(client, user_msg, chat_history, has_pdf_attachment=has_pdf_attachment)
