#!/usr/bin/env python3
"""Compare the current PDF path with PDF圖文精讀 on figure-only and text-only questions.

Variants:
- ``baseline``: the current native path. The original PDF goes to the main
  model as an OpenRouter ``file`` part, as production does for stored PDFs.
- ``deep_read``: PDF圖文精讀. ``run_deep_read`` reads every page as an image,
  then the same main model answers with the notes as reference data.

Answers are cached per variant (``?variant=`` in the key) in
``eval/outputs/`` (git-ignored, because answers quote course material).
Scores use exact match, since figure values are numbers or code names that a
judge model could wrongly accept as "close enough".

Run from the repository root (never source .env; keys are read with python-dotenv):
    PYTHONPATH=backend backend/.venv/bin/python eval/visual_pdf_read_eval.py --pdf temp/test_pdf.pdf
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from eval.llm_judge_eval import cache_key, exact_match_score, load_cache, save_cache, states_distractor  # noqa: E402

DATASET = ROOT / "eval" / "datasets" / "visual_pdf_read_cases.jsonl"
CACHE = ROOT / "eval" / "outputs" / "visual_pdf_read_cache.json"
VARIANTS = ("baseline", "deep_read")
REQUIRED_FIELDS = ("case_id", "type", "page", "question", "expected", "distractors")
ANSWER_SYSTEM = "You are AREQA, a tutor. Answer the learner's question about the attached PDF concisely in Traditional Chinese."


def load_visual_cases(path: Path = DATASET) -> list[dict[str, Any]]:
    """Load and validate the dataset rows."""
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        missing = [field for field in REQUIRED_FIELDS if field not in row]
        if missing:
            raise ValueError(f"line {number}: missing {missing}")
        if row["type"] not in ("figure_only", "text_only"):
            raise ValueError(f"line {number}: unknown type {row['type']}")
        cases.append(row)
    return cases


def variant_cache_key(variant: str, model: str, case: dict[str, Any], pdf_sha: str) -> str:
    """Cache key tagged with ``?variant=`` so the two paths never share answers."""
    return cache_key("visual_pdf_read", f"answer?variant={variant}", model, case["case_id"], case["question"], pdf_sha)


async def _answer_baseline(client: Any, model: str, pdf: bytes, question: str) -> dict[str, Any]:
    started = time.monotonic()
    response = await client.chat.completions.create(model=model, max_tokens=1500, messages=[
        {"role": "system", "content": ANSWER_SYSTEM},
        {"role": "user", "content": [
            {"type": "file", "file": {"filename": "deck.pdf",
                                      "file_data": "data:application/pdf;base64," + base64.b64encode(pdf).decode()}},
            {"type": "text", "text": question},
        ]},
    ], extra_body={"reasoning": {"max_tokens": 512}})
    usage = response.usage
    return {"answer": response.choices[0].message.content or "", "elapsed_ms": int((time.monotonic() - started) * 1000),
            "prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens, "coverage": None}


async def _answer_deep_read(client: Any, model: str, pdf: bytes, question: str) -> dict[str, Any]:
    from services.orchestration.deep_read import DeepReadSource, build_deep_read_instruction, run_deep_read

    started = time.monotonic()
    settings = SimpleNamespace(document_deep_read_model=model, document_deep_read_budget_seconds=120.0,
                               document_deep_read_max_steps=4, document_deep_read_max_images=6,
                               document_deep_read_max_pages=80)
    run = await run_deep_read(client, conversation_id="eval", last_user_msg=question,
                              source=DeepReadSource("deck.pdf", pdf), settings=settings)
    if run is None:
        return {"answer": "", "elapsed_ms": int((time.monotonic() - started) * 1000), "prompt_tokens": 0,
                "completion_tokens": 0, "coverage": None, "fallback": True}
    response = await client.chat.completions.create(model=model, max_tokens=1500, messages=[
        {"role": "system", "content": ANSWER_SYSTEM + "\n\n" + build_deep_read_instruction(run.outcome, pdf_count=1)},
        {"role": "user", "content": question},
    ], extra_body={"reasoning": {"max_tokens": 512}})
    usage = response.usage
    outcome = run.outcome
    return {
        "answer": response.choices[0].message.content or "",
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "prompt_tokens": outcome.prompt_tokens + usage.prompt_tokens,
        "completion_tokens": outcome.completion_tokens + usage.completion_tokens,
        "coverage": {"pages": outcome.page_count, "as_image": len(outcome.pages_as_image),
                     "text_only": len(outcome.pages_text_only), "unread": len(outcome.pages_unread)},
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Per variant and question type: accuracy, distractor rate, latency p50/p90, tokens."""
    summary: dict[str, Any] = {}
    for variant in VARIANTS:
        rows = [r for r in results if r["variant"] == variant]
        if not rows:
            continue
        latencies = sorted(r["elapsed_ms"] for r in rows)
        entry: dict[str, Any] = {
            "cases": len(rows),
            "p50_ms": int(statistics.median(latencies)),
            "p90_ms": latencies[min(len(latencies) - 1, int(round(0.9 * (len(latencies) - 1))))],
            "mean_prompt_tokens": int(statistics.mean(r["prompt_tokens"] for r in rows)),
            "mean_completion_tokens": int(statistics.mean(r["completion_tokens"] for r in rows)),
        }
        for kind in ("figure_only", "text_only"):
            typed = [r for r in rows if r["type"] == kind]
            if typed:
                entry[f"{kind}_accuracy"] = round(sum(r["correct"] for r in typed) / len(typed), 3)
                entry[f"{kind}_distractor_rate"] = round(sum(r["distractor"] for r in typed) / len(typed), 3)
        coverage = [r["coverage"] for r in rows if r.get("coverage")]
        if coverage:
            entry["min_pages_as_image_ratio"] = round(min(c["as_image"] / c["pages"] for c in coverage), 3)
        summary[variant] = entry
    return summary


