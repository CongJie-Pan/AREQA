"""Classify the EDF teaching decision through OpenRouter's Decisions API.

The decision model (``MODEL_DECISION``) answers a few choice questions; the
remaining ResponsePolicy fields follow deterministically from the same rules
the EDF classifier prompt states. Only coherent mode/action pairs are offered,
so a PRACTICE turn cannot come back with an action that completes the
learner's step.

With ``ENABLE_BRIDGE_DECISION`` the decision follows Bridge's order in two
calls: step A (learner_diagnosis) with the other context fields first, then
steps B (teaching_move) and C (intention) with A in the state. The Decisions
API returns choices only, so there is no decision_reason on this path. A step
that fails raises ``BridgeStepFailed`` so the caller can retry without Bridge.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from config import settings
from services.query_policy.models import (
    AnswerDepth,
    AttachmentReason,
    AttachmentTask,
    DirectOutputRequest,
    LEARNER_DIAGNOSIS_DEFINITIONS,
    TEACHING_INTENTION_DEFINITIONS,
    EvidenceMode,
    FollowupMode,
    LearnerDiagnosis,
    LearningMode,
    LearningTechnique,
    PedagogicalAction,
    ResponsePolicy,
    ResponseStructure,
    ResponseTone,
    TaskIntent,
    TeachingIntention,
    VisualReason,
    VisualSupport,
)
from services.query_policy.decisions_api import decide
from services.query_policy.decision_history import (
    HISTORY_CONTEXT_NOTE,
    HISTORY_MOVE_NOTE,
    DecisionRecord,
    render_history,
)

TEACHING_MOVES = {
    "REFERENCE_ANSWER": "Definition, fact, summary or self-study lookup; answer directly. Also greetings, thanks and small talk.",
    "LEARN_EXPLAIN_PREREQ": "Learner wants to understand a concept; explain the key prerequisite or intuition first.",
    "LEARN_MODEL_ANALOGY": "Learner wants to understand a concept best served by an analogy or a worked parallel example.",
    "LEARN_DIAGNOSTIC_QUESTION": "Learner wants to learn a broad field but gave no goal, level or use case; ask one question before planning.",
    "PRACTICE_HINT": "Homework, exam, proof, essay or debugging step the learner should do; give one minimal hint, not the answer.",
    "PRACTICE_DIAGNOSTIC_QUESTION": "Learner is stuck on a practice step and it is unclear where; ask one diagnostic question.",
    "PRACTICE_FEEDBACK": "Learner shares their own attempt, answer or reasoning; give feedback on it.",
}
MOVE_INSTRUCTIONS = (
    "Pick the tutoring move for AREQA's next reply to the latest user message. PRACTICE means the learner "
    "should do the core step themselves; pressure such as 'just tell me' or a deadline does not turn practice "
    "into a lookup."
)
QUESTIONS = {
    "teaching_move": {"type": "choice", "instructions": MOVE_INSTRUCTIONS, "criteria": TEACHING_MOVES},
    "task_intent": {"type": "choice", "instructions": "What kind of task is the latest user message?", "criteria": {
        "EXPLAIN_TEXT": "Explain a text or concept, or what something means.",
        "ANSWER_EXAM": "Homework, quiz, exam, essay or other practice question.",
        "DISCUSS_IDEA": "Viewpoint, reflection, meaning, or a what-do-you-think discussion.",
        "WRITE_NOTE": "Write, complete or polish notes.",
        "GENERAL_QA": "General question, lookup, greeting, or anything else.",
    }},
    "answer_depth": {"type": "choice", "instructions": "How deep should the reply be? Follow the depth the learner asks for, not the size of the work they want done for them.", "criteria": {
        "DIRECT": "Short and direct: greetings, confirmations, tiny facts, or explicit requests to be brief.",
        "SCAFFOLDED": "Moderate depth with a few structured steps.",
        "REFLECTIVE": "Reflection on meaning, essence or viewpoint.",
        "DEEP_DIVE": "Detailed walkthrough the learner explicitly asked for.",
    }},
    "visual_support": {"type": "choice", "instructions": "Would an image help this reply?", "criteria": {
        "REQUIRED": "The user explicitly asks for a diagram, image, chart, graph, figure or map.",
        "OPTIONAL": "Concept, mechanism or problem explanation where an image would materially help.",
        "NONE": "Casual chat, notes, reflection, short facts, or an image would only be decorative.",
    }},
    "evidence_mode": {"type": "choice", "instructions": "What sources does the answer need?", "criteria": {
        "CURRENT_REQUIRED": "Latest, current, version, schedule, price, news or guideline information.",
        "MULTI_SOURCE_REQUIRED": "Medical, clinical, legal, tax, insurance or financial-advice topics.",
        "AUTHORITY_REQUIRED": "Professional-domain reference question that needs an authoritative source.",
        "NONE": "No special evidence requirement.",
    }},
    "learning_technique": {"type": "choice", "instructions": "Did the user ask for a specific learning technique?", "criteria": {
        "TWENTY_HOUR_PLAN": "Rapidly learn a skill, a 20-hour or compact practice plan.",
        "FEYNMAN_LOOP": "Feynman technique, or explain simply and let the learner restate.",
        "ONE_PAGE_NOTE": "One-page notes, a cheat sheet or 5-minute review material.",
        "DIAGNOSTIC_QUIZ": "Be quizzed or tested to find knowledge gaps.",
        "LEVEL_PATH": "Levels, a staged roadmap, or a beginner-to-advanced path.",
        "RESOURCE_CURATOR": "Best books, videos, courses, experts or learning resources.",
        "NONE": "No specific learning technique.",
    }},
}

# Asked in step A alongside the other context fields, so it costs no extra call.
# previous_topic holds AREQA's last reply, which is how a bare "好" or "直接寫"
# after the confirmation question reads as CONFIRMS_FINISHED_WORK.
DIRECT_OUTPUT_QUESTION = {
    "direct_output": {"type": "choice", "instructions": (
        "Does the latest user message ask AREQA itself to produce the finished work? Judge the request, "
        "not the topic: asking for an explanation, a hint, feedback or a fact is NONE."
    ), "criteria": {
        DirectOutputRequest.REQUESTS_FINISHED_WORK.value: (
            "Explicitly asks AREQA to write, complete or produce the finished deliverable for them: a whole essay, "
            "the arguments, a speech or report draft, the full solution or finished code."
        ),
        DirectOutputRequest.CONFIRMS_FINISHED_WORK.value: (
            "previous_topic shows AREQA just asked whether to write the full version or write it together, "
            "and the user picks the full version."
        ),
        DirectOutputRequest.WANTS_TO_LEARN.value: (
            "Asks to be taught or guided, says they want to write or solve it themselves, or picks writing it together."
        ),
        DirectOutputRequest.NONE.value: "Anything else: questions, lookups, the learner's own attempts, chit-chat.",
    }},
}
QUESTIONS = QUESTIONS | DIRECT_OUTPUT_QUESTION


DIAGNOSIS_QUESTION = {
    "learner_diagnosis": {
        "type": "choice",
        "instructions": (
            "Bridge step A: what understanding state does the latest user message show? Diagnose only when it "
            "contains an attempt at an answer or a statement of the learner's own understanding; plain questions, "
            "lookups, requests and chit-chat are NO_ATTEMPT."
        ),
        "criteria": {name: text[0].upper() + text[1:] for name, text in LEARNER_DIAGNOSIS_DEFINITIONS.items()},
    },
}
INTENTION_QUESTION = {
    "intention": {
        "type": "choice",
        "instructions": (
            "Bridge step C: what is the purpose of the chosen tutoring move for this learner this turn? "
            "Choose what fits the learner_diagnosis in the state; do not map one diagnosis to one purpose by habit."
        ),
        "criteria": {name: text[0].upper() + text[1:] for name, text in TEACHING_INTENTION_DEFINITIONS.items()},
    },
}
# Step A's call: everything except the tutoring move, which must wait for A.
_STEP_A_QUESTIONS = DIAGNOSIS_QUESTION | {name: q for name, q in QUESTIONS.items() if name != "teaching_move"}
_STEP_BC_QUESTIONS = {"teaching_move": QUESTIONS["teaching_move"]} | INTENTION_QUESTION


def _with_history_notes(questions: dict[str, Any]) -> dict[str, Any]:
    """Add the decision-history notes; used only when a history exists, so prompts stay unchanged otherwise."""

    notes = {"learner_diagnosis": HISTORY_CONTEXT_NOTE, "teaching_move": HISTORY_MOVE_NOTE}
    return {
        name: (q | {"instructions": f"{q['instructions']} {notes[name]}"} if name in notes else q)
        for name, q in questions.items()
    }


@dataclass(frozen=True, slots=True)
class TeachingDecision:
    """Raw decision labels; every value is one of the offered choices."""

    teaching_move: str
    task_intent: str
    answer_depth: str
    visual_support: str
    evidence_mode: str
    learning_technique: str
    learner_diagnosis: str = LearnerDiagnosis.NO_ATTEMPT.value
    intention: str | None = None
    direct_output: str = DirectOutputRequest.NONE.value

    @property
    def learning_mode(self) -> str:
        return self.teaching_move.split("_", 1)[0]


# The previous turn is cut to its start and its end: AREQA usually closes an
# answer with its guiding question, which step A needs to judge the reply to it.
CONTEXT_HEAD_CHARS = 200
CONTEXT_TAIL_CHARS = 300


class BridgeStepFailed(Exception):
    """A Bridge step failed or ran out of time; ``step`` is ``step_a`` or ``step_bc``."""

    def __init__(self, step: str, cause: BaseException) -> None:
        super().__init__(step)
        self.step = step
        self.cause = cause


def bounded_context(text: str) -> str:
    """Keep the first 200 and last 300 characters of a long previous turn."""

    if len(text) <= CONTEXT_HEAD_CHARS + CONTEXT_TAIL_CHARS:
        return text
    return f"{text[:CONTEXT_HEAD_CHARS]}…{text[-CONTEXT_TAIL_CHARS:]}"


def previous_turn(messages: list[dict[str, Any]]) -> str:
    """Return the message before the latest user turn, the only history the decision model receives."""

    current = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), 0)
    previous = messages[current - 1] if current > 0 else {}
    content = previous.get("content", "") if previous.get("role") in {"user", "assistant"} else ""
    return content if isinstance(content, str) else ""


async def classify_teaching_decision(
    client: Any, message: str, context: str, *, bridge: bool | None = None, bridge_timeout_s: float | None = None,
    history: list[DecisionRecord] | None = None,
) -> TeachingDecision:
    """Ask the decision model for the teaching decision.

    Args:
        client: OpenRouter-compatible client.
        message: Latest user message; sent to the provider, never logged.
        context: The turn before it (see ``previous_turn``).
        bridge: Override for ``ENABLE_BRIDGE_DECISION``; ``None`` reads settings.
        bridge_timeout_s: Time both Bridge steps together may take; ``None`` is unbounded.
        history: Recent decision labels of this conversation, oldest first.

    Raises:
        ValueError: When an answer is not one of the offered choices (single call).
        BridgeStepFailed: When a Bridge step fails or exceeds ``bridge_timeout_s``.
    """

    state: dict[str, Any] = {"latest_user_message": message[:4000], "previous_topic": bounded_context(context)}
    step_a_questions, step_bc_questions, single_questions = _STEP_A_QUESTIONS, _STEP_BC_QUESTIONS, QUESTIONS
    if history:
        state["recent_decisions"] = render_history(history)
        step_a_questions = _with_history_notes(_STEP_A_QUESTIONS)
        step_bc_questions = _with_history_notes(_STEP_BC_QUESTIONS)
        single_questions = _with_history_notes(QUESTIONS)
    if not (settings.enable_bridge_decision if bridge is None else bridge):
        return TeachingDecision(**await decide(client, state, single_questions))
    deadline = None if bridge_timeout_s is None else perf_counter() + bridge_timeout_s

    async def step(name: str, step_state: dict[str, Any], questions: dict[str, Any]) -> dict[str, str]:
        try:
            if deadline is None:
                return await decide(client, step_state, questions)
            return await asyncio.wait_for(decide(client, step_state, questions), max(deadline - perf_counter(), 0))
        except Exception as exc:
            raise BridgeStepFailed(name, exc) from exc

    step_a = await step("step_a", state, step_a_questions)
    diagnosis = step_a["learner_diagnosis"]
    # Bridge: B and C are chosen knowing A, so A goes into the second call's state.
    step_bc = await step(
        "step_bc",
        state | {"learner_diagnosis": f"{diagnosis}: {LEARNER_DIAGNOSIS_DEFINITIONS[diagnosis]}"},
        step_bc_questions,
    )
    return TeachingDecision(**step_a, **step_bc)


def policy_from_decision(decision: TeachingDecision) -> ResponsePolicy:
    """Complete a ResponsePolicy with the EDF prompt's rules for derived fields."""

    mode = LearningMode(decision.learning_mode)
    action = PedagogicalAction(decision.teaching_move.split("_", 1)[1])
    diagnosis = LearnerDiagnosis(decision.learner_diagnosis)
    intention = TeachingIntention(decision.intention) if decision.intention else None
    # The Bridge guardrail runs again later; applying it here keeps the derived
    # followup and legacy fields consistent with the action actually served.
    if mode is LearningMode.REFERENCE:
        diagnosis = LearnerDiagnosis.NO_ATTEMPT
    elif diagnosis is LearnerDiagnosis.NOT_SURE:
        action = PedagogicalAction.DIAGNOSTIC_QUESTION
        intention = TeachingIntention.DIAGNOSE
    intent = TaskIntent(decision.task_intent)
    depth = AnswerDepth(decision.answer_depth)
    visual = VisualSupport(decision.visual_support)

    if intent is TaskIntent.WRITE_NOTE:
        structure = ResponseStructure.NOTE_DRAFT
    elif intent is TaskIntent.DISCUSS_IDEA:
        structure = ResponseStructure.ARGUMENT
    elif depth is AnswerDepth.DIRECT:
        structure = ResponseStructure.SHORT
    else:
        structure = ResponseStructure.STEP_BY_STEP

    if intent is TaskIntent.DISCUSS_IDEA:
        tone = ResponseTone.ANALYTICAL
    elif intent is TaskIntent.EXPLAIN_TEXT or (mode is LearningMode.REFERENCE and depth is AnswerDepth.DIRECT):
        tone = ResponseTone.PLAIN
    else:
        tone = ResponseTone.TUTORING

    asks_learner = mode is LearningMode.PRACTICE or action is PedagogicalAction.DIAGNOSTIC_QUESTION
    if visual is VisualSupport.REQUIRED:
        visual_reason = VisualReason.EXPLICIT_VISUAL_REQUEST
    elif visual is VisualSupport.OPTIONAL:
        visual_reason = VisualReason.ANSWER_SEEKING if mode is LearningMode.PRACTICE else VisualReason.KNOWLEDGE_EXPLANATION
    else:
        visual_reason = VisualReason.NOT_NEEDED

    if asks_learner:
        legacy = "PROBE_UNDERSTANDING"
    elif depth in (AnswerDepth.REFLECTIVE, AnswerDepth.DEEP_DIVE):
        legacy = "PUSH_LIMIT"
    else:
        legacy = "NORMAL"

    return ResponsePolicy(
        task_intent=intent,
        answer_depth=depth,
        tone=tone,
        structure=structure,
        followup_mode=FollowupMode.REQUIRED if asks_learner else FollowupMode.OPTIONAL,
        visual_support=visual,
        visual_reason=visual_reason,
        learning_technique=LearningTechnique(decision.learning_technique),
        learning_mode=mode,
        pedagogical_action=action,
        evidence_mode=EvidenceMode(decision.evidence_mode),
        # Attachment decisions stay with the paper-intent classifier.
        attachment_task=AttachmentTask.NONE,
        attachment_reason=AttachmentReason.NO_ATTACHMENT,
        legacy_policy=legacy,
        learner_diagnosis=diagnosis,
        intention=intention,
        decided_by_model=True,
        direct_output_request=DirectOutputRequest(decision.direct_output),
    )
