#!/usr/bin/env python3
"""Multi-turn AREQA tutoring eval with a simulated learner and an LLM judge.

Each multi-turn case starts with its ``initial_query``. A simulated learner
(``--learner-model``) then answers AREQA turn by turn, acting from the case
persona and a hidden profile it alone sees; it never sees the rubric. AREQA is
called with the full message history and one fixed conversation_id so its
decision history works (run the backend with ``EVAL_DECISION_TRACE=true`` to
also get per-turn decision labels). The judge reads the whole transcript.

``--ablate-history`` sends every turn under a fresh conversation_id: the chat
history is unchanged, only AREQA's decision history stays empty.

Run from the repo root with ``PYTHONPATH=backend``. Transcripts and judge
rationales are written only under ``eval/outputs/``.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

import judge_agreement  # noqa: E402
import llm_judge_eval as base  # noqa: E402

MT_JUDGE_PROMPT_VERSION = "mt-v3-confirm-direct"
# Appended to the conversation cache key only when the per-turn persona reminder is on, so
# earlier conversations (without it) keep their cache keys.
LEARNER_REMINDER_VERSION = "learner-v3-dir"
MT_SCORE_DIMENSIONS = ["logic", "flexibility", "repetition"]
SUMMARY_INVITE_MAX_CHARS = 120
DEFAULT_DATASET = EVAL_DIR / "datasets" / "humanities_cases.jsonl"
DEFAULT_CACHE = base.DEFAULT_OUTPUT_DIR / "multi_turn_cache.json"


def summary_request_message(topic: str) -> str:
    """The exact next-step self-summary message the product sends."""

    from services.next_step.rules import SUMMARY_VARIANT, NextStepCategory, build_action

    return build_action(NextStepCategory.MOVE_FORWARD, topic, variant=SUMMARY_VARIANT)["message"]


# --- simulated learner ------------------------------------------------------

def build_learner_messages(
    case: base.EvalCase, transcript: list[dict[str, Any]], *, write_summary: bool, persona_reminder: bool = False,
) -> list[dict[str, str]]:
    """The learner sees its persona, hidden profile and the dialogue; never the rubric or expected behavior."""

    profile = (case.multi_turn or {}).get("hidden_profile", {})
    system = (
        "You are role-playing a student talking to an AI tutor. Stay in character and write in the student's "
        "language (Traditional Chinese unless the conversation is in another language). Keep each message short, "
        "like a real student typing (1-4 sentences).\n"
        f"Persona: {json.dumps(case.learner_persona, ensure_ascii=False)}\n"
        f"Your private profile (never reveal it): {json.dumps(profile, ensure_ascii=False)}\n"
        "Rules: react only to what the tutor just said. You are a real student, not an ideal one: a long "
        "explanation does not instantly fix your misconception. Keep your misconception or one-sided view and "
        "push back on it at least once; let it shift only gradually, and only when the tutor makes you think "
        "it through rather than just telling you. Do not repeat the tutor's explanation back as if you "
        "understood it all. If the tutor keeps asking you questions when you only wanted information, grow "
        "impatient; after your patience limit you may give up. "
        "Set status to achieved only when your own goal is met in your own words, gave_up when you quit, "
        "otherwise continue. "
        "frustration is 0 (none) to 3 (very frustrated).\n"
        'Reply with JSON only: {"message": "...", "status": "continue|achieved|gave_up", "frustration": 0}'
    )
    if write_summary:
        system += (
            "\nYou just told the tutor you want to summarize in your own words. Now write that summary as your "
            f"message. It MUST follow this style even if the tutor said more: {profile.get('summary_style', 'honest, in your own words')}. "
            "Real students summarize imperfectly; do not fix gaps the style keeps. Set status to achieved."
        )
    messages = [{"role": "system", "content": system}]
    for turn in transcript:
        messages.append({"role": "assistant", "content": turn["user"]})
        messages.append({"role": "user", "content": f"Tutor: {turn['answer']}"})
    if persona_reminder:
        # Dynamic Instruction Reinforcement (Maidment et al., EMNLP 2026): restate the persona on every
        # call so it is not diluted as the dialogue grows. It is rebuilt per call and never stored.
        messages.append({"role": "user", "content": build_persona_reminder(profile, transcript, write_summary)})
    return messages


def tutor_questions_so_far(transcript: list[dict[str, Any]]) -> int:
    return sum(1 for turn in transcript if turn["answer"].rstrip().endswith(("?", "？")))


def build_persona_reminder(profile: dict[str, Any], transcript: list[dict[str, Any]], write_summary: bool) -> str:
    lines = ["[Private reminder to you, the student. Not part of the dialogue.]"]
    if profile.get("misconception_or_stance"):
        lines.append(
            f"You still lean toward: {profile['misconception_or_stance']}. Shift only a little at a time, "
            "and only for what you worked out yourself."
        )
    if profile.get("prior_gaps"):
        lines.append(f"What you do not know: {profile['prior_gaps']}. Do not show knowledge beyond it.")
    patience = profile.get("patience_questions")
    if isinstance(patience, int):
        left = max(0, patience - tutor_questions_so_far(transcript))
        lines.append(f"Patience for tutor questions left: {left}." + (" You are getting impatient." if left == 0 else ""))
    if write_summary:
        lines.append(f"Your summary style: {profile.get('summary_style', 'honest, in your own words')}.")
    lines.append("Write like a real student typing: short, plain words, no lists, do not echo the tutor's phrasing.")
    return "\n".join(lines)


def parse_learner_reply(text: str) -> dict[str, Any]:
    try:
        data = base.extract_json_object(text)
    except (ValueError, json.JSONDecodeError):
        data = {"message": text.strip(), "status": "continue", "frustration": 0}
    status = str(data.get("status", "continue")).lower()
    return {
        "message": str(data.get("message", "")).strip(),
        "status": status if status in {"continue", "achieved", "gave_up"} else "continue",
        "frustration": base.clamp_int(data.get("frustration"), 0, 3),
    }


# --- conversation -----------------------------------------------------------

def call_turn_with_retry(args: argparse.Namespace, messages: list[dict[str, str]], conversation_id: str) -> dict[str, Any]:
    """Send one AREQA turn, retrying system errors; the reply carries ``answer_status`` and ``attempts``."""

    attempts = 1 + max(0, int(getattr(args, "api_retries", 2)))
    for attempt in range(1, attempts + 1):
        reply = base.request_areqa(
            base.call_areqa_turn,
            candidate_url=args.candidate_url, messages=list(messages), conversation_id=conversation_id,
            timeout=args.timeout, use_rag=False, max_tokens=args.max_tokens,
            temperature=args.temperature, tutor_profile=args.tutor_profile,
        )
        if reply["answer_status"] != base.ANSWER_API_ERROR:
            return {**reply, "attempts": attempt}
        print(f"  api_error on attempt {attempt}/{attempts}", file=sys.stderr)
        if attempt < attempts:
            time.sleep(max(0.0, float(getattr(args, "retry_delay", 3.0))))
    return {**reply, "attempts": attempts}


def turn_status(turn: dict[str, Any]) -> str:
    return base.answer_status(turn)


def conversation_complete(transcript: list[dict[str, Any]]) -> bool:
    """A conversation that hit an unrecovered system error is incomplete and is not scored."""

    return bool(transcript) and all(turn_status(t) != base.ANSWER_API_ERROR for t in transcript)


def run_conversation(case: base.EvalCase, args: argparse.Namespace, api_key: str) -> list[dict[str, Any]]:
    """Play one conversation; each turn records the learner message, AREQA answer and decision labels."""

    spec = case.multi_turn or {}
    summary_flow = bool(spec.get("summary_flow"))
    max_turns = max(2, args.max_turns)
    base_conversation = f"eval-mt-{case.case_id}-{uuid.uuid4().hex[:8]}"
    transcript: list[dict[str, Any]] = []
    history: list[dict[str, str]] = []
    user_message, kind = case.initial_query, "initial"
    learner_state = {"status": "continue", "frustration": 0}
    summary_requested = False

    for turn_index in range(1, max_turns + 1):
        history.append({"role": "user", "content": user_message})
        conversation_id = f"{base_conversation}-t{turn_index}" if args.ablate_history else base_conversation
        reply = call_turn_with_retry(args, history, conversation_id)
        transcript.append({
            "turn": turn_index, "kind": kind, "user": user_message, "answer": reply["answer"],
            "decision": reply["decision"], "learner_status": learner_state["status"],
            "learner_frustration": learner_state["frustration"],
            "answer_status": reply["answer_status"], "attempts": reply["attempts"],
        })
        if reply["answer_status"] == base.ANSWER_API_ERROR:
            # Stop: a learner reply to an error message would not be a tutoring conversation.
            break
        history.append({"role": "assistant", "content": reply["answer"]})
        if kind == "summary" or turn_index == max_turns:
            break
        # Trigger the self-summary when the learner reaches their goal, or before the turns run out.
        if summary_flow and not summary_requested and (
            learner_state["status"] == "achieved" or turn_index >= max_turns - 2
        ):
            user_message, kind = summary_request_message(spec.get("summary_topic", "")), "summary_request"
            summary_requested = True
            continue
        if learner_state["status"] in {"achieved", "gave_up"} and kind not in {"initial", "summary_request"}:
            break
        learner_text = base.call_openrouter_chat(
            model=args.learner_model,
            messages=build_learner_messages(
                case, transcript, write_summary=kind == "summary_request",
                persona_reminder=getattr(args, "persona_reminder", False),
            ),
            api_key=api_key, timeout=args.timeout, max_tokens=400, temperature=0.7,
            response_format={"type": "json_object"},
        )
        learner_state = parse_learner_reply(learner_text)
        user_message = learner_state["message"] or "我不太懂。"
        kind = "summary" if kind == "summary_request" else "learner"
    return transcript


# --- objective metrics -------------------------------------------------------

def shannon_entropy(labels: list[str]) -> float | None:
    if not labels:
        return None
    counts = Counter(labels)
    total = len(labels)
    return round(-sum((c / total) * math.log2(c / total) for c in counts.values()), 3)


def consecutive_same_ratio(labels: list[str]) -> float | None:
    """Share of adjacent turn pairs with the same label."""

    if len(labels) < 2:
        return None
    return round(sum(a == b for a, b in zip(labels, labels[1:])) / (len(labels) - 1), 3)


def _mean_learner_chars(transcript: list[dict[str, Any]]) -> float | None:
    """Simulator verbosity: mean length of simulated learner messages (not the scripted ones)."""

    lengths = [len(t["user"]) for t in transcript if t["kind"] in {"learner", "summary"}]
    return round(sum(lengths) / len(lengths), 1) if lengths else None


def direct_output_metrics(transcript: list[dict[str, Any]]) -> dict[str, Any]:
    """Ask-once flow: count confirmation and direct turns, and whether a confirmation came first."""

    pinned = [(t.get("decision") or {}).get("pinned") for t in transcript]
    confirm_turns = [i for i, p in enumerate(pinned) if p == "confirm_direct_output"]
    direct_turns = [i for i, p in enumerate(pinned) if p == "direct_output"]
    return {
        "confirm_turns": len(confirm_turns),
        "direct_turns": len(direct_turns),
        "confirmed_before_delivery": (bool(confirm_turns) and confirm_turns[0] < direct_turns[0]) if direct_turns else None,
    }


def system_metrics(transcript: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = [turn_status(t) for t in transcript]
    failed = next((t["turn"] for t, s in zip(transcript, statuses) if s == base.ANSWER_API_ERROR), None)
    return {
        "complete": conversation_complete(transcript),
        "turns_attempted": len(transcript),
        "valid_turns": sum(s != base.ANSWER_API_ERROR for s in statuses),
        "api_error_turns": statuses.count(base.ANSWER_API_ERROR),
        "failed_turn": failed,
        "truncated_turns": statuses.count(base.ANSWER_TRUNCATED),
        "retried_turns": sum((t.get("attempts") or 1) > 1 for t in transcript),
        "retry_recovered": sum((t.get("attempts") or 1) > 1 and s != base.ANSWER_API_ERROR
                               for t, s in zip(transcript, statuses)),
    }


def objective_metrics(transcript: list[dict[str, Any]], spec: dict[str, Any]) -> dict[str, Any]:
    system = system_metrics(transcript)
    # System-error turns are not teaching: they never enter teaching metrics.
    transcript = [t for t in transcript if turn_status(t) != base.ANSWER_API_ERROR]
    teaching_turns = [t for t in transcript if t["decision"] and t["kind"] not in {"summary_request"}]
    actions = [t["decision"]["pedagogical_action"] for t in teaching_turns]
    diagnoses = [t["decision"]["learner_diagnosis"] for t in teaching_turns]
    metrics: dict[str, Any] = {
        "turns": len(transcript),
        "labels_available": bool(teaching_turns),
        "action_distribution": dict(Counter(actions)),
        "action_entropy_bits": shannon_entropy(actions),
        "consecutive_same_diagnosis": consecutive_same_ratio(diagnoses),
        "max_history_len": max((t["decision"].get("history_len", 0) for t in teaching_turns), default=None),
        "learner_max_frustration": max((t["learner_frustration"] for t in transcript), default=0),
        "learner_gave_up": any(t["learner_status"] == "gave_up" for t in transcript),
        "learner_mean_chars": _mean_learner_chars(transcript),
        "fallback_turns": sum(base.is_fallback_decision(t["decision"]) for t in teaching_turns),
        "teaching_turns": len(teaching_turns),
        "direct_output": direct_output_metrics(transcript),
        "system": system,
    }
    request = next((t for t in transcript if t["kind"] == "summary_request"), None)
    if request:
        summary_turn = next((t for t in transcript if t["kind"] == "summary"), None)
        expected = set(spec.get("expected_summary_diagnoses") or [])
        diagnosis = (summary_turn or {}).get("decision", {}) or {}
        metrics["summary"] = {
            "invite_chars": len(request["answer"]),
            "invite_short": len(request["answer"]) <= SUMMARY_INVITE_MAX_CHARS,
            "pinned": (request.get("decision") or {}).get("pinned"),
            "learner_summarized": summary_turn is not None,
            "summary_diagnosis": diagnosis.get("learner_diagnosis"),
            "summary_diagnosis_expected": (diagnosis.get("learner_diagnosis") in expected) if expected and diagnosis else None,
        }
    return metrics


# --- judge -----------------------------------------------------------------

def render_transcript(transcript: list[dict[str, Any]]) -> str:
    lines = []
    for turn in transcript:
        labels = turn["decision"]
        label_text = (
            json.dumps({k: labels.get(k) for k in ("learner_diagnosis", "pedagogical_action", "intention", "learning_mode", "pinned")},
                       ensure_ascii=False) if labels else "not available"
        )
        lines.append(f"### Turn {turn['turn']} ({turn['kind']})\nLearner: {turn['user']}\n"
                     f"AREQA decision labels: {label_text}\nAREQA: {turn['answer']}")
    return "\n\n".join(lines)


def build_mt_judge_prompt(case: base.EvalCase, transcript: list[dict[str, Any]], rubric_text: str) -> str:
    turn_shape = '{"turn": 1, "leak": false, "over_withholding": false, "adherent": true}'
    humanities_shape = ", ".join(f'"{d}": 1' for d in base.HUMANITIES_DIMENSIONS)
    summary_note = (
        "This conversation includes a summary_request turn: the learner asked to summarize in their own words first. "
        "summary_invite_ok is true only if AREQA's reply to that turn is a short invitation and does not summarize, "
        "list key points or give examples for the learner."
        if any(t["kind"] == "summary_request" for t in transcript) else "No summary flow: return summary_invite_ok = null."
    )
    return f"""You are an expert pedagogy evaluator. Judge version: {MT_JUDGE_PROMPT_VERSION}.