async def run_eval(args: argparse.Namespace) -> dict[str, Any]:
    from dotenv import dotenv_values
    from openai import AsyncOpenAI

    key = dotenv_values(ROOT / ".env").get("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY missing in .env")
    pdf = args.pdf.read_bytes()
    pdf_sha = hashlib.sha256(pdf).hexdigest()
    cases = load_visual_cases(args.dataset)
    if args.case_id:
        cases = [case for case in cases if case["case_id"] in set(args.case_id)]
    cache = load_cache(args.cache_file)
    results, hits = [], 0
    async with AsyncOpenAI(api_key=key, base_url="https://openrouter.ai/api/v1", max_retries=1, timeout=180) as client:
        for variant in args.variant or list(VARIANTS):
            for case in cases:
                key_ = variant_cache_key(variant, args.model, case, pdf_sha)
                if key_ in cache and not args.refresh_cache:
                    hits += 1
                else:
                    runner = _answer_deep_read if variant == "deep_read" else _answer_baseline
                    cache[key_] = await runner(client, args.model, pdf, case["question"])
                    save_cache(args.cache_file, cache)
                record = cache[key_]
                results.append({
                    "variant": variant, "case_id": case["case_id"], "type": case["type"],
                    "correct": exact_match_score(record["answer"], case["expected"]),
                    "distractor": states_distractor(record["answer"], case["expected"], case["distractors"]),
                    **{k: record[k] for k in ("elapsed_ms", "prompt_tokens", "completion_tokens", "coverage")},
                })
                print(f"{variant:9} {case['case_id']:18} correct={results[-1]['correct']} "
                      f"elapsed_ms={record['elapsed_ms']}", flush=True)
    summary = {"cache_hits": hits, "variants": summarize(results), "cases": results}
    out = args.cache_file.parent / "visual_pdf_read_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary["variants"], ensure_ascii=False, indent=2))
    print(f"cache_hits={hits} summary={out}")
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--cache-file", type=Path, default=CACHE)
    parser.add_argument("--model", default="google/gemini-3.8-flash")
    parser.add_argument("--variant", action="append", choices=VARIANTS, default=[])
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--refresh-cache", action="store_true")
    return parser.parse_args(argv)


if __name__ == "__main__":
    asyncio.run(run_eval(parse_args()))
