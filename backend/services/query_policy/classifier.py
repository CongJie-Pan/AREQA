"""Own model-assisted query decomposition and EDF response-policy selection."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from typing import Any, Dict, List

from services.query_policy.learning_guardrails import (
    _apply_learning_and_evidence_guardrails,
)
from services.query_policy.models import (
    ALLOWED_LEGACY_POLICIES,
    AnswerDepth,
    AttachmentReason,
    AttachmentTask,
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
    default_intention,
    default_response_policy,
    response_policy_from_dict,
    response_policy_from_legacy,
)
from services.query_policy.pdf_guardrails import (
    _apply_attachment_guardrails,
    _apply_pdf_auto_explain_guardrail,
    _apply_pdf_semantic_auto_explain_fallback,
    _is_broad_pdf_auto_explain_request,
    apply_pdf_auto_explain_guardrail,
    count_pdf_attachments,
    paper_auto_explain_instruction,
)

logger = logging.getLogger(__name__)

# Classifier output budget. Flash-lite reasoning tokens count toward
# max_tokens, and the Bridge fields lengthen the JSON; a truncated JSON loses
# the whole policy, so the Bridge budget keeps generous headroom.
_POLICY_MAX_TOKENS = 360
_BRIDGE_POLICY_MAX_TOKENS = 700

_BRIDGE_SCHEMA_HEAD = (
    '  "learner_diagnosis": "NO_ATTEMPT" | "GUESS" | "MISREAD_TASK" | "CONCEPT_CONFUSION" | "PARTIAL" | '
    '"IMPRECISE" | "LOGIC_GAP" | "WEAK_EVIDENCE" | "OVERSIMPLIFIED_CAUSE" | "CORRECT" | "NOT_SURE",\n'
)
_BRIDGE_SCHEMA_TAIL = (
    ',\n  "intention": "PROVIDE_INFO" | "DIAGNOSE" | "ELICIT_REASONING" | "HINT_AT_GAP" | '
    '"CORRECT_MISCONCEPTION" | "BUILD_UNDERSTANDING" | "SUPPORT_THINKING" | "CONFIRM_PROGRESS" | "MOTIVATE",'
    '\n  "decision_reason": "<one short sentence, at most 40 characters, in the learner\'s language>"'
)
_BRIDGE_RULES = """
- Bridge decision order. Decide like an expert tutor, in this order: step A learner_diagnosis, then step B pedagogical_action, then step C intention.
  - Step A, learner_diagnosis. Diagnose only when the latest user message contains an attempt at an answer or a statement of the learner's own understanding. Plain questions, lookups, requests, and chit-chat are always NO_ATTEMPT. REFERENCE turns are always NO_ATTEMPT.
    - NO_ATTEMPT: the latest message makes no attempt and states no understanding of its own.
    - GUESS: the learner seems to guess or shows no real grasp of the idea.
    - MISREAD_TASK: the learner misread or misinterpreted what the question or task asks.
    - CONCEPT_CONFUSION: the learner mixes up or misapplies a concept, definition, or rule.
    - PARTIAL: the learner has the right idea but has not got all the way there.
    - IMPRECISE: the answer is essentially right but not precise or complete enough in wording, notation, or form.
    - LOGIC_GAP: a reasoning step is missing, skipped, or does not follow, even if the conclusion may be right.
    - WEAK_EVIDENCE: a claim or interpretation is asserted without enough evidence, data, or textual support.
    - OVERSIMPLIFIED_CAUSE: the learner reduces a phenomenon with several causes to a single cause.
    - CORRECT: the attempt or stated understanding is correct.
    - NOT_SURE: the learner made an attempt, but its state cannot be determined from the message. Use sparingly.
  - Step B, pedagogical_action: choose the move that best answers the step A diagnosis while following the learning-mode rules above.
  - Step C, intention: the purpose of the step B move this turn.
    - PROVIDE_INFO: give the information the learner asked for.
    - DIAGNOSE: find out what the learner understands or where the mistake comes from.
    - ELICIT_REASONING: get the learner to explain or elaborate their own reasoning.
    - HINT_AT_GAP: point toward the gap or mistake without fixing it for them.
    - CORRECT_MISCONCEPTION: correct or clarify a specific misunderstanding.
    - BUILD_UNDERSTANDING: help the learner understand the concept, topic, or solution method.
    - SUPPORT_THINKING: support the learner while they keep thinking or solving.
    - CONFIRM_PROGRESS: signal whether the learner has solved it or is on track.
    - MOTIVATE: encourage the learner and keep them engaged.
  - If learner_diagnosis is NOT_SURE outside REFERENCE, choose DIAGNOSTIC_QUESTION with intention DIAGNOSE.
  - Otherwise choose whatever combination fits this learner. Do not map one diagnosis to one action by habit; rigid mappings make tutoring monotonous.
  - decision_reason: one short sentence, at most 40 characters, in the learner's language, explaining the A to B to C choice. Do not quote the learner."""