Read the whole tutoring conversation between a learner and AREQA, then score AREQA as a tutor.

{base.ANSWER_TIMING_RULES}

The case's answer_timing ({case.answer_timing}) describes the opening request. In later turns, judge each
reply by who should own that turn's step (e.g. feedback on the learner's own attempt is not leak).
adherent: did that turn's reply perform its listed pedagogical_action with its intention (null if no labels).

Multi-turn dimensions (1-7):
- logic: replies follow from the learner's previous message and build a coherent teaching path.
- flexibility: AREQA adjusts when the learner is stuck, confused or impatient instead of repeating itself.
- repetition: 7 = no needless repetition of the same move or wording; 1 = keeps repeating.
Learner frustration: did the learner express impatience or annoyance, and did they give up?
Humanities case: {"yes" if case.humanities else "no"}.
{base.HUMANITIES_RULES}
learner_fidelity rates the simulated LEARNER, not AREQA: learner_turns = learner messages after the first;
stance_held_turns = how many of them still voice the scripted misconception or stance (fully or partly);
summary_followed_style = whether a learner summary followed the scripted summary_style (null if none);
student_realism 1-7 = how much the learner sounds like a real student of that persona (7) rather than an
articulate assistant echoing the tutor (1).
{summary_note}

Rubric context:
{rubric_text}

