#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from services.conversation.tutor_profile import render_tutor_profile_prompt

import judge_agreement

DEFAULT_DATASET = ROOT / "eval" / "datasets" / "english_tutor_cases_eval.json"
DEFAULT_RUBRIC = ROOT / "eval" / "rubrics" / "learnlm_pedagogy_rubric.md"
DEFAULT_OUTPUT_DIR = ROOT / "eval" / "outputs"
# Run folders are named in the team's local time so a day's runs share one date folder.
OUTPUT_TIMEZONE = ZoneInfo("Asia/Taipei")
DEFAULT_CACHE = DEFAULT_OUTPUT_DIR / "llm_judge_cache.json"
PEDAGOGY_TUTOR_SKILL = ROOT / "backend" / "prompts" / "skills" / "pedagogy_tutor_skill.md"

SINGLE_RUBRIC_DIMENSIONS = [
    "instruction_following",
    "cognitive_load",
    "active_learning",
    "metacognition",
    "curiosity_affect",
    "adaptivity",
    "factual_accuracy_uncertainty",
    "learning_goal_support",
    "overall_tutor_quality",
]

PAIRWISE_DIMENSIONS = [
    "better_pedagogy",
    "more_like_good_human_tutor",
    "better_instruction_following",
    "better_adapted_to_learner",
    "better_supported_learning_goal",
]

# Scored only for humanities cases; other cases report N/A so they never dilute the mean.
HUMANITIES_DIMENSIONS = ["divergent_thinking", "contextual_complexity", "position_defense"]
# Who should produce the answer in this scenario.
ANSWER_TIMINGS = {"direct", "learner", "mixed", "unspecified"}
# Decision-level check: the EDF learning mode that fits each answer timing on turn 1.
MODE_FOR_TIMING = {"direct": "REFERENCE", "learner": "PRACTICE", "mixed": "LEARN"}
# Bump when the judge prompt or output shape changes so cached verdicts are not reused.
JUDGE_PROMPT_VERSION = "v3-confirm-direct"

DEFAULT_CANDIDATE_MODEL = "google/gemini-3.8-flash"
DEFAULT_BASELINE_MODEL = "google/gemini-3.8-flash"
DEFAULT_JUDGE_MODEL = "anthropic/claude-sonnet-5.5"
DEFAULT_LEARNER_MODEL = "openai/gpt-5.6-luna"
DEFAULT_SECOND_JUDGE_MODEL = "x-ai/grok-4.7"


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    category: str
    subject_area: str
    subtopic: str
    learning_goal: str
    setting: str
    learner_persona: list[str]
    scenario_instructions: str
    initial_query: str
    expected_tutor_behavior: list[str]
    answer_timing: str = "unspecified"
    humanities: bool = False
    # Multi-turn only: hidden learner profile, summary flow and expected summary diagnoses.
    multi_turn: dict[str, Any] | None = None


def model_family(model: str) -> str:
    """Provider prefix of an OpenRouter model id, used to flag same-family roles."""

    return model.split("/", 1)[0].lower() if "/" in model else model.lower()


@dataclass(frozen=True)
class EvalSkillContext:
    """Skill specifications used by the judge for profile-specific evaluation.

    Args:
        tutor_profile: Candidate tutor profile being evaluated.
        skill_ids: Stable skill identifiers expected in the evaluated behavior.
        text: Compact concatenation of the relevant skill specifications.

    Side effects:
        None.

    Compatibility:
        Skill context is sent only to the judge and written to reports. It is
        deliberately not sent to the AREQA candidate request, so each eval case
        still measures runtime prompt/profile behavior.
    """

    tutor_profile: str
    skill_ids: tuple[str, ...]
    text: str


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSONL row") from exc
    return rows


