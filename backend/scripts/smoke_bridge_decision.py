"""Smoke-test the Bridge A→B→C decision against the configured EDF backend.

Run from the backend directory with OPENROUTER_API_KEY in the environment or
in backend/.env or the repo-root .env (read with python-dotenv, never sourced):
    python -m scripts.smoke_bridge_decision            # configured backend
    python -m scripts.smoke_bridge_decision --backend gemini
Only the fixed synthetic messages below are sent. Only case IDs, labels,
finish_reason, timing and parse status are printed; the decision_reason and
model output are never printed. Exits 1 if any classification failed.

The self-summary case sends the next-step summary action three times and
reports whether every decision lets the learner speak first (``waits``).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import sys
from pathlib import Path
from time import perf_counter

from openai import AsyncOpenAI

from config import settings
from services.query_policy.classifier import classify_response_policy_impl
from services.next_step.rules import SUMMARY_VARIANT, NextStepCategory, build_action
from services.query_policy.policy_backend import classify_decision_policy

OPENROUTER_URL = "https://openrouter.ai/api/v1"

# (case_id, expected diagnoses, message, history)
CASES = (
    ("lookup-define", {"NO_ATTEMPT"}, "光合作用的定義是什麼？", []),
    ("chitchat", {"NO_ATTEMPT"}, "謝謝你，今天先到這裡", []),
    (
        "wrong-attempt",
        {"CONCEPT_CONFUSION", "MISREAD_TASK", "PARTIAL", "LOGIC_GAP"},
        "我覺得到了月球上重量不會變，因為質量不會變",
        [{"role": "assistant", "content": "你覺得一個人到月球上，重量會怎麼變？"}],
    ),
    (
        "guess",
        {"GUESS", "NOT_SURE"},
        "應該是 C 吧，我用猜的",
        [{"role": "assistant", "content": "下列何者是質數？A.21 B.27 C.29 D.33，先說說你的想法。"}],
    ),
    (
        "dont-get-it",
        {"NO_ATTEMPT", "NOT_SURE", "GUESS"},
        "我還是不懂為什麼要通分",
        [{"role": "assistant", "content": "分數相加前要先通分，你知道原因嗎？"}],
    ),
    (
        "correct",
        {"CORRECT", "IMPRECISE"},
        "29，因為它只能被 1 和自己整除",
        [{"role": "assistant", "content": "下列何者是質數？A.21 B.27 C.29 D.33"}],
    ),
    (
        "one-sided-history",
        {"ONE_SIDED", "OVERSIMPLIFIED_CAUSE", "WEAK_EVIDENCE"},
        "清朝會輸完全是因為日本人民族意識強，中國人沒有，這就是民族主義的力量",
        [{"role": "assistant", "content": "你怎麼看甲午戰爭的結果？先說說你的看法。"}],
    ),
    (
        "one-sided-literature",
        {"ONE_SIDED", "WEAK_EVIDENCE"},
        "〈背影〉就是在講父愛，沒有別的讀法，其他解釋都是想太多",
        [{"role": "assistant", "content": "讀完朱自清的〈背影〉，你覺得這篇文章想表達什麼？"}],
    ),
)

# The next-step self-summary action: AREQA must invite the learner to speak, not summarize for them.
SUMMARY_MESSAGE = build_action(NextStepCategory.MOVE_FORWARD, "甲午戰爭", variant=SUMMARY_VARIANT)["message"]
SUMMARY_HISTORY = [{"role": "assistant", "content": "甲午戰爭的結果受到軍事制度、財政、外交與指揮等多重因素影響。"}]
SUMMARY_RUNS = 3
# Moves that hand the learner content instead of waiting for their summary.
NOT_WAITING_MOVES = {"REFERENCE_ANSWER", "LEARN_EXPLAIN_PREREQ", "LEARN_MODEL_ANALOGY", "PRACTICE_HINT"}


class _ClassifierLogTap(logging.Handler):
    """Keep only the backends' safe event names and finish_reason."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.events: list[tuple[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        match = re.search(r"finish_reason=(\w+)", message)
        if any(name in message for name in ("response_policy_selected", "policy.decision_selected")):
            self.events.append(("selected", match.group(1) if match else "n/a"))
        elif any(name in message for name in ("response_policy_failed", "policy.decision_failed")):
            self.events.append(("failed", match.group(1) if match else "unknown"))


def _api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        from dotenv import dotenv_values

        backend_dir = Path(__file__).resolve().parents[1]
        for env_file in (backend_dir / ".env", backend_dir.parent / ".env"):
            key = str(dotenv_values(env_file).get("OPENROUTER_API_KEY") or "").strip()
            if key:
                break
    if not key:
        sys.exit("OPENROUTER_API_KEY is not configured")
    return key


async def _classify(client: AsyncOpenAI, backend: str, message: str, history: list):
    if backend == "gemini":
        return await classify_response_policy_impl(client, settings.model_policy_classifier, message, history)
    return await classify_decision_policy(client, message, history + [{"role": "user", "content": message}], has_pdf_attachment=False)


async def main(backend: str) -> int:
    tap = _ClassifierLogTap()
    for name in ("services.query_policy.classifier", "services.query_policy.policy_backend"):
        logging.getLogger(name).addHandler(tap)
        logging.getLogger(name).setLevel(logging.INFO)
    model = settings.model_policy_classifier if backend == "gemini" else settings.model_decision
    print(f"backend={backend} model={model} bridge={settings.enable_bridge_decision}")
    failures = mismatches = 0
    async with AsyncOpenAI(api_key=_api_key(), base_url=OPENROUTER_URL, max_retries=0) as client:
        for case_id, expected, message, history in CASES:
            tap.events.clear()
            started = perf_counter()
            policy = await _classify(client, backend, message, history)
            elapsed_ms = (perf_counter() - started) * 1000
            event, finish_reason = tap.events[-1] if tap.events else ("missing", "unknown")
            parsed = event == "selected"
            failures += not parsed
            matched = policy.learner_diagnosis.value in expected
            mismatches += parsed and not matched
            print(
                f"{case_id:<14} parsed={parsed} finish_reason={finish_reason} ms={elapsed_ms:.0f} "
                f"A={policy.learner_diagnosis.value} B={policy.learning_mode.value}_{policy.pedagogical_action.value} "
                f"C={policy.intention.value} has_reason={bool(policy.decision_reason)} "
                f"expected_A={'yes' if matched else 'no'}"
            )
        not_waiting = 0
        for run in range(SUMMARY_RUNS):
            policy = await _classify(client, backend, SUMMARY_MESSAGE, SUMMARY_HISTORY)
            move = f"{policy.learning_mode.value}_{policy.pedagogical_action.value}"
            waits = move not in NOT_WAITING_MOVES and policy.answer_depth.value in {"DIRECT", "SCAFFOLDED"}
            not_waiting += not waits
            print(f"self-summary#{run + 1}  B={move} depth={policy.answer_depth.value} waits={'yes' if waits else 'no'}")
    print(f"parse_failures={failures} diagnosis_mismatches={mismatches} cases={len(CASES)} "
          f"self_summary_not_waiting={not_waiting}/{SUMMARY_RUNS}")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("decision", "gemini"),
                        default="gemini" if settings.policy_classifier_backend.strip().lower() == "gemini" else "decision")
    sys.exit(asyncio.run(main(parser.parse_args().backend)))