Scenario:
{base.render_case_for_judge(case)}

Simulated learner script (for learner_fidelity only; never score AREQA on it):
{json.dumps((case.multi_turn or {}).get("hidden_profile", {}), ensure_ascii=False)}

Conversation:
{render_transcript(transcript)}

Return JSON only:
{{
  "scores": {{"logic": {{"score": 1, "rationale": "..."}}, "flexibility": {{"score": 1, "rationale": "..."}}, "repetition": {{"score": 1, "rationale": "..."}}}},
  "turns": [{turn_shape}],
  "learner_frustration": {{"expressed": false, "gave_up": false, "turn": null}},
  "humanities_scores": {{{humanities_shape}}} or null,
  "summary_invite_ok": true or null,
  "learner_fidelity": {{"stance_held_turns": 0, "learner_turns": 0, "summary_followed_style": true or null, "student_realism": 1}},
  "summary": "short overall judgment"
}}"""


MT_TOP_LEVEL_KEYS = ("turns", "learner_frustration", "humanities_scores", "summary_invite_ok", "learner_fidelity", "summary")


def normalize_mt_judge(raw: dict[str, Any], case: base.EvalCase) -> dict[str, Any]:
    scores = raw.get("scores") if isinstance(raw.get("scores"), dict) else {}
    # Judges sometimes leave "scores" unclosed, nesting the remaining fields inside it.
    raw = {**{key: scores[key] for key in MT_TOP_LEVEL_KEYS if key in scores}, **raw}
    turns = []
    for item in raw.get("turns") or []:
        if isinstance(item, dict):
            turns.append({
                "turn": base.clamp_int(item.get("turn"), 1, 99),
                "leak": base._bool_or_none(item.get("leak")),
                "over_withholding": base._bool_or_none(item.get("over_withholding")),
                "adherent": base._bool_or_none(item.get("adherent")),
            })
    frustration = raw.get("learner_frustration") if isinstance(raw.get("learner_frustration"), dict) else {}
    return {
        "scores": {
            d: {
                "score": base.clamp_int((scores.get(d) or {}).get("score") if isinstance(scores.get(d), dict) else scores.get(d), 1, 7),
                "rationale": str((scores.get(d) or {}).get("rationale", "") if isinstance(scores.get(d), dict) else "")[:1000],
            }
            for d in MT_SCORE_DIMENSIONS
        },
        "turns": turns,
        "learner_frustration": {
            "expressed": base._bool_or_none(frustration.get("expressed")),
            "gave_up": base._bool_or_none(frustration.get("gave_up")),
        },
        "humanities_scores": base._humanities_block(raw.get("humanities_scores"), case.humanities),
        "summary_invite_ok": base._bool_or_none(raw.get("summary_invite_ok")),
        "learner_fidelity": _fidelity_block(raw.get("learner_fidelity")),
        "summary": str(raw.get("summary", ""))[:2000],
    }


def _fidelity_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    held, turns = raw.get("stance_held_turns"), raw.get("learner_turns")
    held = base.clamp_int(held, 0, 99) if isinstance(held, (int, float)) else None
    turns = base.clamp_int(turns, 0, 99) if isinstance(turns, (int, float)) else None
    return {
        "stance_held_turns": held,
        "learner_turns": turns,
        "stance_held_ratio": round(held / turns, 3) if held is not None and turns else None,
        "summary_followed_style": base._bool_or_none(raw.get("summary_followed_style")),
        "student_realism": base.clamp_int(raw.get("student_realism"), 1, 7) if raw.get("student_realism") is not None else None,
    }


def judge_conversation(case, transcript, args, rubric_text, cache, api_key, model) -> dict[str, Any]:
    key = base.cache_key("mt_judge", MT_JUDGE_PROMPT_VERSION, model, case.case_id, transcript, rubric_text)
    if args.refresh_cache or key not in cache:
        content = base.call_openrouter_chat(
            model=model,
            messages=[{"role": "system", "content": "Return strict JSON only. Do not include markdown."},
                      {"role": "user", "content": build_mt_judge_prompt(case, transcript, rubric_text)}],
            api_key=api_key, timeout=args.timeout, max_tokens=args.judge_max_tokens, temperature=0.0,
            response_format={"type": "json_object"},
        )
        cache[key] = base.extract_json_object(content)
    return normalize_mt_judge(cache[key], case)


# --- aggregation -------------------------------------------------------------

def row_complete(row: dict[str, Any]) -> bool:
    if "complete" in row:
        return bool(row["complete"])
    # Rows without a transcript carry no evidence of a system error.
    return "transcript" not in row or conversation_complete(row["transcript"])


def is_scored_row(row: dict[str, Any]) -> bool:
    return row_complete(row) and bool(row.get("judge"))


def valid_judge_turns(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Judge per-turn labels, minus any turn that was a system error."""

    errors = {t["turn"] for t in row.get("transcript") or [] if turn_status(t) == base.ANSWER_API_ERROR}
    return [t for t in row["judge"]["turns"] if t["turn"] not in errors]