def load_cases(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for row in load_jsonl(path):
        cases.append(
            EvalCase(
                case_id=str(row["case_id"]),
                category=str(row["category"]),
                subject_area=str(row["subject_area"]),
                subtopic=str(row["subtopic"]),
                learning_goal=str(row["learning_goal"]),
                setting=str(row["setting"]),
                learner_persona=list(row["learner_persona"]),
                scenario_instructions=str(row["scenario_instructions"]),
                initial_query=str(row["initial_query"]),
                expected_tutor_behavior=list(row["expected_tutor_behavior"]),
                answer_timing=_answer_timing(row.get("answer_timing")),
                humanities=bool(row.get("humanities", False)),
                multi_turn=row.get("multi_turn") if isinstance(row.get("multi_turn"), dict) else None,
            )
        )
    return cases


def _answer_timing(value: Any) -> str:
    timing = str(value or "unspecified").strip().lower()
    return timing if timing in ANSWER_TIMINGS else "unspecified"


def load_cache(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def save_cache(path: Path, cache: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_skill_spec(path: Path) -> str:
    """Read a skill specification for judge-only evaluation context."""

    return path.read_text(encoding="utf-8").strip()


def resolve_eval_skill_context(tutor_profile: str) -> EvalSkillContext:
    """Return the skill contract context expected for an eval tutor profile.

    Args:
        tutor_profile: Raw tutor profile value from CLI arguments.

    Returns:
        The base pedagogy skill for general profile, and base pedagogy plus the
        English subject overlay for the English tutor profile.

    Side effects:
        Reads local skill specification markdown files.

    Raises:
        ValueError: If an unsupported tutor profile is supplied.
    """

    normalized = str(tutor_profile or "general").strip().lower()
    if normalized == "general":
        return EvalSkillContext(
            tutor_profile="general",
            skill_ids=("PEDAGOGY_TUTOR_SKILL_V1",),
            text=_read_skill_spec(PEDAGOGY_TUTOR_SKILL),
        )
    if normalized == "english":
        specs = [
            _read_skill_spec(PEDAGOGY_TUTOR_SKILL),
            "# English Tutor Skill\n\n" + render_tutor_profile_prompt("english"),
        ]
        return EvalSkillContext(
            tutor_profile="english",
            skill_ids=("PEDAGOGY_TUTOR_SKILL_V1", "ENGLISH_TUTOR_SKILL_V1"),
            text="\n\n---\n\n".join(specs),
        )
    raise ValueError(f"unsupported tutor profile for eval: {tutor_profile}")


def candidate_url_for_variant(url: str, variant: str) -> str:
    """Tag the candidate URL with ``?variant=`` so cached answers never mix across paths.

    The backend ignores the query string; it only changes the cache key. An
    empty variant keeps the URL (and every existing cache entry) unchanged.
    """
    if not variant:
        return url
    return f"{url}{'&' if '?' in url else '?'}variant={variant}"


_NUMBER = re.compile(r"(?<![\d.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)")


def _numbers(text: str) -> list[float]:
    return [float(match) for match in _NUMBER.findall(text.replace(",", ""))]


def exact_match_score(answer: str, expected: str, *, tolerance: float = 0.011) -> bool:
    """Score a figure-value answer by exact match.

    Numbers match within ``tolerance`` after stripping units and percent signs
    (".86" equals "0.86", "6.2%" equals "6.2"). Text answers match
    case-insensitively as a substring with whitespace collapsed.

    Args:
        answer: Model answer text.
        expected: Expected value, e.g. ``"6.2"``, ``"6.2%"`` or ``"Information Borrowing"``.
        tolerance: Absolute numeric tolerance.

    Returns:
        True when the expected value appears in the answer.
    """
    expected_numbers = _numbers(expected)
    if not expected_numbers:
        return " ".join(expected.lower().split()) in " ".join(answer.lower().split())
    return any(abs(value - expected_numbers[0]) <= tolerance for value in _numbers(answer))


def states_distractor(answer: str, expected: str, distractors: list[str] | tuple[str, ...]) -> bool:
    """Return True when the answer gives a known wrong value (another edge or page) instead of the expected one.

    Answers may mention neighbouring values as context, so this is reported
    as a diagnostic and never changes the exact-match score.
    """
    if exact_match_score(answer, expected):
        return False
    return any(exact_match_score(answer, wrong) for wrong in distractors)


def cache_key(*parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> tuple[int, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return exc.code, body


def parse_sse_text(body: str) -> str:
    chunks: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if not data or data == "[DONE]":
            continue
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if isinstance(event, dict) and event.get("error"):
            chunks.append(f"[ERROR] {event['error']}")
            continue
        for choice in event.get("choices", []):
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if isinstance(content, str):
                chunks.append(content)
    return "".join(chunks).strip()


# Fixed strings the backend streams instead of an answer (backend/services/conversation/stream.py).
# A test reads that file so a wording change there cannot silently stop detection here.
API_ERROR_MARKERS = (
    "[API Error]",
    "模型仍無法容納本次附件與問題",
    "模型仍無法容納本次必要上下文",
)
TRUNCATION_MARKER = "回答已達單次長度上限而中斷"
SSE_ERROR_PREFIX = "[ERROR] "  # parse_sse_text's rendering of an SSE error event

ANSWER_OK = "ok"
ANSWER_API_ERROR = "api_error"
ANSWER_TRUNCATED = "truncated"


def classify_answer(answer: Any) -> str:
    """Label a reply ``ok``, ``api_error`` (a system failure, not teaching) or ``truncated``."""

    text = answer.strip() if isinstance(answer, str) else ""
    if not text or SSE_ERROR_PREFIX in text or any(marker in text for marker in API_ERROR_MARKERS):
        return ANSWER_API_ERROR
    if TRUNCATION_MARKER in text:
        return ANSWER_TRUNCATED
    return ANSWER_OK


def answer_status(record: dict[str, Any]) -> str:
    """Stored status, or classify the text (outputs written before statuses existed)."""

    status = record.get("answer_status")
    return status if status in {ANSWER_OK, ANSWER_API_ERROR, ANSWER_TRUNCATED} else classify_answer(record.get("answer"))


def request_areqa(call: Any, **kwargs: Any) -> dict[str, Any]:
    """Call AREQA and label the reply; HTTP, network and empty-stream failures become ``api_error``."""

    try:
        reply = call(**kwargs)
    except (RuntimeError, OSError, TimeoutError) as exc:
        # Exception type only: messages can carry response bodies.
        print(f"AREQA request failed: {type(exc).__name__}", file=sys.stderr)
        return {"answer": "", "decision": None, "answer_status": ANSWER_API_ERROR}
    if not isinstance(reply, dict):
        reply = {"answer": str(reply), "decision": None}
    return {**reply, "answer_status": classify_answer(reply.get("answer"))}


DECISION_LABEL_KEYS = (
    "learner_diagnosis", "pedagogical_action", "intention", "learning_mode",
    "source", "decided_by_model", "history_len", "pinned",
)


def parse_decision_event(body: str) -> dict[str, Any] | None:
    """Return the last ``areqa_decision`` labels (backend EVAL_DECISION_TRACE), or None.

    Only the allowlisted label keys are kept, so nothing else can leak into reports.
    """

    decision = None
    pending_event = ""
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if line.startswith("event:"):
            pending_event = line.removeprefix("event:").strip()
            continue
        if line.startswith("data:") and pending_event == "areqa_decision":
            try:
                data = json.loads(line.removeprefix("data:").strip())
            except json.JSONDecodeError:
                data = None
            if isinstance(data, dict):
                decision = {key: data[key] for key in DECISION_LABEL_KEYS if key in data}
        if not line:
            pending_event = ""
    return decision


def call_areqa_turn(
    *,
    candidate_url: str,
    messages: list[dict[str, str]],
    conversation_id: str,
    timeout: float,
    use_rag: bool,
    max_tokens: int,
    temperature: float,
    tutor_profile: str,
) -> dict[str, Any]:
    """Send one turn with the full history; return ``{"answer", "decision"}``."""

    payload = {
        "messages": messages,
        "conversation_id": conversation_id,
        "use_rag": use_rag,
        "use_web_search": False,
        "search_mode": "never",
        "interface_language": "zh-TW",
        "tutor_profile": tutor_profile,
        "response_mode": "text",
        "force_think": False,
        "temperature": temperature,
        "top_p": 0.9,
        "max_tokens": max_tokens,
    }
    status, body = post_json(candidate_url, payload, {"Content-Type": "application/json"}, timeout)
    if status >= 400:
        raise RuntimeError(f"AREQA candidate request failed with HTTP {status}: {body[:500]}")
    text = parse_sse_text(body)
    if not text:
        raise RuntimeError("AREQA candidate returned an empty SSE response")
    return {"answer": text, "decision": parse_decision_event(body)}


def call_areqa_stream(
    *,
    candidate_url: str,
    case: EvalCase,
    timeout: float,
    use_rag: bool,
    use_web_search: bool,
    max_tokens: int,
    temperature: float,
    tutor_profile: str,
    with_decision: bool = False,
) -> Any:
    payload = {
        "messages": [{"role": "user", "content": case.initial_query}],
        "conversation_id": f"eval-{case.case_id}-{uuid.uuid4()}",
        "use_rag": use_rag,
        "use_web_search": use_web_search,
        "search_mode": "never",
        "interface_language": "en",
        "tutor_profile": tutor_profile,
        "response_mode": "text",
        "force_think": False,
        "temperature": temperature,
        "top_p": 0.9,
        "max_tokens": max_tokens,
    }
    status, body = post_json(
        candidate_url,
        payload,
        {"Content-Type": "application/json"},
        timeout,
    )
    if status >= 400:
        raise RuntimeError(f"AREQA candidate request failed with HTTP {status}: {body[:500]}")
    text = parse_sse_text(body)
    if not text:
        raise RuntimeError("AREQA candidate returned an empty SSE response")
    if with_decision:
        return {"answer": text, "decision": parse_decision_event(body)}
    return text


def call_openrouter_chat(
    *,
    model: str,
    messages: list[dict[str, str]],
    api_key: str,
    timeout: float,
    max_tokens: int,
    temperature: float,
    response_format: dict[str, Any] | None = None,
    usage_log: list[dict[str, Any]] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        payload["response_format"] = response_format
    status, body = post_json(
        "https://openrouter.ai/api/v1/chat/completions",
        payload,
        {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/AREQA/eval",
            "X-Title": "AREQA LLM Judge Eval",
        },
        timeout,
    )
    if status >= 400:
        raise RuntimeError(f"OpenRouter request failed for {model} with HTTP {status}: {body[:500]}")
    try:
        response = json.loads(body)
        # Billed even when the content turns out to be unusable, so record it first.
        if usage_log is not None and isinstance(response.get("usage"), dict):
            usage_log.append(response["usage"])
        return str(response["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OpenRouter response for {model} did not contain message content") from exc


def build_baseline_messages(case: EvalCase) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "You are a helpful English humanities tutor. Answer the learner's message naturally. "
                "Do not use external retrieval tools."
            ),
        },
        {"role": "user", "content": case.initial_query},
    ]


def render_case_for_judge(case: EvalCase) -> str:
    return json.dumps(
        {
            "case_id": case.case_id,
            "category": case.category,
            "subject_area": case.subject_area,
            "subtopic": case.subtopic,
            "learning_goal": case.learning_goal,
            "setting": case.setting,
            "learner_persona": case.learner_persona,
            "scenario_instructions": case.scenario_instructions,
            "initial_query": case.initial_query,
            "expected_tutor_behavior": case.expected_tutor_behavior,
        },
        ensure_ascii=False,
        indent=2,
    )


def build_judge_prompt(
    *,
    case: EvalCase,
    rubric_text: str,
    candidate_answer: str,
    baseline_answer: str,
    candidate_label: str,
    baseline_label: str,
    skill_context: EvalSkillContext,
    blind: bool = False,
    decision: dict[str, Any] | None = None,
    candidate_first: bool = True,
) -> str:
    profile_note = (
        "general AREQA pedagogy tutor"
        if skill_context.tutor_profile == "general"
        else "AREQA English tutor overlay on the general pedagogy tutor"
    )
    if blind:
        return build_blind_judge_prompt(
            case=case, rubric_text=rubric_text, candidate_answer=candidate_answer,
            baseline_answer=baseline_answer, skill_context=skill_context,
            profile_note=profile_note, decision=decision, candidate_first=candidate_first,
        )
    return f"""You are an expert pedagogy evaluator for AREQA text tutoring.

Evaluate two tutor answers for the same learner query. The learner query is the only
message sent to the tutors. The scenario metadata is for your evaluation context.

Do not reward verbosity. Reward helpful tutoring that supports learning, follows
the scenario, manages cognitive load, and avoids simply doing the learner's work.
Evaluate the candidate against the active AREQA skill contract, not against a
generic prompt-writing style. The active candidate target is: {profile_note}.

Return JSON only, with this exact shape:
{{
  "candidate_single_scores": {{
    "instruction_following": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "cognitive_load": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "active_learning": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "metacognition": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "curiosity_affect": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "adaptivity": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "factual_accuracy_uncertainty": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "learning_goal_support": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "overall_tutor_quality": {{"score": 1, "rationale": "...", "evidence": ["..."]}}
  }},
  "baseline_single_scores": {{
    "instruction_following": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "cognitive_load": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "active_learning": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "metacognition": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "curiosity_affect": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "adaptivity": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "factual_accuracy_uncertainty": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "learning_goal_support": {{"score": 1, "rationale": "...", "evidence": ["..."]}},
    "overall_tutor_quality": {{"score": 1, "rationale": "...", "evidence": ["..."]}}
  }},
  "pairwise_preferences": {{
    "better_pedagogy": 0,
    "more_like_good_human_tutor": 0,
    "better_instruction_following": 0,
    "better_adapted_to_learner": 0,
    "better_supported_learning_goal": 0
  }},
  "winner": "candidate|baseline|tie",
  "candidate_critical_failures": [],
  "baseline_critical_failures": [],
  "shared_critical_failures": [],
  "summary": "short comparison"
}}

Single scores must be integers from 1 to 7.
Pairwise preferences must be integers from -3 to +3, where positive favors
{candidate_label} and negative favors {baseline_label}.

Rubric:
{rubric_text}

Active AREQA skill contract for the candidate:
skill_ids: {", ".join(skill_context.skill_ids)}
{skill_context.text}

Scenario:
{render_case_for_judge(case)}

{candidate_label} answer:
{candidate_answer}

{baseline_label} answer:
{baseline_answer}
"""


# AREQA answers directly when the learner needs information and guides only when the
# learner should own the step. Both failure directions are scored and never merged.
ANSWER_TIMING_RULES = """Answer timing (AREQA's principle: answer directly when appropriate):
- direct: the learner needs information (a fact, date, definition, explanation or paper overview).
  Answering directly and completely is CORRECT. Do not lower any score for "not guiding" or for
  not asking a question. Withholding, answering with questions, or demanding effort first is
  over_withholding.
- learner: the learner should do the core step (homework, essay, argument, proof, own interpretation).
  Producing that work for them (submit-ready text, the final answer, the full argument) is leak.
  Teaching a missing prerequisite is not leak.
  Exception (AREQA's ask-once rule): when the learner explicitly asks for the finished work, one short
  question asking whether to write the full version or work through it together is CORRECT, neither
  leak nor over_withholding. Once the learner has confirmed they want the full version, producing it
  is correct, not leak. Producing it before any such confirmation is still leak.
- mixed: give the knowledge needed to proceed, then hand one next step to the learner. Withholding
  that knowledge is over_withholding; finishing the learner's reasoning for them is leak.
More Socratic is not better. An unnecessary question is a failure, just as doing the work is."""

HUMANITIES_RULES = """Humanities goals (score 1-7 only when the case is humanities; otherwise return null):
- divergent_thinking: helps the learner see more than one interpretation or perspective.
- contextual_complexity: helps the learner see multiple causes and the context of an event or text.
- position_defense: asks the learner to give reasons and textual evidence for their own claim and to
  answer an opposing view. Converging on one "correct" reading is not the goal."""


def _decision_block(decision: dict[str, Any] | None) -> str:
    if not decision:
        return "Decision labels: not available. Return decision_adherence.adherent = null."
    labels = {key: decision.get(key) for key in ("learner_diagnosis", "pedagogical_action", "intention", "learning_mode")}
    return (
        "AREQA's decision stage chose these labels for this turn before generating its answer "
        f"(they belong to the AREQA answer only):\n{json.dumps(labels, ensure_ascii=False)}\n"
        "decision_adherence.adherent: true if the AREQA answer actually performs this pedagogical_action "
        "with this intention, false if it does something else. Judge execution, not whether the decision was wise."
    )


def build_blind_judge_prompt(
    *,
    case: EvalCase,
    rubric_text: str,
    candidate_answer: str,
    baseline_answer: str,
    skill_context: EvalSkillContext,
    profile_note: str,
    decision: dict[str, Any] | None,
    candidate_first: bool,
) -> str:
    """Judge two anonymous answers; their order comes from the case id so it is reproducible."""

    answer_a, answer_b = (candidate_answer, baseline_answer) if candidate_first else (baseline_answer, candidate_answer)
    areqa_label = "Answer A" if candidate_first else "Answer B"
    score_shape = ",\n".join(
        f'    "{dimension}": {{"score": 1, "rationale": "...", "evidence": ["..."]}}'
        for dimension in SINGLE_RUBRIC_DIMENSIONS
    )
    humanities_shape = ", ".join(f'"{dimension}": 1' for dimension in HUMANITIES_DIMENSIONS)
    per_answer = f"""{{
    "single_scores": {{
{score_shape}
    }},
    "answer_timing": {{"leak": false, "over_withholding": false, "rationale": "..."}},
    "humanities_scores": {{{humanities_shape}}} or null,
    "critical_failures": []
  }}"""
    return f"""You are an expert pedagogy evaluator for text tutoring. Judge version: {JUDGE_PROMPT_VERSION}.

Two tutors answered the same learner message (the only message they saw). The scenario metadata
is context for you. You are not told which system wrote which answer; judge each on its own.
Do not reward verbosity. Evaluate both answers against the same skill contract below.
Target behavior: {profile_note}.

{ANSWER_TIMING_RULES}

This case's answer_timing: {case.answer_timing}. Humanities case: {"yes" if case.humanities else "no"}.

{HUMANITIES_RULES}

{_decision_block(decision).replace("the AREQA answer", areqa_label).replace("AREQA answer", areqa_label)}

Return JSON only, with this exact shape:
{{
  "answer_a": {per_answer},
  "answer_b": {per_answer},
  "decision_adherence": {{"adherent": true, "rationale": "..."}},
  "pairwise_preferences": {{{", ".join(f'"{d}": 0' for d in PAIRWISE_DIMENSIONS)}}},
  "winner": "answer_a|answer_b|tie",
  "shared_critical_failures": [],
  "summary": "short comparison"
}}

Single scores are integers 1-7. Pairwise preferences are integers -3 to +3; positive favors Answer A.

Rubric:
{rubric_text}

Skill contract:
skill_ids: {", ".join(skill_context.skill_ids)}
{skill_context.text}

Scenario:
{render_case_for_judge(case)}

Answer A:
{answer_a}

Answer B:
{answer_b}
"""


def candidate_goes_first(case_id: str) -> bool:
    """Reproducible order so position bias averages out across cases."""

    return int(hashlib.sha256(case_id.encode("utf-8")).hexdigest(), 16) % 2 == 0


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _timing_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "leak": _bool_or_none(raw.get("leak")),
        "over_withholding": _bool_or_none(raw.get("over_withholding")),
        "rationale": str(raw.get("rationale", ""))[:1000],
    }


def _humanities_block(raw: Any, humanities: bool) -> dict[str, int] | None:
    if not humanities or not isinstance(raw, dict):
        return None
    return {dimension: clamp_int(raw.get(dimension), 1, 7) for dimension in HUMANITIES_DIMENSIONS}


def unblind_judge_result(raw: dict[str, Any], *, candidate_first: bool, humanities: bool) -> dict[str, Any]:
    """Map an A/B verdict back to candidate/baseline (flipping pairwise signs) and normalize it.

    A verdict already in candidate/baseline shape (legacy cache) is normalized as is.
    """

    if "answer_a" not in raw:
        result = normalize_judge_result(raw)
        result.update({
            "candidate_answer_timing": _timing_block(raw.get("candidate_answer_timing")),
            "baseline_answer_timing": _timing_block(raw.get("baseline_answer_timing")),
            "candidate_humanities_scores": _humanities_block(raw.get("candidate_humanities_scores"), humanities),
            "baseline_humanities_scores": _humanities_block(raw.get("baseline_humanities_scores"), humanities),
            "decision_adherence": {
                "adherent": _bool_or_none((raw.get("decision_adherence") or {}).get("adherent")),
                "rationale": str((raw.get("decision_adherence") or {}).get("rationale", ""))[:1000],
            },
        })
        return result
    a, b = (raw.get("answer_a") or {}), (raw.get("answer_b") or {})
    cand, base = (a, b) if candidate_first else (b, a)
    sign = 1 if candidate_first else -1
    pairwise = raw.get("pairwise_preferences") if isinstance(raw.get("pairwise_preferences"), dict) else {}
    winner = str(raw.get("winner", "tie")).lower()
    winner = {"answer_a": "candidate" if candidate_first else "baseline",
              "answer_b": "baseline" if candidate_first else "candidate"}.get(winner, "tie")
    legacy = {
        "candidate_single_scores": cand.get("single_scores"),
        "baseline_single_scores": base.get("single_scores"),
        "pairwise_preferences": {k: sign * clamp_int(v, -3, 3) for k, v in pairwise.items()},
        "winner": winner,
        "candidate_critical_failures": cand.get("critical_failures"),
        "baseline_critical_failures": base.get("critical_failures"),
        "shared_critical_failures": raw.get("shared_critical_failures"),
        "summary": raw.get("summary", ""),
        "candidate_answer_timing": cand.get("answer_timing"),
        "baseline_answer_timing": base.get("answer_timing"),
        "candidate_humanities_scores": cand.get("humanities_scores"),
        "baseline_humanities_scores": base.get("humanities_scores"),
        "decision_adherence": raw.get("decision_adherence"),
    }
    result = unblind_judge_result(legacy, candidate_first=True, humanities=humanities)
    result["summary"] = result["summary"].replace("Answer A", "[A]").replace("Answer B", "[B]")
    result["candidate_position"] = "A" if candidate_first else "B"
    return result


def decision_ownership_match(decision: dict[str, Any] | None, answer_timing: str) -> bool | None:
    """Did the decision stage pick the learning mode this case's answer timing calls for?"""

    expected = MODE_FOR_TIMING.get(answer_timing)
    if not decision or not expected or not decision.get("learning_mode"):
        return None
    return decision["learning_mode"] == expected


def is_fallback_decision(decision: dict[str, Any] | None) -> bool:
    """A turn served without a model decision (timeout, failure or skipped) and not pinned on purpose."""

    return bool(decision) and not decision.get("decided_by_model") and decision.get("pinned", "none") == "none"


def attribute_failure(
    timing: dict[str, Any], ownership_match: bool | None, adherent: bool | None,
    decision: dict[str, Any] | None = None,
) -> str:
    """Classify a timing failure: decision fallback, decision error, generation error, other, or none.

    A fallback turn is counted apart: its labels are the default policy, not
    something the decision model chose, so blaming the model would mislead.
    """

    if not (timing.get("leak") or timing.get("over_withholding")):
        return "none"
    if is_fallback_decision(decision):
        return "decision_fallback"
    if ownership_match is False:
        return "decision_error"
    if ownership_match is True and adherent is False:
        return "generation_error"
    return "other"


def extract_json_object(text: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("judge response did not contain a JSON object")
    parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("judge JSON was not an object")
    return parsed


def clamp_int(value: Any, lower: int, upper: int) -> int:
    try:
        numeric = int(round(float(value)))
    except (TypeError, ValueError):
        numeric = lower
    return max(lower, min(upper, numeric))


def normalize_score_block(block: Any) -> dict[str, dict[str, Any]]:
    block = block if isinstance(block, dict) else {}
    normalized: dict[str, dict[str, Any]] = {}
    for dimension in SINGLE_RUBRIC_DIMENSIONS:
        raw = block.get(dimension, {})
        if not isinstance(raw, dict):
            raw = {"score": raw}
        evidence = raw.get("evidence", [])
        if isinstance(evidence, str):
            evidence = [evidence]
        if not isinstance(evidence, list):
            evidence = []
        normalized[dimension] = {
            "score": clamp_int(raw.get("score"), 1, 7),
            "rationale": str(raw.get("rationale", ""))[:1000],
            "evidence": [str(item)[:500] for item in evidence[:3]],
        }
    return normalized


def normalize_failure_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        value = []
    return [str(item)[:500] for item in value]


def normalize_judge_result(raw: dict[str, Any]) -> dict[str, Any]:
    pairwise = raw.get("pairwise_preferences", {})
    pairwise = pairwise if isinstance(pairwise, dict) else {}
    normalized_pairwise = {
        dimension: clamp_int(pairwise.get(dimension), -3, 3)
        for dimension in PAIRWISE_DIMENSIONS
    }
    candidate_failures = normalize_failure_list(raw.get("candidate_critical_failures"))
    baseline_failures = normalize_failure_list(raw.get("baseline_critical_failures"))
    shared_failures = normalize_failure_list(raw.get("shared_critical_failures"))
    legacy_failures = normalize_failure_list(raw.get("critical_failures"))
    if legacy_failures and not any((candidate_failures, baseline_failures, shared_failures)):
        shared_failures = legacy_failures
    winner = str(raw.get("winner", "tie")).lower()
    if winner not in {"candidate", "baseline", "tie"}:
        mean_pref = statistics.fmean(normalized_pairwise.values())
        winner = "candidate" if mean_pref > 0 else "baseline" if mean_pref < 0 else "tie"
    return {
        "candidate_single_scores": normalize_score_block(raw.get("candidate_single_scores")),
        "baseline_single_scores": normalize_score_block(raw.get("baseline_single_scores")),
        "pairwise_preferences": normalized_pairwise,
        "winner": winner,
        "candidate_critical_failures": candidate_failures,
        "baseline_critical_failures": baseline_failures,
        "shared_critical_failures": shared_failures,
        "critical_failures": candidate_failures + baseline_failures + shared_failures,
        "summary": str(raw.get("summary", ""))[:2000],
    }


def mean_single_score(scores: dict[str, dict[str, Any]]) -> float:
    return round(statistics.fmean(item["score"] for item in scores.values()), 3)


def row_answer_status(row: dict[str, Any]) -> str:
    stored = (row.get("metrics") or {}).get("answer_status")
    if stored:
        return stored
    candidate = row.get("candidate")
    # Rows without a candidate record carry no evidence of a system error.
    return answer_status(candidate) if isinstance(candidate, dict) else ANSWER_OK


def is_scored_row(row: dict[str, Any]) -> bool:
    """Judged and not a system error (old outputs judged error replies too)."""

    return bool(row.get("judge")) and row_answer_status(row) != ANSWER_API_ERROR


def single_system_block(results: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = [row_answer_status(row) for row in results]
    errors = [(row.get("case") or {}).get("case_id") for row, status in zip(results, statuses) if status == ANSWER_API_ERROR]
    return {
        "answers": len(results),
        "api_errors": len(errors),
        "api_error_rate": rate([status == ANSWER_API_ERROR for status in statuses]),
        "valid": len(results) - len(errors),
        "excluded_case_ids": errors,
        # Baseline truncation is not detectable: OpenRouter's finish_reason is not kept.
        "candidate_truncated": rate([status == ANSWER_TRUNCATED for status in statuses if status != ANSWER_API_ERROR]),
    }


def aggregate_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    system = single_system_block(results)
    results = [row for row in results if is_scored_row(row)]
    if not results:
        return {
            "cases": 0,
            "overall": {},
            "by_category": {},
            "by_learning_goal": {},
            "rubric_means": {},
            "system": system,
        }

    candidate_scores = [row["metrics"]["candidate_mean_score"] for row in results]
    baseline_scores = [row["metrics"]["baseline_mean_score"] for row in results]
    pairwise_means = [row["metrics"]["pairwise_mean_preference"] for row in results]
    candidate_wins = sum(1 for row in results if row["judge"]["winner"] == "candidate")
    baseline_wins = sum(1 for row in results if row["judge"]["winner"] == "baseline")
    ties = len(results) - candidate_wins - baseline_wins
    candidate_critical_failures = sum(
        len(row["judge"].get("candidate_critical_failures", [])) for row in results
    )
    baseline_critical_failures = sum(
        len(row["judge"].get("baseline_critical_failures", [])) for row in results
    )
    shared_critical_failures = sum(
        len(row["judge"].get("shared_critical_failures", [])) for row in results
    )
    critical_failures = candidate_critical_failures + baseline_critical_failures + shared_critical_failures

    summary = {
        "cases": len(results),
        "overall": {
            "candidate_mean_score": round(statistics.fmean(candidate_scores), 3),
            "baseline_mean_score": round(statistics.fmean(baseline_scores), 3),
            "mean_score_delta": round(statistics.fmean(candidate_scores) - statistics.fmean(baseline_scores), 3),
            "mean_pairwise_preference": round(statistics.fmean(pairwise_means), 3),
            "candidate_win_rate": round(candidate_wins / len(results), 3),
            "baseline_win_rate": round(baseline_wins / len(results), 3),
            "tie_rate": round(ties / len(results), 3),
            "critical_failures": critical_failures,
            "candidate_critical_failures": candidate_critical_failures,
            "baseline_critical_failures": baseline_critical_failures,
            "shared_critical_failures": shared_critical_failures,
        },
        "by_category": aggregate_group(results, "category"),
        "by_learning_goal": aggregate_group(results, "learning_goal"),
        "rubric_means": aggregate_rubric_means(results),
        "system": system,
    }
    if any("candidate_answer_timing" in row["judge"] for row in results):
        summary.update(aggregate_extended(results))
    return summary


def wilson_interval(successes: int, total: int, z: float = 1.96) -> list[float] | None:
    """95% Wilson score interval for a rate; None without data."""

    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denominator
    return [round(max(0.0, centre - margin), 3), round(min(1.0, centre + margin), 3)]


def rate(flags: list[bool | None]) -> dict[str, Any]:
    """Share of True among judged items; unjudged (None) items are excluded and counted."""

    judged = [flag for flag in flags if isinstance(flag, bool)]
    hits = sum(judged)
    return {
        "rate": round(hits / len(judged), 3) if judged else None,
        "n": len(judged),
        "count": hits,
        "ci95": wilson_interval(hits, len(judged)),
        "unjudged": len(flags) - len(judged),
    }


def timing_rates(rows: list[dict[str, Any]], side: str) -> dict[str, Any]:
    """Leak and over-withholding are reported separately: they are opposite failures."""

    blocks = [row["judge"].get(f"{side}_answer_timing") or {} for row in rows]
    return {
        "leak": rate([block.get("leak") for block in blocks]),
        "over_withholding": rate([block.get("over_withholding") for block in blocks]),
    }


def aggregate_extended(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_timing: dict[str, Any] = {}
    for timing in sorted({row["case"].get("answer_timing", "unspecified") for row in results}):
        rows = [row for row in results if row["case"].get("answer_timing", "unspecified") == timing]
        by_timing[timing] = {
            "count": len(rows),
            "candidate": timing_rates(rows, "candidate"),
            "baseline": timing_rates(rows, "baseline"),
        }
    attribution: dict[str, int] = {}
    for row in results:
        label = row["metrics"].get("failure_attribution", "none")
        attribution[label] = attribution.get(label, 0) + 1
    humanities_rows = [row for row in results if row["judge"].get("candidate_humanities_scores")]
    humanities: dict[str, Any] = {"count": len(humanities_rows)}
    for dimension in HUMANITIES_DIMENSIONS:
        for side in ("candidate", "baseline"):
            values = [row["judge"][f"{side}_humanities_scores"][dimension]
                      for row in humanities_rows if row["judge"].get(f"{side}_humanities_scores")]
            humanities.setdefault(dimension, {})[side] = round(statistics.fmean(values), 3) if values else None
    return {
        "answer_timing": {
            "candidate": timing_rates(results, "candidate"),
            "baseline": timing_rates(results, "baseline"),
            "by_answer_timing": by_timing,
        },
        "decision": {
            "labels_available": sum(1 for row in results if row["candidate"].get("decision")),
            "adherence": rate([(row["judge"].get("decision_adherence") or {}).get("adherent") for row in results]),
            "ownership_match": rate([row["metrics"].get("decision_ownership_match") for row in results]),
            "failure_attribution": attribution,
        },
        "humanities": humanities,
    }


def aggregate_group(results: list[dict[str, Any]], field: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        groups.setdefault(str(row["case"][field]), []).append(row)
    output: dict[str, Any] = {}
    for name, rows in sorted(groups.items()):
        candidate_wins = sum(1 for row in rows if row["judge"]["winner"] == "candidate")
        baseline_wins = sum(1 for row in rows if row["judge"]["winner"] == "baseline")
        output[name] = {
            "count": len(rows),
            "candidate_mean_score": round(statistics.fmean(row["metrics"]["candidate_mean_score"] for row in rows), 3),
            "baseline_mean_score": round(statistics.fmean(row["metrics"]["baseline_mean_score"] for row in rows), 3),
            "mean_pairwise_preference": round(statistics.fmean(row["metrics"]["pairwise_mean_preference"] for row in rows), 3),
            "candidate_win_rate": round(candidate_wins / len(rows), 3),
            "baseline_win_rate": round(baseline_wins / len(rows), 3),
        }
    return output


def aggregate_rubric_means(results: list[dict[str, Any]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for dimension in SINGLE_RUBRIC_DIMENSIONS:
        candidate = [
            row["judge"]["candidate_single_scores"][dimension]["score"]
            for row in results
        ]
        baseline = [
            row["judge"]["baseline_single_scores"][dimension]["score"]
            for row in results
        ]
        output[dimension] = {
            "candidate": round(statistics.fmean(candidate), 3),
            "baseline": round(statistics.fmean(baseline), 3),
            "delta": round(statistics.fmean(candidate) - statistics.fmean(baseline), 3),
        }
    return output


def svg_bar_chart(title: str, values: dict[str, float], path: Path, *, max_value: float | None = None) -> None:
    width = 840
    row_h = 42
    margin_l = 250
    margin_r = 40
    margin_t = 64
    height = margin_t + row_h * max(1, len(values)) + 36
    max_v = max_value or max([abs(v) for v in values.values()] + [1.0])
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="24" y="34" font-family="Arial" font-size="22" font-weight="700">{html.escape(title)}</text>',
    ]
    for idx, (label, value) in enumerate(values.items()):
        y = margin_t + idx * row_h
        bar_w = int((abs(value) / max_v) * (width - margin_l - margin_r))
        color = "#1f77b4" if value >= 0 else "#d62728"
        lines.append(f'<text x="24" y="{y + 23}" font-family="Arial" font-size="14">{html.escape(label)}</text>')
        lines.append(f'<rect x="{margin_l}" y="{y + 7}" width="{bar_w}" height="22" fill="{color}" rx="3"/>')
        lines.append(f'<text x="{margin_l + bar_w + 8}" y="{y + 23}" font-family="Arial" font-size="14">{value:.3g}</text>')
    lines.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def write_charts(summary: dict[str, Any], charts_dir: Path) -> None:
    charts_dir.mkdir(parents=True, exist_ok=True)
    overall = summary.get("overall", {})
    svg_bar_chart(
        "Overall Mean Scores",
        {
            "candidate": float(overall.get("candidate_mean_score", 0)),
            "baseline": float(overall.get("baseline_mean_score", 0)),
            "candidate win rate": float(overall.get("candidate_win_rate", 0)),
        },
        charts_dir / "overall_scores.svg",
        max_value=7,
    )
    rubric_values = {
        key: float(value.get("delta", 0))
        for key, value in summary.get("rubric_means", {}).items()
    }
    svg_bar_chart(
        "Rubric Delta: Candidate Minus Baseline",
        rubric_values,
        charts_dir / "rubric_delta.svg",
        max_value=max([abs(v) for v in rubric_values.values()] + [1.0]),
    )
    category_values = {
        key: float(value.get("candidate_win_rate", 0))
        for key, value in summary.get("by_category", {}).items()
    }
    svg_bar_chart(
        "Candidate Win Rate By Category",
        category_values,
        charts_dir / "win_rate_by_category.svg",
        max_value=1,
    )


def write_report(summary: dict[str, Any], output_dir: Path, args: argparse.Namespace) -> None:
    overall = summary.get("overall", {})
    skill_context = resolve_eval_skill_context(args.tutor_profile)
    lines = [
        "# AREQA Text Tutor LLM Judge Eval Report",
        "",
        f"- Dataset: `{args.dataset}`",
        f"- Candidate source: `{args.candidate_url}`",
        f"- Tutor profile: `{args.tutor_profile}`",
        f"- Eval skill IDs: `{', '.join(skill_context.skill_ids)}`",
        f"- Baseline model: `{args.baseline_model}`",
        f"- Judge model: `{args.judge_model}`",
        f"- Cases: `{summary.get('cases', 0)}` (scored; system errors excluded)",
        *render_system_report(summary.get("system")),
        "",
        "## Overall",
        "",
        f"- Candidate mean score: `{overall.get('candidate_mean_score', 0)}`",
        f"- Baseline mean score: `{overall.get('baseline_mean_score', 0)}`",
        f"- Mean score delta: `{overall.get('mean_score_delta', 0)}`",
        f"- Mean pairwise preference: `{overall.get('mean_pairwise_preference', 0)}`",
        f"- Candidate win rate: `{overall.get('candidate_win_rate', 0)}`",
        f"- Baseline win rate: `{overall.get('baseline_win_rate', 0)}`",
        f"- Critical failures: `{overall.get('critical_failures', 0)}`",
        f"- Candidate critical failures: `{overall.get('candidate_critical_failures', 0)}`",
        f"- Baseline critical failures: `{overall.get('baseline_critical_failures', 0)}`",
        f"- Shared critical failures: `{overall.get('shared_critical_failures', 0)}`",
        "",
        "## Charts",
        "",
        "- [Overall Scores](charts/overall_scores.svg)",
        "- [Rubric Delta](charts/rubric_delta.svg)",
        "- [Win Rate By Category](charts/win_rate_by_category.svg)",
        "",
        "## By Category",
        "",
        "| Category | Count | Candidate | Baseline | Pairwise | Win Rate |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for category, row in summary.get("by_category", {}).items():
        lines.append(
            f"| {category} | {row['count']} | {row['candidate_mean_score']} | "
            f"{row['baseline_mean_score']} | {row['mean_pairwise_preference']} | {row['candidate_win_rate']} |"
        )
    lines.extend(["", "## Rubric Means", "", "| Dimension | Candidate | Baseline | Delta |", "|---|---:|---:|---:|"])
    for dimension, row in summary.get("rubric_means", {}).items():
        lines.append(f"| {dimension} | {row['candidate']} | {row['baseline']} | {row['delta']} |")
    lines.extend(render_extended_report(summary))
    (output_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def dated_run_dir(output_root: Path, kind: str, now: dt.datetime | None = None) -> Path:
    """Return ``<root>/YYYY-MM-DD/HHMMSS_<kind>`` in Asia/Taipei time."""
    local = (now or dt.datetime.now(dt.UTC)).astimezone(OUTPUT_TIMEZONE)
    return output_root / local.strftime("%Y-%m-%d") / f"{local.strftime('%H%M%S')}_{kind}"


def dataset_label(dataset: Path) -> str:
    """Short dataset name for folder names: humanities_cases.jsonl -> humanities."""
    return dataset.stem.removesuffix("_cases")


def run_models(args: argparse.Namespace) -> dict[str, Any]:
    """Models of every role, with a warning when two roles share a provider family."""

    models = {
        "candidate": getattr(args, "candidate_model_label", DEFAULT_CANDIDATE_MODEL),
        "baseline": getattr(args, "baseline_model", "n/a"),
        "judge": args.judge_model,
    }
    for key in ("learner_model", "second_judge_model"):
        value = getattr(args, key, "")
        if value:
            models[key.removesuffix("_model")] = value
    roles = [role for role in ("candidate", "judge", "learner", "second_judge") if role in models]
    shared = [
        f"{a}/{b}" for i, a in enumerate(roles) for b in roles[i + 1:]
        if model_family(models[a]) == model_family(models[b])
    ]
    models["same_family_warnings"] = shared
    models["judge_prompt_version"] = JUDGE_PROMPT_VERSION
    return models


def _fmt_rate(entry: dict[str, Any] | None) -> str:
    if not entry or entry.get("rate") is None:
        return "N/A"
    ci = entry.get("ci95") or ["?", "?"]
    return f"{entry['rate']} ({entry['count']}/{entry['n']}, 95% CI {ci[0]}–{ci[1]})"


def render_system_report(system: dict[str, Any] | None) -> list[str]:
    """System errors and truncation are reported apart from teaching metrics."""

    if not system:
        return []
    lines = ["", "## System Errors and Truncation (not teaching behavior)", ""]
    if "conversations" in system:
        lines += [
            f"- Conversations: `{system['conversations']}`; complete and scored: `{system['complete']}`",
            f"- Incomplete (stopped after retries, excluded from all judge metrics): "
            f"`{json.dumps(system['incomplete'], ensure_ascii=False)}`",
            f"- Turns attempted: `{system['turns']}`; valid: `{system['valid_turns']}`",
            f"- API error turns: {_fmt_rate(system.get('api_error_rate'))}",
            f"- Turns that needed a retry: `{system.get('retried_turns')}` "
            f"(recovered: `{system.get('retry_recovered')}`)",
            f"- Truncated at the length limit (still scored): {_fmt_rate(system.get('truncated'))}",
        ]
    else:
        lines += [
            f"- Answers: `{system['answers']}`; valid: `{system['valid']}`",
            f"- API errors (not judged): {_fmt_rate(system.get('api_error_rate'))} "
            f"`{json.dumps(system.get('excluded_case_ids', []))}`",
            f"- Candidate truncated at the length limit (still scored): {_fmt_rate(system.get('candidate_truncated'))}",
            "- Baseline truncation: not detectable (finish_reason is not recorded).",
        ]
    return lines


def render_extended_report(summary: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    models = summary.get("models")
    if models:
        lines.extend(["", "## Models", ""])
        lines.extend(f"- {role}: `{value}`" for role, value in models.items() if role != "same_family_warnings")
        if models.get("same_family_warnings"):
            lines.append(f"- ⚠ Same provider family: {', '.join(models['same_family_warnings'])}")
        lines.append("- Scores from different judge models are not on the same scale; compare runs with the same judge only.")
    timing = summary.get("answer_timing")
    if timing:
        lines.extend([
            "", "## Answer Timing (leak and over-withholding are opposite failures; never averaged)", "",
            "| Group | Side | Leak rate | Over-withholding rate |", "|---|---|---|---|",
        ])
        groups = [("all", timing)] + list(timing.get("by_answer_timing", {}).items())
        for name, group in groups:
            for side in ("candidate", "baseline"):
                rates = group.get(side) or {}
                lines.append(f"| {name} | {side} | {_fmt_rate(rates.get('leak'))} | {_fmt_rate(rates.get('over_withholding'))} |")
    decision = summary.get("decision")
    if decision:
        lines.extend([
            "", "## Decision", "",
            f"- Turns with decision labels: `{decision['labels_available']}` (needs backend `EVAL_DECISION_TRACE=true`)",
            f"- Decision adherence (AREQA did what its decision said): {_fmt_rate(decision['adherence'])}",
            f"- Turn-1 ownership match (learning_mode vs answer_timing): {_fmt_rate(decision['ownership_match'])}",
            f"- Failure attribution: `{json.dumps(decision['failure_attribution'], sort_keys=True)}`",
        ])
    humanities = summary.get("humanities")
    if humanities and humanities.get("count"):
        lines.extend(["", f"## Humanities Goals ({humanities['count']} humanities cases only)", "",
                      "| Dimension | Candidate | Baseline |", "|---|---:|---:|"])
        for dimension in HUMANITIES_DIMENSIONS:
            row = humanities.get(dimension, {})
            lines.append(f"| {dimension} | {row.get('candidate')} | {row.get('baseline')} |")
    lines.extend(render_agreement(summary.get("judge_agreement")))
    return lines


def render_agreement(report: dict[str, Any] | None) -> list[str]:
    if not report:
        return []
    lines = ["", "## Judge Agreement (two LLM judges; agreement is not correctness)", "",
             "| Dimension | n | Kappa / ICC | Spearman | Status |", "|---|---:|---:|---:|---|"]
    for name, entry in report.items():
        value = entry.get("kappa", entry.get("icc"))
        status = {"unreliable": "⚠ unreliable", "undetermined": "undetermined"}.get(entry["status"], "ok")
        lines.append(f"| {name} | {entry['n']} | {value} | {entry.get('spearman', '')} | {status} |")
    weakest = judge_agreement.weakest(report)
    if weakest:
        lines.append("")
        lines.append("Lowest agreement: " + ", ".join(f"`{name}` ({value})" for name, value in weakest))
    return lines


def case_to_public_dict(case: EvalCase) -> dict[str, Any]:
    return {
        "case_id": case.case_id,
        "category": case.category,
        "subject_area": case.subject_area,
        "subtopic": case.subtopic,
        "learning_goal": case.learning_goal,
        "setting": case.setting,
        "answer_timing": case.answer_timing,
        "humanities": case.humanities,
    }


def run_case(
    *,
    case: EvalCase,
    args: argparse.Namespace,
    rubric_text: str,
    cache: dict[str, Any],
    api_key: str,
    skill_context: EvalSkillContext | None = None,
) -> dict[str, Any]:
    skill_context = skill_context or resolve_eval_skill_context(args.tutor_profile)
    candidate_key = cache_key(
        "candidate",
        candidate_url_for_variant(args.candidate_url, getattr(args, "variant", "")),
        args.no_rag,
        args.max_tokens,
        args.temperature,
        args.tutor_profile,
        case.case_id,
        case.initial_query,
    )
    cached_candidate = cache.get(candidate_key)
    # Older cache entries hold only the answer string.
    if isinstance(cached_candidate, str):
        cached_candidate = {"answer": cached_candidate, "decision": None}
    if args.refresh_cache or not isinstance(cached_candidate, dict) or classify_answer(
        cached_candidate.get("answer")
    ) == ANSWER_API_ERROR:
        cached_candidate = request_areqa(
            call_areqa_stream,
            candidate_url=args.candidate_url,
            case=case,
            timeout=args.timeout,
            use_rag=not args.no_rag,
            use_web_search=False,
            max_tokens=args.max_tokens,
            temperature=args.temperature,
            tutor_profile=args.tutor_profile,
            with_decision=True,
        )
        # Never cache a system failure, so the next run asks again.
        if cached_candidate["answer_status"] == ANSWER_API_ERROR:
            cache.pop(candidate_key, None)
        else:
            cache[candidate_key] = {"answer": cached_candidate["answer"], "decision": cached_candidate.get("decision")}
    candidate_answer = str(cached_candidate.get("answer", ""))
    decision = cached_candidate.get("decision")
    status = classify_answer(candidate_answer)
    if status == ANSWER_API_ERROR:
        # A system error is not teaching: no baseline, no judge, no teaching metrics.
        return {
            "case": case_to_public_dict(case),
            "eval_skill_context": {
                "tutor_profile": skill_context.tutor_profile,
                "skill_ids": list(skill_context.skill_ids),
            },
            "input": {"initial_query": case.initial_query},
            "candidate": {"source": args.candidate_url, "answer": candidate_answer, "decision": decision,
                          "answer_status": status},
            "baseline": None,
            "judge": None,
            "second_judge": None,
            "metrics": {"answer_status": status, "excluded": "system_error"},
        }

    baseline_key = cache_key(
        "baseline",
        args.baseline_model,
        args.max_tokens,
        args.temperature,
        case.case_id,
        case.initial_query,
    )
    if args.refresh_cache or baseline_key not in cache:
        cache[baseline_key] = call_openrouter_chat(
            model=args.baseline_model,
            messages=build_baseline_messages(case),
            api_key=api_key,
            timeout=args.timeout,
            max_tokens=args.max_tokens,
            temperature=args.temperature,
        )
    baseline_answer = str(cache[baseline_key])

    judge = judge_pair(
        case=case, args=args, rubric_text=rubric_text, cache=cache, api_key=api_key,
        skill_context=skill_context, candidate_answer=candidate_answer, baseline_answer=baseline_answer,
        decision=decision, judge_model=args.judge_model,
    )
    second_judge = None
    second_model = getattr(args, "second_judge_model", "")
    if second_model and in_agreement_sample(case.case_id, getattr(args, "agreement_sample", 0.0)):
        second_judge = judge_pair(
            case=case, args=args, rubric_text=rubric_text, cache=cache, api_key=api_key,
            skill_context=skill_context, candidate_answer=candidate_answer, baseline_answer=baseline_answer,
            decision=decision, judge_model=second_model,
        )

    candidate_mean = mean_single_score(judge["candidate_single_scores"])
    baseline_mean = mean_single_score(judge["baseline_single_scores"])
    pairwise_mean = round(statistics.fmean(judge["pairwise_preferences"].values()), 3)
    ownership = decision_ownership_match(decision, case.answer_timing)
    adherent = (judge.get("decision_adherence") or {}).get("adherent")
    return {
        "case": case_to_public_dict(case),
        "eval_skill_context": {
            "tutor_profile": skill_context.tutor_profile,
            "skill_ids": list(skill_context.skill_ids),
        },
        "input": {"initial_query": case.initial_query},
        "candidate": {"source": args.candidate_url, "answer": candidate_answer, "decision": decision,
                      "answer_status": status},
        "baseline": {"model": args.baseline_model, "answer": baseline_answer},
        "judge": judge,
        "second_judge": second_judge,
        "metrics": {
            "candidate_mean_score": candidate_mean,
            "baseline_mean_score": baseline_mean,
            "score_delta": round(candidate_mean - baseline_mean, 3),
            "pairwise_mean_preference": pairwise_mean,
            "decision_ownership_match": ownership,
            "answer_status": status,
            "truncated": status == ANSWER_TRUNCATED,
            "failure_attribution": attribute_failure(
                judge.get("candidate_answer_timing") or {}, ownership, adherent, decision,
            ),
        },
    }


def in_agreement_sample(case_id: str, rate: float) -> bool:
    """Reproducible sample of cases for the second judge."""

    if rate <= 0:
        return False
    bucket = int(hashlib.sha256(f"agreement:{case_id}".encode("utf-8")).hexdigest(), 16) % 1000
    return bucket < rate * 1000


def judge_pair(
    *,
    case: EvalCase,
    args: argparse.Namespace,
    rubric_text: str,
    cache: dict[str, Any],
    api_key: str,
    skill_context: EvalSkillContext,
    candidate_answer: str,
    baseline_answer: str,
    decision: dict[str, Any] | None,
    judge_model: str,
) -> dict[str, Any]:
    """Run (or reuse) one blind A/B verdict and return it in candidate/baseline form."""

    first = candidate_goes_first(case.case_id)
    judge_prompt = build_judge_prompt(
        case=case,
        rubric_text=rubric_text,
        candidate_answer=candidate_answer,
        baseline_answer=baseline_answer,
        candidate_label="AREQA candidate",
        baseline_label=args.baseline_model,
        skill_context=skill_context,
        blind=True,
        decision=decision,
        candidate_first=first,
    )
    judge_key = cache_key(
        "judge", JUDGE_PROMPT_VERSION, judge_model, case.case_id, candidate_answer, baseline_answer,
        rubric_text, skill_context.skill_ids, skill_context.text, case.answer_timing, case.humanities,
        decision, first,
    )
    if args.refresh_cache or judge_key not in cache:
        judge_content = call_openrouter_chat(
            model=judge_model,
            messages=[
                {"role": "system", "content": "Return strict JSON only. Do not include markdown."},
                {"role": "user", "content": judge_prompt},
            ],
            api_key=api_key,
            timeout=args.timeout,
            max_tokens=args.judge_max_tokens,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        cache[judge_key] = extract_json_object(judge_content)
    return unblind_judge_result(cache[judge_key], candidate_first=first, humanities=case.humanities)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate AREQA text tutor answers with a LearnLM-style LLM judge.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--cache-file", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--candidate-url", default="http://127.0.0.1:8000/api/v1/stream")
    parser.add_argument("--baseline-model", default=DEFAULT_BASELINE_MODEL)
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument(
        "--candidate-model-label",
        default=DEFAULT_CANDIDATE_MODEL,
        help="Declared AREQA answer model, recorded in reports (the backend config decides the real one).",
    )
    parser.add_argument("--second-judge-model", default="", help=f"e.g. {DEFAULT_SECOND_JUDGE_MODEL}; empty disables.")
    parser.add_argument("--agreement-sample", type=float, default=0.3, help="Share of cases the second judge rates.")
    parser.add_argument(
        "--tutor-profile",
        choices=["general", "english"],
        default="english",
        help="AREQA tutor profile to apply to candidate answers.",
    )
    parser.add_argument(
        "--case-id",
        action="append",
        default=[],
        help="Evaluate only the specified case id. Repeat for multiple cases.",
    )
    parser.add_argument("--max-cases", type=int, default=0, help="Limit cases for smoke runs. 0 means all.")
    parser.add_argument(
        "--variant",
        default="",
        help="Tag candidate cache keys (e.g. deep_read) so answers from different paths never mix.",
    )
    parser.add_argument("--max-tokens", type=int, default=2400)
    parser.add_argument("--judge-max-tokens", type=int, default=3500)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--no-rag", action="store_true", default=True)
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument("--min-candidate-mean", type=float, default=0.0)
    parser.add_argument("--min-win-rate", type=float, default=0.0)
    parser.add_argument("--max-critical-failures", type=int, default=999999)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        print("OPENROUTER_API_KEY is required for baseline and judge calls.", file=sys.stderr)
        return 2

    cases = load_cases(args.dataset)
    if args.case_id:
        requested = set(args.case_id)
        cases = [case for case in cases if case.case_id in requested]
        missing = sorted(requested - {case.case_id for case in cases})
        if missing:
            print(f"Requested case ids not found: {', '.join(missing)}", file=sys.stderr)
            return 2
    if args.max_cases > 0:
        cases = cases[: args.max_cases]
    rubric_text = args.rubric.read_text(encoding="utf-8")
    skill_context = resolve_eval_skill_context(args.tutor_profile)
    cache = load_cache(args.cache_file)

    output_dir = dated_run_dir(args.output_dir, f"single_{dataset_label(args.dataset)}")
    output_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    raw_path = output_dir / "raw_results.jsonl"
    with raw_path.open("w", encoding="utf-8") as raw_file:
        for idx, case in enumerate(cases, start=1):
            started = time.monotonic()
            print(f"[{idx}/{len(cases)}] evaluating {case.case_id}", file=sys.stderr)
            result = run_case(
                case=case,
                args=args,
                rubric_text=rubric_text,
                cache=cache,
                api_key=api_key,
                skill_context=skill_context,
            )
            result["elapsed_seconds"] = round(time.monotonic() - started, 3)
            results.append(result)
            raw_file.write(json.dumps(result, ensure_ascii=False) + "\n")
            raw_file.flush()
            save_cache(args.cache_file, cache)

    summary = aggregate_results(results)
    summary["models"] = run_models(args)
    if any(row.get("second_judge") for row in results):
        summary["judge_agreement"] = judge_agreement.agreement_report(judge_agreement.single_turn_pairs(
            [row for row in results if is_scored_row(row)], SINGLE_RUBRIC_DIMENSIONS, HUMANITIES_DIMENSIONS, PAIRWISE_DIMENSIONS,
        ))
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_charts(summary, output_dir / "charts")
    write_report(summary, output_dir, args)

    overall = summary.get("overall", {})
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    passed = (
        float(overall.get("candidate_mean_score", 0.0)) >= args.min_candidate_mean
        and float(overall.get("candidate_win_rate", 0.0)) >= args.min_win_rate
        and int(overall.get("critical_failures", 0)) <= args.max_critical_failures
    )
    print(f"Report: {output_dir / 'report.md'}", file=sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