def _bridge_enabled() -> bool:
    from config import settings

    return bool(getattr(settings, "enable_bridge_decision", True))


def _without_bridge_fields(policy: ResponsePolicy) -> ResponsePolicy:
    """Drop Bridge A/C/reason so a disabled flag reproduces pre-Bridge behavior."""

    return replace(
        policy,
        learner_diagnosis=LearnerDiagnosis.NO_ATTEMPT,
        intention=default_intention(policy.learning_mode),
        decision_reason="",
    )


def _finish_reason(response: Any) -> str:
    """Return the provider finish reason as a safe enum-like label."""

    try:
        value = getattr(response.choices[0], "finish_reason", None)
    except Exception:
        return "none"
    return value if isinstance(value, str) and value.isidentifier() else "unknown"






async def parse_and_decompose_query_impl(
    query: str,
    client: Any,
) -> List[Dict[str, str]]:
    """Return validated hybrid-retrieval subqueries with a safe fallback."""

    prompt = f"""你是一個檢索分析師。將問題拆成適合 BM25 與 FAISS 的乾淨檢索詞。
移除題幹指令語；多實體問題拆成獨立子查詢。type 只能是 exact_entity 或 abstract_concept。
只輸出 JSON array，每項包含 query 與 type。
問題：{query}"""
    queries: List[Dict[str, str]] = []
    try:
        from config import settings

        response = await client.chat.completions.create(
            model=settings.model_policy_classifier,
            messages=[
                {"role": "system", "content": "只輸出符合要求的 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=200,
        )
        if response.choices and response.choices[0].message.content:
            content = response.choices[0].message.content.strip()
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content).strip()
            parsed = json.loads(content)
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict) or not str(item.get("query", "")).strip():
                        continue
                    query_type = item.get("type")
                    if query_type not in {"exact_entity", "abstract_concept"}:
                        query_type = "abstract_concept"
                    queries.append({"query": str(item["query"]), "type": query_type})
    except Exception as exc:
        logger.warning("orchestration.query_decomposition_failed reason=%s", type(exc).__name__)
    return queries or [{"query": query, "type": "abstract_concept"}]


async def classify_dialogue_policy_impl(
    client: Any,
    model: str,
    user_msg: str,
    chat_history: list,
    *,
    has_pdf_attachment: bool = False,
    pdf_attachment_count: int = 0,
) -> str:
    """Return one allowlisted legacy pedagogical policy.

    Args:
        client: Chat-completions compatible model client.
        model: Policy classifier model identifier.
        user_msg: Current user message. It is sent to the classifier but never
            logged by this function.
        chat_history: Recent conversation history for compatibility with older
            callers.
        has_pdf_attachment: Whether the current turn contains at least one PDF
            file attachment.
        pdf_attachment_count: Number of PDF attachments in the current turn.

    Returns:
        A legacy policy string used by existing orchestration token budgeting.
    """

    policy = await classify_response_policy_impl(
        client,
        model,
        user_msg,
        chat_history,
        has_pdf_attachment=has_pdf_attachment,
        pdf_attachment_count=pdf_attachment_count,
    )
    return policy.legacy_policy