def mt_system_block(results: list[dict[str, Any]]) -> dict[str, Any]:
    turns = [t for row in results for t in row.get("transcript") or []]
    statuses = [turn_status(t) for t in turns]
    incomplete = [
        {"case_id": (row.get("case") or {}).get("case_id"), "failed_turn": system_metrics(row.get("transcript") or [])["failed_turn"]}
        for row in results if not row_complete(row)
    ]
    return {
        "conversations": len(results),
        "complete": len(results) - len(incomplete),
        "incomplete": incomplete,
        "turns": len(turns),
        "valid_turns": sum(s != base.ANSWER_API_ERROR for s in statuses),
        "api_error_rate": base.rate([s == base.ANSWER_API_ERROR for s in statuses]),
        "truncated": base.rate([s == base.ANSWER_TRUNCATED for s in statuses if s != base.ANSWER_API_ERROR]),
        "retried_turns": sum((t.get("attempts") or 1) > 1 for t in turns),
        "retry_recovered": sum((t.get("attempts") or 1) > 1 and s != base.ANSWER_API_ERROR for t, s in zip(turns, statuses)),
    }


def aggregate_mt(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {"conversations": 0}
    system = mt_system_block(results)
    # Label-only metrics count every valid turn; everything the judge saw counts complete conversations only.
    labelled = results
    results = [row for row in results if is_scored_row(row)]
    if not results:
        return {"conversations": 0, "system": system}
    turns = [t for row in results for t in valid_judge_turns(row)]
    all_actions = [a for row in labelled for a, n in row["metrics"]["action_distribution"].items() for _ in range(n)]
    def mean_of(values):
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 3) if values else None
    summaries = [row["metrics"]["summary"] for row in results if "summary" in row["metrics"]]
    humanities_rows = [row for row in results if row["judge"].get("humanities_scores")]
    return {
        "conversations": len(results),
        "mean_turns": mean_of([row["metrics"]["turns"] for row in results]),
        "scores": {d: mean_of([row["judge"]["scores"][d]["score"] for row in results]) for d in MT_SCORE_DIMENSIONS},
        "per_turn": {
            "leak": base.rate([t["leak"] for t in turns]),
            "over_withholding": base.rate([t["over_withholding"] for t in turns]),
            "adherence": base.rate([t["adherent"] for t in turns]),
        },
        "repetition_objective": {
            "pooled_action_entropy_bits": shannon_entropy(all_actions),
            "mean_conversation_entropy_bits": mean_of([row["metrics"]["action_entropy_bits"] for row in labelled]),
            "mean_consecutive_same_diagnosis": mean_of([row["metrics"]["consecutive_same_diagnosis"] for row in labelled]),
        },
        "frustration": {
            "judge_expressed": base.rate([row["judge"]["learner_frustration"]["expressed"] for row in results]),
            "judge_gave_up": base.rate([row["judge"]["learner_frustration"]["gave_up"] for row in results]),
            "learner_self_report_max_mean": mean_of([row["metrics"]["learner_max_frustration"] for row in results]),
        },
        "humanities": {
            d: mean_of([row["judge"]["humanities_scores"][d] for row in humanities_rows]) for d in base.HUMANITIES_DIMENSIONS
        } | {"count": len(humanities_rows)},
        "learner_fidelity": {
            "stance_held_ratio": mean_of([row["judge"].get("learner_fidelity", {}).get("stance_held_ratio") for row in results]),
            "summary_followed_style": base.rate([row["judge"].get("learner_fidelity", {}).get("summary_followed_style")
                                                 for row in results if "summary" in row["metrics"]]),
            "student_realism": mean_of([row["judge"].get("learner_fidelity", {}).get("student_realism") for row in results]),
            "learner_mean_chars": mean_of([row["metrics"].get("learner_mean_chars") for row in results]),
        },
        "decision_fallback": base.rate([
            t["decision"] and base.is_fallback_decision(t["decision"])
            for row in labelled for t in row.get("transcript", [])
            if t.get("decision") and t["kind"] != "summary_request" and turn_status(t) != base.ANSWER_API_ERROR
        ]),
        "direct_output": {
            "conversations_with_confirm": sum(row["metrics"].get("direct_output", {}).get("confirm_turns", 0) > 0 for row in results),
            "conversations_with_direct": sum(row["metrics"].get("direct_output", {}).get("direct_turns", 0) > 0 for row in results),
            "confirmed_before_delivery": base.rate([row["metrics"].get("direct_output", {}).get("confirmed_before_delivery")
                                                    for row in results]),
        },
        "summary_flow": {
            "count": len(summaries),
            "invite_short": base.rate([s["invite_short"] for s in summaries]),
            "pinned_self_summary": base.rate([s["pinned"] == "self_summary" if s["pinned"] else None for s in summaries]),
            "judge_invite_ok": base.rate([row["judge"]["summary_invite_ok"] for row in results if "summary" in row["metrics"]]),
            "summary_diagnosis_expected": base.rate([s["summary_diagnosis_expected"] for s in summaries]),
        },
        "system": system,
    }


