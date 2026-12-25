#!/usr/bin/env python3
"""Recompute eval summaries from saved outputs with the system-error rules, without any API call.

API-error turns are dropped from teaching metrics, conversations that hit one are treated as
incomplete (no conversation-level scores), and truncated replies stay scored but are counted.
Writes ``summary_rescored.json`` next to each run and prints what would need a new API run.

Usage: python eval/rescore_outputs.py eval/outputs/2026-12-21/193810_multi_full_dir [...]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import judge_agreement  # noqa: E402
import llm_judge_eval as base  # noqa: E402
import multi_turn_eval as mt  # noqa: E402


def _load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _models(run_dir: Path) -> dict[str, Any] | None:
    summary = run_dir / "summary.json"
    if summary.exists():
        return json.loads(summary.read_text(encoding="utf-8")).get("models")
    return None


def rescore_multi(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    for row in rows:
        # Old rows lack statuses; recompute every metric from the transcript text.
        row["metrics"] = mt.objective_metrics(row["transcript"], (row.get("case") or {}).get("multi_turn") or {})
        row["complete"] = mt.conversation_complete(row["transcript"])
    summary = mt.aggregate_mt(rows)
    if any(row.get("second_judge") for row in rows if mt.is_scored_row(row)):
        summary["judge_agreement"] = judge_agreement.agreement_report(mt.mt_agreement_pairs(rows))
    needs = [
        {"case_id": row["case"]["case_id"], "failed_turn": row["metrics"]["system"]["failed_turn"],
         "action": "rerun_conversation",
         "reason": "system error mid-conversation; later learner turns answered the error, so re-judging is not enough"}
        for row in rows if not row["complete"]
    ]
    return summary, needs


def rescore_single(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    summary = base.aggregate_results(rows)
    scored = [row for row in rows if base.is_scored_row(row)]
    if any(row.get("second_judge") for row in scored):
        summary["judge_agreement"] = judge_agreement.agreement_report(judge_agreement.single_turn_pairs(
            scored, base.SINGLE_RUBRIC_DIMENSIONS, base.HUMANITIES_DIMENSIONS, base.PAIRWISE_DIMENSIONS,
        ))
    needs = [
        {"case_id": row["case"]["case_id"], "action": "rerun_case", "reason": "AREQA reply was a system error"}
        for row in rows if base.row_answer_status(row) == base.ANSWER_API_ERROR
    ]
    return summary, needs


def rescore_run(run_dir: Path) -> dict[str, Any]:
    if (run_dir / "transcripts.jsonl").exists():
        kind, (summary, needs) = "multi", rescore_multi(_load_rows(run_dir / "transcripts.jsonl"))
    elif (run_dir / "raw_results.jsonl").exists():
        kind, (summary, needs) = "single", rescore_single(_load_rows(run_dir / "raw_results.jsonl"))
    else:
        raise FileNotFoundError(f"{run_dir} has no transcripts.jsonl or raw_results.jsonl")
    models = _models(run_dir)
    if models:
        summary["models"] = models
    summary["rescore"] = {"kind": kind, "rules": "system-errors-v1", "needs_api_run": needs}
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("run_dirs", nargs="+", type=Path)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    for run_dir in args.run_dirs:
        summary = rescore_run(run_dir)
        (run_dir / "summary_rescored.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        system = summary.get("system", {})
        print(f"{run_dir.name}: system={json.dumps({k: v for k, v in system.items() if not isinstance(v, dict)}, ensure_ascii=False)}")
        for item in summary["rescore"]["needs_api_run"]:
            print(f"  needs API run: {json.dumps(item, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