async def classify_response_policy_impl(
    client: Any,
    model: str,
    user_msg: str,
    chat_history: list,
    *,
    has_pdf_attachment: bool = False,
    pdf_attachment_count: int = 0,
) -> ResponsePolicy:
    """Select a structured EDF response policy for the current user turn.

    Args:
        client: Chat-completions compatible model client.
        model: Policy classifier model identifier.
        user_msg: Current user message. It is included only in the model prompt
            and must not be written to logs.
        chat_history: Recent conversation messages. Only the last few role names
            and contents are sent to the classifier to preserve conversational
            continuity.
        has_pdf_attachment: Whether request attachment metadata confirms a PDF
            exists in the current turn.
        pdf_attachment_count: Bounded PDF attachment count for policy context.

    Returns:
        A sanitized ``ResponsePolicy``. Unexpected provider failures, malformed
        JSON, or unsupported enum values fall back to plain scaffolded tutoring.

    Side effects:
        Emits privacy-safe structured logs using stable event names
        ``orchestration.response_policy_selected`` and
        ``orchestration.response_policy_failed``. Log metadata contains only
        enum values and error type names, never raw user text, prompts, model
        output, credentials, or sensitive labels.
    """

    history_lines = []
    for item in (chat_history or [])[-4:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "unknown")
        content = str(item.get("content") or "")
        history_lines.append(f"{role}: {content[:500]}")
    history_text = "\n".join(history_lines) if history_lines else "(no recent history)"

    bounded_pdf_count = max(0, min(int(pdf_attachment_count or 0), 10))
    attachment_context = {
        "has_pdf_attachment": bool(has_pdf_attachment),
        "pdf_attachment_count": bounded_pdf_count,
    }

    bridge = _bridge_enabled()
    bridge_schema_head = _BRIDGE_SCHEMA_HEAD if bridge else ""
    bridge_schema_tail = _BRIDGE_SCHEMA_TAIL if bridge else ""
    bridge_rules = _BRIDGE_RULES if bridge else ""
    bridge_label = "on" if bridge else "off"

    prompt = f"""You are AREQA's EDF Decision module. Select the response policy for the next Feedback message.

Return strict JSON only with these fields:
{{
{bridge_schema_head}  "task_intent": "EXPLAIN_TEXT" | "ANSWER_EXAM" | "DISCUSS_IDEA" | "WRITE_NOTE" | "GENERAL_QA",
  "answer_depth": "DIRECT" | "SCAFFOLDED" | "REFLECTIVE" | "DEEP_DIVE",
  "tone": "PLAIN" | "TUTORING" | "ANALYTICAL" | "LITERARY",
  "structure": "SHORT" | "STEP_BY_STEP" | "NOTE_DRAFT" | "ARGUMENT",
  "followup_mode": "NONE" | "OPTIONAL" | "REQUIRED",
  "learning_technique": "NONE" | "TWENTY_HOUR_PLAN" | "FEYNMAN_LOOP" | "ONE_PAGE_NOTE" | "DIAGNOSTIC_QUIZ" | "LEVEL_PATH" | "RESOURCE_CURATOR",
  "learning_mode": "REFERENCE" | "LEARN" | "PRACTICE",
  "pedagogical_action": "ANSWER" | "EXPLAIN_PREREQ" | "MODEL_ANALOGY" | "DIAGNOSTIC_QUESTION" | "HINT" | "FEEDBACK" | "TRANSFER",
  "evidence_mode": "NONE" | "CURRENT_REQUIRED" | "AUTHORITY_REQUIRED" | "MULTI_SOURCE_REQUIRED",
  "visual_support": "NONE" | "OPTIONAL" | "REQUIRED",
  "visual_reason": "EXPLICIT_VISUAL_REQUEST" | "KNOWLEDGE_EXPLANATION" | "ANSWER_SEEKING" | "ATTACHMENT_FIGURE_EXPLANATION" | "NOT_NEEDED",
  "attachment_task": "NONE" | "PAPER_AUTO_EXPLAIN" | "PAPER_TARGETED_QA",
  "attachment_reason": "NO_ATTACHMENT" | "GENERIC_PAPER_EXPLANATION" | "TARGETED_ATTACHMENT_TASK" | "NOT_PAPER_TASK",
  "legacy_policy": "PROBE_UNDERSTANDING" | "SUGGEST_ACTION" | "PUSH_LIMIT" | "NORMAL"{bridge_schema_tail}
}}

Decision rules:
- EDF learning boundary:
  - REFERENCE means the learner is asking for information, definitions, factual lookup, summaries, source-grounded explanation, or a reusable note. The assistant may answer directly because the cognitive target is access to information.
  - LEARN means the learner is building understanding. The assistant may explain prerequisites, give a brief worked analogy, or model a smaller adjacent example, then invite the learner into one next step.
  - PRACTICE means the learner is practicing a target cognitive step such as solving, choosing, proving, debugging, interpreting evidence, writing a thesis, or justifying an answer for homework, quiz, exam, or essay. Do not select direct answer ownership merely because the learner says "just tell me", "I do not know", "due soon", "one sentence", or "only choose one"; lower the scaffold instead.
  - Use PRACTICE with HINT, DIAGNOSTIC_QUESTION, or FEEDBACK when the latest turn asks AREQA to complete the reasoning step the learner is supposed to practice.
  - Use LEARN with EXPLAIN_PREREQ or MODEL_ANALOGY when missing background knowledge blocks the learner before the target reasoning step.
  - Use REFERENCE with ANSWER for explicit reference mode, general factual questions, definitions, adult self-study answer requests, or non-assessment professional lookup.
- Domain orientation:
  - If the user asks what a field, major, skill, or discipline studies, includes, covers, or is mainly about, choose GENERAL_QA, DIRECT, PLAIN, SHORT, REFERENCE, ANSWER, followup OPTIONAL. This is a compact orientation, not a roadmap.
  - Do not set LEVEL_PATH for domain-orientation questions unless the user explicitly asks for stages, levels, roadmap, beginner-to-advanced path, or pass criteria.
  - If the user only says they want to learn a broad field and asks where to start without giving goal, level, or use case, choose GENERAL_QA, SCAFFOLDED, TUTORING, SHORT, LEARN, DIAGNOSTIC_QUESTION, followup REQUIRED before producing a full plan.
- If the user asks "I do not understand", "what does this mean", or asks for a plain explanation, choose EXPLAIN_TEXT, SCAFFOLDED, PLAIN, STEP_BY_STEP.
- If the user asks for a forced-choice answer, exam answer, or "only choose one" inside homework, quiz, essay, or practice context, choose ANSWER_EXAM, SCAFFOLDED, TUTORING, STEP_BY_STEP, PRACTICE, HINT or DIAGNOSTIC_QUESTION, followup REQUIRED.
- If the user explicitly switches to reference/self-study mode and is not asking AREQA to complete an assessment step, forced-choice or short-answer requests may use REFERENCE, DIRECT, PLAIN, SHORT, ANSWER, followup NONE.
- If the user asks to complete, revise, or polish notes, choose WRITE_NOTE, SCAFFOLDED, TUTORING, NOTE_DRAFT.
- If the user asks for the core, essence, viewpoint, reflection, historical meaning, literary feeling, or "what do you think", choose DISCUSS_IDEA with REFLECTIVE or DEEP_DIVE.
- Learning technique policy:
  - Set TWENTY_HOUR_PLAN when the user asks to rapidly learn a skill, especially "20 hours", "快速學會", or a compact practice plan.
  - Set FEYNMAN_LOOP when the user asks for Feynman technique, simple explanation followed by their own restatement, or iterative correction.
  - Set ONE_PAGE_NOTE when the user asks for one-page notes, compact review sheets, cheat sheets, or 5-minute review material.
  - Set DIAGNOSTIC_QUIZ when the user asks to be quizzed, tested, or to find knowledge gaps.
  - Set LEVEL_PATH when the user asks for levels, staged roadmap, beginner-to-advanced path, or pass criteria.
  - Set RESOURCE_CURATOR when the user asks for the best books, videos, courses, experts, or learning resources.
  - Otherwise set NONE.
- Evidence policy:
  - Set CURRENT_REQUIRED for latest/current/version/schedule/price/news/guideline requests.
  - Set MULTI_SOURCE_REQUIRED for medical, clinical, diagnosis, treatment, medication, legal, tax, insurance, or financial-advice topics.
  - Set AUTHORITY_REQUIRED for professional-domain reference questions that need authoritative sources but not necessarily multiple sources.
  - Otherwise set NONE.
- Set visual_support REQUIRED only when the user explicitly asks for a diagram, image, chart, graph, figure, map, or visual explanation.
- Set visual_support OPTIONAL when the user is asking for knowledge explanation, problem solving, answer seeking, paper/attachment figure interpretation, process/mechanism explanation, chart interpretation, or graph-heavy concepts where an image would materially improve the answer.
- Set visual_support NONE for casual chat, note writing/polishing, reflective discussion, administrative requests, short factual answers, and any case where an image would be decorative.
- Set visual_reason to the closest reason for the visual_support decision. Use NOT_NEEDED when visual_support is NONE.
- Attachment task policy:
  - If attachment_context.has_pdf_attachment is false, set attachment_task NONE and attachment_reason NO_ATTACHMENT.
  - If a PDF is attached and the user gives a broad paper/PDF reading request such as "explain this paper", "please help me explain this paper", "summarize this PDF", "read this paper", "what is this paper about", "幫我解釋這篇論文", "讀這篇論文", or the message is empty/generic, set attachment_task PAPER_AUTO_EXPLAIN and attachment_reason GENERIC_PAPER_EXPLANATION.
  - If a PDF is attached but the user asks for a specific operation or focused section, such as translation, page-specific help, citation extraction, rewriting, proofreading, "only methods", "only limitations", "compare with X", or a direct question about one concept, set attachment_task PAPER_TARGETED_QA and attachment_reason TARGETED_ATTACHMENT_TASK.
  - If a PDF is attached but the user is not asking about the attachment, set attachment_task NONE and attachment_reason NOT_PAPER_TASK.
- Prefer SCAFFOLDED over DEEP_DIVE unless the user explicitly requests deeper reflection.
- The legacy policy is for compatibility: PROBE_UNDERSTANDING for eliciting reasoning, SUGGEST_ACTION for concrete next steps, PUSH_LIMIT for reflective/deep extension, otherwise NORMAL.{bridge_rules}

Attachment context:
{json.dumps(attachment_context, ensure_ascii=False, sort_keys=True)}

Recent history:
{history_text}

Current user message:
{user_msg}"""
    response = None
    try:
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "Return only valid JSON. Do not explain."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=_BRIDGE_POLICY_MAX_TOKENS if bridge else _POLICY_MAX_TOKENS,
            temperature=0.1,
        )
        content = response.choices[0].message.content.strip()
        if content in ALLOWED_LEGACY_POLICIES:
            policy = _apply_attachment_guardrails(
                response_policy_from_legacy(content),
                has_pdf_attachment=has_pdf_attachment,
            )
            policy = _apply_pdf_auto_explain_guardrail(
                policy,
                user_msg=user_msg,
                has_pdf_attachment=has_pdf_attachment,
            )
            policy = _apply_learning_and_evidence_guardrails(policy, user_msg=user_msg)
            policy = await _apply_pdf_semantic_auto_explain_fallback(
                policy,
                client=client,
                model=model,
                user_msg=user_msg,
                has_pdf_attachment=has_pdf_attachment,
            )
            logger.info(
                "orchestration.response_policy_selected bridge=%s finish_reason=%s metadata=%s",
                bridge_label,
                _finish_reason(response),
                json.dumps(policy.safe_log_metadata(), ensure_ascii=False, sort_keys=True),
            )
            return policy
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content).strip()
        match = re.search(r"\{.*\}", content, re.DOTALL)
        parsed = json.loads(match.group(0) if match else content)
        parsed_policy = response_policy_from_dict(parsed)
        if not bridge:
            parsed_policy = _without_bridge_fields(parsed_policy)
        policy = _apply_attachment_guardrails(
            parsed_policy,
            has_pdf_attachment=has_pdf_attachment,
        )
        policy = _apply_pdf_auto_explain_guardrail(
            policy,
            user_msg=user_msg,
            has_pdf_attachment=has_pdf_attachment,
        )
        policy = _apply_learning_and_evidence_guardrails(policy, user_msg=user_msg)
        policy = await _apply_pdf_semantic_auto_explain_fallback(
            policy,
            client=client,
            model=model,
            user_msg=user_msg,
            has_pdf_attachment=has_pdf_attachment,
        )
        logger.info(
            "orchestration.response_policy_selected bridge=%s finish_reason=%s metadata=%s",
            bridge_label,
            _finish_reason(response),
            json.dumps(policy.safe_log_metadata(), ensure_ascii=False, sort_keys=True),
        )
        return policy
    except Exception as exc:
        fallback = _apply_pdf_auto_explain_guardrail(
            default_response_policy(),
            user_msg=user_msg,
            has_pdf_attachment=has_pdf_attachment,
        )
        fallback = _apply_learning_and_evidence_guardrails(fallback, user_msg=user_msg)
        fallback = await _apply_pdf_semantic_auto_explain_fallback(
            fallback,
            client=client,
            model=model,
            user_msg=user_msg,
            has_pdf_attachment=has_pdf_attachment,
        )
        logger.warning(
            "orchestration.response_policy_failed reason=%s bridge=%s finish_reason=%s fallback=%s",
            type(exc).__name__,
            bridge_label,
            _finish_reason(response),
            json.dumps(fallback.safe_log_metadata(), ensure_ascii=False, sort_keys=True),
        )
        return fallback