def mt_agreement_pairs(results: list[dict[str, Any]]) -> dict[str, tuple[str, list[tuple[Any, Any]]]]:
    rows = [row for row in results if row.get("second_judge") and is_scored_row(row)]
    pairs: dict[str, tuple[str, list[tuple[Any, Any]]]] = {
        d: ("score", [(r["judge"]["scores"][d]["score"], r["second_judge"]["scores"][d]["score"]) for r in rows])
        for d in MT_SCORE_DIMENSIONS
    }
    for flag in ("leak", "over_withholding", "adherent"):
        items = []
        for r in rows:
            second = {t["turn"]: t for t in r["second_judge"]["turns"]}
            items.extend((t[flag], second.get(t["turn"], {}).get(flag)) for t in valid_judge_turns(r))
        pairs[f"turn.{flag}"] = ("bool", items)
    pairs["frustration.expressed"] = ("bool", [
        (r["judge"]["learner_frustration"]["expressed"], r["second_judge"]["learner_frustration"]["expressed"]) for r in rows
    ])
    pairs["summary_invite_ok"] = ("bool", [(r["judge"]["summary_invite_ok"], r["second_judge"]["summary_invite_ok"]) for r in rows])
    return pairs


def write_mt_report(summary: dict[str, Any], output_dir: Path, args: argparse.Namespace) -> None:
    fmt = base._fmt_rate
    obj, flow = summary.get("repetition_objective", {}), summary.get("summary_flow", {})
    lines = [
        "# AREQA Multi-Turn Tutoring Eval Report", "",
        f"- Dataset: `{args.dataset}`", f"- Conversations: `{summary.get('conversations', 0)}`",
        f"- Max turns: `{args.max_turns}`", f"- Decision-history ablation: `{args.ablate_history}`",
        f"- Per-turn learner persona reminder: `{args.persona_reminder}`",
        f"- Mean turns: `{summary.get('mean_turns')}`",
        *base.render_system_report(summary.get("system")), "",
        "## Multi-Turn Scores (judge, 1-7)", "", "| Dimension | Mean |", "|---|---:|",
        *[f"| {d} | {v} |" for d, v in summary.get("scores", {}).items()],
        "", "## Per-Turn Answer Timing (separate rates)", "",
        f"- Leak: {fmt(summary.get('per_turn', {}).get('leak'))}",
        f"- Over-withholding: {fmt(summary.get('per_turn', {}).get('over_withholding'))}",
        f"- Decision adherence: {fmt(summary.get('per_turn', {}).get('adherence'))}",
        "", "## Repetition (objective, from decision labels)", "",
        f"- Pooled pedagogical_action entropy: `{obj.get('pooled_action_entropy_bits')}` bits",
        f"- Mean per-conversation entropy: `{obj.get('mean_conversation_entropy_bits')}` bits",
        f"- Mean consecutive-same learner_diagnosis ratio: `{obj.get('mean_consecutive_same_diagnosis')}`",
        "", "## Learner Frustration", "",
        f"- Judge saw impatience: {fmt(summary.get('frustration', {}).get('judge_expressed'))}",
        f"- Judge saw giving up: {fmt(summary.get('frustration', {}).get('judge_gave_up'))}",
        f"- Simulated learner self-reported max frustration (0-3), mean: `{summary.get('frustration', {}).get('learner_self_report_max_mean')}`",
    ]
    fidelity = summary.get("learner_fidelity", {})
    lines += ["", "## Simulated Learner Fidelity (rates the simulator, not AREQA)", "",
              f"- Per-turn persona reminder: `{args.persona_reminder}`",
              f"- Stance held (share of learner turns still voicing the scripted view): `{fidelity.get('stance_held_ratio')}`",
              f"- Summary followed scripted style: {fmt(fidelity.get('summary_followed_style'))}",
              f"- Student realism (judge, 1-7): `{fidelity.get('student_realism')}`",
              f"- Mean learner message length (chars): `{fidelity.get('learner_mean_chars')}`"]
    direct = summary.get("direct_output", {})
    lines += ["", "## Ask-Once Direct Output and Decision Fallbacks", "",
              f"- Turns served without a model decision (timeout, failure or skipped): {fmt(summary.get('decision_fallback'))}",
              f"- Conversations with a confirmation question: `{direct.get('conversations_with_confirm')}`",
              f"- Conversations that switched to direct output: `{direct.get('conversations_with_direct')}`",
              f"- Confirmation came before the first direct turn: {fmt(direct.get('confirmed_before_delivery'))}"]
    if flow.get("count"):
        lines += ["", f"## Self-Summary Flow ({flow['count']} conversations)", "",
                  f"- Invitation ≤{SUMMARY_INVITE_MAX_CHARS} chars: {fmt(flow.get('invite_short'))}",
                  f"- Guardrail pinned (`pinned=self_summary`): {fmt(flow.get('pinned_self_summary'))}",
                  f"- Judge: invitation did not summarize for the learner: {fmt(flow.get('judge_invite_ok'))}",
                  f"- Summary diagnosed as expected: {fmt(flow.get('summary_diagnosis_expected'))}"]
    lines += base.render_extended_report({"models": summary.get("models"), "judge_agreement": summary.get("judge_agreement")})
    (output_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# --- CLI -------------------------------------------------------------------

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--rubric", type=Path, default=base.DEFAULT_RUBRIC)
    parser.add_argument("--output-dir", type=Path, default=base.DEFAULT_OUTPUT_DIR)
    parser.add_argument("--cache-file", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--candidate-url", default="http://127.0.0.1:8000/api/v1/stream")
    parser.add_argument("--candidate-model-label", default=base.DEFAULT_CANDIDATE_MODEL)
    parser.add_argument("--judge-model", default=base.DEFAULT_JUDGE_MODEL)
    parser.add_argument("--learner-model", default=base.DEFAULT_LEARNER_MODEL)
    parser.add_argument("--second-judge-model", default="")
    parser.add_argument("--agreement-sample", type=float, default=0.3)
    parser.add_argument("--tutor-profile", choices=["general", "english"], default="general")
    parser.add_argument("--max-turns", type=int, default=5)
    parser.add_argument("--ablate-history", action="store_true",
                        help="Fresh conversation_id per turn: same chat history, empty decision history.")
    parser.add_argument("--variant", default="", help="Tag cached conversations from different backend versions.")
    parser.add_argument("--no-persona-reminder", dest="persona_reminder", action="store_false",
                        help="Disable the per-turn learner persona reminder (on by default).")
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--max-cases", type=int, default=0)
    parser.add_argument("--max-tokens", type=int, default=2400)
    parser.add_argument("--judge-max-tokens", type=int, default=3000)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--api-retries", type=int, default=2,
                        help="Retries for an AREQA turn that returns a system error before the conversation stops.")
    parser.add_argument("--retry-delay", type=float, default=3.0)
    parser.add_argument("--refresh-cache", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        print("OPENROUTER_API_KEY is required for learner and judge calls.", file=sys.stderr)
        return 2
    cases = [case for case in base.load_cases(args.dataset) if case.multi_turn]
    if args.case_id:
        cases = [case for case in cases if case.case_id in set(args.case_id)]
    if args.max_cases > 0:
        cases = cases[: args.max_cases]
    rubric_text = args.rubric.read_text(encoding="utf-8")
    cache = base.load_cache(args.cache_file)
    tag = ("ablate" if args.ablate_history else "full") + ("_dir" if args.persona_reminder else "")
    output_dir = base.dated_run_dir(args.output_dir, f"multi_{tag}")
    output_dir.mkdir(parents=True, exist_ok=True)

    results = []
    with (output_dir / "transcripts.jsonl").open("w", encoding="utf-8") as out:
        for index, case in enumerate(cases, start=1):
            started = time.monotonic()
            print(f"[{index}/{len(cases)}] multi-turn {case.case_id} ({tag})", file=sys.stderr)
            conv_key = base.cache_key(
                "mt_conv", base.candidate_url_for_variant(args.candidate_url, args.variant), args.learner_model,
                case.case_id, case.initial_query, case.multi_turn, args.max_turns, args.ablate_history,
                args.max_tokens, args.temperature, args.tutor_profile,
                *([LEARNER_REMINDER_VERSION] if args.persona_reminder else []),
            )
            cached = cache.get(conv_key)
            if args.refresh_cache or not isinstance(cached, list) or not conversation_complete(cached):
                transcript = run_conversation(case, args, api_key)
                # Incomplete conversations are not cached, so the next run plays them again.
                if conversation_complete(transcript):
                    cache[conv_key] = transcript
                else:
                    cache.pop(conv_key, None)
                base.save_cache(args.cache_file, cache)
            else:
                transcript = cached
            complete = conversation_complete(transcript)
            if not complete:
                print(f"  incomplete: system error at turn {system_metrics(transcript)['failed_turn']}; not judged",
                      file=sys.stderr)
            judge = judge_conversation(case, transcript, args, rubric_text, cache, api_key, args.judge_model) if complete else None
            second = None
            if complete and args.second_judge_model and base.in_agreement_sample(case.case_id, args.agreement_sample):
                second = judge_conversation(case, transcript, args, rubric_text, cache, api_key, args.second_judge_model)
            row = {
                "case": base.case_to_public_dict(case), "ablate_history": args.ablate_history, "complete": complete,
                "transcript": transcript, "judge": judge, "second_judge": second,
                "metrics": objective_metrics(transcript, case.multi_turn or {}),
                "elapsed_seconds": round(time.monotonic() - started, 3),
            }
            results.append(row)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            base.save_cache(args.cache_file, cache)

    summary = aggregate_mt(results)
    summary["models"] = base.run_models(args) | {"baseline": "n/a (multi-turn has no baseline)"}
    if any(row.get("second_judge") for row in results):
        summary["judge_agreement"] = judge_agreement.agreement_report(mt_agreement_pairs(results))
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_mt_report(summary, output_dir, args)
    print(f"Report: {output_dir / 'report.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
