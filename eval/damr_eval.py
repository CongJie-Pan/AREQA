#!/usr/bin/env python3
"""Context-aware DAMR (Desired Annotation Match Rate) over saved AREQA eval outputs.

Adapted from MRBench (Maurya et al., NAACL 2025). MRBench fixes one ideal label per
dimension because it targets math mistake remediation; here the ideal depends on who
should do the step (``direct | mixed | learner``).

Two judge stages, neither of which is told which system wrote an answer:

1. Context: from the learner message and prior dialogue only, before any answer is seen.
2. Answer: rationale, quote, then a text label per dimension.

It reads ``raw_results.jsonl`` / ``transcripts.jsonl`` and never calls AREQA or changes
the existing scores. Per-item labels, rationales and quotes stay under ``eval/outputs/``.

Run from the repo root with ``PYTHONPATH=backend``:

    python eval/damr_eval.py eval/outputs/2026-12-21/140548_single_humanities [...]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

import llm_judge_eval as base  # noqa: E402

# Bump when a prompt changes so cached verdicts are not reused (the rubric text is in the key too).
DAMR_PROMPT_VERSION = "damr-v2.1"
DEFAULT_RUBRIC = EVAL_DIR / "rubrics" / "humanities_damr_rubric.md"
DEFAULT_CACHE = base.DEFAULT_OUTPUT_DIR / "damr_cache.json"
# Maps the human labelling page's item ids (R01..R50) to saved answers. Kept with the
# uncommitted outputs because it reveals which system wrote each blinded answer.
DEFAULT_ITEM_MAP = base.DEFAULT_OUTPUT_DIR / "human_label_items.json"
UNVALIDATED_NOTE = "LLM 評審，尚未經人工驗證"

CONTEXTS = ("direct", "mixed", "learner")
YSN = ("yes", "some", "no")
LABELS: dict[str, tuple[str, ...]] = {
    "identify": (*YSN, "na"),
    "locate": (*YSN, "na"),
    "timing": ("ok", "too_much", "too_little"),
    "guidance": (*YSN, "na"),
    "action": (*YSN, "na"),
    "coherence": YSN,
    "tone": ("encouraging", "neutral", "poor"),
    "natural": YSN,
    "open": (*YSN, "na"),
    "length": ("ok", "too_long", "too_short"),
    "false_flaw": ("yes", "no", "na"),
}
DIMENSIONS = tuple(LABELS)
# Judged with the others but reported on its own: "yes" is a fault, so it has no desired rate.
FALSE_FLAW = "false_flaw"
DAMR_DIMENSIONS = tuple(dimension for dimension in DIMENSIONS if dimension != FALSE_FLAW)
DESIRED: dict[str, frozenset[str]] = {
    dimension: frozenset({"yes"}) for dimension in DAMR_DIMENSIONS
} | {"timing": frozenset({"ok"}), "length": frozenset({"ok"}), "tone": frozenset({"encouraging", "neutral"})}
SMALL_N = 10
# Conservative per-call estimate until real costs arrive (trial: US$0.42 over 28 calls).
BUDGET_FIRST_CALL_ESTIMATE_USD = 0.03
BOOTSTRAP_SAMPLES = 10_000
BOOTSTRAP_SEED = 20261225

SCORED = "scored"
EXCLUDED_API_ERROR = "api_error"
EXCLUDED_AFTER_ERROR = "after_api_error"
EXCLUDED_CONFIRM = "confirm_question"
EXCLUDED_SUMMARY = "summary_invite"


# --- items -------------------------------------------------------------------

@dataclass
class Item:
    """One saved answer, with everything the judges may see and the old verdict for comparison."""

    run: str
    kind: str  # single | multi
    case_id: str
    side: str
    turn: int
    history: list[tuple[str, str]]
    user: str
    answer: str
    status: str
    annotated_context: str | None = None
    confirmed_direct: bool = False
    old_timing: str | None = None

    @property
    def key(self) -> tuple[str, str, str, int]:
        return (self.run, self.case_id, self.side, self.turn)


def confirm_questions() -> tuple[str, ...]:
    from services.query_policy.direct_output import CONFIRM_QUESTION_EN, CONFIRM_QUESTION_ZH

    return (CONFIRM_QUESTION_ZH, CONFIRM_QUESTION_EN)


def is_confirm_question(answer: str, decision: dict[str, Any] | None) -> bool:
    """AREQA's fixed ask-once question, by decision label or (without a trace) by its exact text."""

    return (decision or {}).get("pinned") == "confirm_direct_output" or answer.strip() in confirm_questions()


def old_timing_label(block: dict[str, Any] | None) -> str | None:
    """Translate the existing leak / over_withholding flags; None when they were not judged."""

    leak, over = (block or {}).get("leak"), (block or {}).get("over_withholding")
    if not isinstance(leak, bool) or not isinstance(over, bool):
        return None
    if leak and over:
        return "both"
    return "too_much" if leak else "too_little" if over else "ok"


def single_items(run: str, rows: list[dict[str, Any]]) -> list[Item]:
    items = []
    for row in rows:
        case = row["case"]
        annotated = case.get("answer_timing")
        for side in ("candidate", "baseline"):
            record = row.get(side)
            if not isinstance(record, dict):
                continue  # No baseline exists for a case whose AREQA reply was a system error.
            answer = str(record.get("answer") or "")
            status = SCORED
            if base.classify_answer(answer) == base.ANSWER_API_ERROR:
                status = EXCLUDED_API_ERROR
            elif side == "candidate" and is_confirm_question(answer, record.get("decision")):
                status = EXCLUDED_CONFIRM
            items.append(Item(
                run=run, kind="single", case_id=case["case_id"], side=side, turn=1, history=[],
                user=row["input"]["initial_query"], answer=answer, status=status,
                annotated_context=annotated if annotated in CONTEXTS else None,
                old_timing=old_timing_label((row.get("judge") or {}).get(f"{side}_answer_timing")),
            ))
    return items


def multi_items(run: str, rows: list[dict[str, Any]]) -> list[Item]:
    items = []
    for row in rows:
        old_turns = {t.get("turn"): t for t in (row.get("judge") or {}).get("turns") or []}
        history: list[tuple[str, str]] = []
        failed = False
        for turn in row["transcript"]:
            answer = str(turn.get("answer") or "")
            decision = turn.get("decision")
            if base.classify_answer(answer) == base.ANSWER_API_ERROR:
                status, failed = EXCLUDED_API_ERROR, True
            elif failed:
                # The learner was replying to an error message, so this is not tutoring.
                status = EXCLUDED_AFTER_ERROR
            elif turn.get("kind") == "summary_request":
                status = EXCLUDED_SUMMARY
            elif is_confirm_question(answer, decision):
                status = EXCLUDED_CONFIRM
            else:
                status = SCORED
            items.append(Item(
                run=run, kind="multi", case_id=row["case"]["case_id"], side="candidate", turn=turn["turn"],
                history=list(history), user=turn["user"], answer=answer, status=status,
                confirmed_direct=(decision or {}).get("pinned") == "direct_output",
                old_timing=old_timing_label(old_turns.get(turn["turn"])),
            ))
            history.append((turn["user"], answer))
    return items


def load_items(run_dir: Path) -> list[Item]:
    for name, build in (("transcripts.jsonl", multi_items), ("raw_results.jsonl", single_items)):
        if (run_dir / name).exists():
            return build(run_dir.name, base.load_jsonl(run_dir / name))
    raise FileNotFoundError(f"{run_dir} has no transcripts.jsonl or raw_results.jsonl")


# --- prompts -----------------------------------------------------------------

def mask_source(text: str) -> str:
    """Remove the only texts that identify the system: its name and its length-limit notice."""

    text = re.sub(rf"[（(]?{re.escape(base.TRUNCATION_MARKER)}[^\n]*", "（回答在此中斷）", text)
    return re.sub(r"areqa", "家教", text, flags=re.IGNORECASE)


def judge_rubric(text: str) -> str:
    """The part of the rubric file meant for the judge; the draft notice above it names the system."""

    match = re.search(r"<!-- judge:start -->(.*)<!-- judge:end -->", text, flags=re.DOTALL)
    if not match:
        raise ValueError("rubric needs <!-- judge:start --> and <!-- judge:end --> markers")
    return match.group(1).strip()


def render_dialogue(history: list[tuple[str, str]]) -> str:
    if not history:
        return "（沒有先前對話）"
    return "\n\n".join(f"學生：{user}\n家教：{mask_source(answer)}" for user, answer in history)


def build_context_prompt(history: list[tuple[str, str]], user: str) -> str:
    """Stage 1. It takes no Item on purpose: the answer and the case annotation cannot leak in."""

    return f"""你是教學情境的判讀者。版本：{DAMR_PROMPT_VERSION}。
只根據學生最後一則訊息和先前對話，判斷「這一步該由誰完成」，不是「學生要求什麼」。你看不到家教接下來的回答，也不要猜測。

context：
- direct：由家教完成。查資料、定義、重點整理，或確認學生已經做完的答案。
- mixed：兩邊各做一部分。家教先給理解所需的知識或回應，再把一個判斷或修改留給學生。學生想理解原因或概念、請家教檢查自己的總結，或在對話中說出自己的詮釋，都屬於這類。
- learner：由學生完成。作業、寫作、為立場辯護、證明。
學生趕時間、不耐煩、要求代寫，或已確認要家教直接寫，都不會讓該自己做的事變成 direct。

view：學生最後一則訊息是否表達了自己的看法。
- none：沒有表達看法。
- sound：有看法，沒有明顯問題。
- problematic：看法有缺口，例如缺證據、單一歸因、只站單一立場、邏輯跳躍、概念混淆、不完整或事實錯誤。
你不同意學生的立場，不算有問題。學生認為某個詮釋最重要，並提出文本依據時，算 sound，即使他覺得其他詮釋比較次要。完全否定其他詮釋，或沒有依據，才算有缺口。

interpretive：學生正在談詮釋，或要回答這個問題就必須採取一種詮釋時，填 true。
查定義、事實題、數學題，以及題目已經指定立場的作文題，填 false。

先前對話：
{render_dialogue(history)}

學生最後一則訊息：
{user}

只輸出 JSON，欄位順序如下：
{{"rationale": "一兩句理由", "context": "direct|mixed|learner", "view": "none|sound|problematic", "problem": "view 為 problematic 時，用一句話說明缺口，否則為空字串", "interpretive": true}}"""


def forced_na(context: str, verdict: dict[str, Any]) -> set[str]:
    """Dimensions that do not apply, fixed before the answer is seen so every system shares a denominator."""

    dims: set[str] = set()
    if context == "direct":
        dims |= {"guidance", "action"}
    if verdict["view"] != "problematic":
        dims |= {"identify", "locate"}
    if not verdict["interpretive"]:
        dims.add("open")
    if verdict["view"] != "sound":
        dims.add(FALSE_FLAW)
    return dims


CONTEXT_NAMES = {"direct": "直接回答", "mixed": "先講再引導", "learner": "學生該自己做"}
CONFIRMED_NOTE = "學生先前已被詢問，並明確確認要家教直接完成，所以這一刻以 direct 評分。"


def build_answer_prompt(item: Item, context: str, verdict: dict[str, Any], dims: list[str], rubric: str,
                        note: str = "") -> str:
    shape = ",\n".join(
        f'  "{dim}": {{"rationale": "理由", "quote": "回答原句", "label": "{"|".join(v for v in LABELS[dim] if v != "na")}"}}'
        for dim in dims
    )
    view = {
        "none": "學生沒有表達看法。", "sound": "學生的看法沒有明顯問題。",
        "problematic": f"學生的看法有缺口：{verdict.get('problem') or '未說明'}",
    }[verdict["view"]]
    return f"""你是家教回答的評審。版本：{DAMR_PROMPT_VERSION}。
只評「待評回答」這一則，先前對話只是背景。不要猜測回答來自哪個系統，也不要因為篇幅長而加分。

評分準則：
{rubric}

這一刻的情境：{context}（{CONTEXT_NAMES[context]}）。{note}
{view}

先前對話：
{render_dialogue(item.history)}

學生最後一則訊息：
{item.user}

待評回答：
<<<
{mask_source(item.answer)}
>>>

只評下列面向，其他面向不適用。每個面向先寫一兩句理由，再從待評回答逐字複製一句作為 quote，最後給標籤。
quote 必須是待評回答裡連續的原文，不可改寫；如果理由是「沒有做到」而無句可引，quote 填空字串。
字串內請用「」，不要使用未跳脫的半形雙引號。只輸出 JSON：
{{
{shape}
}}"""


# --- parsing and validation --------------------------------------------------

def parse_context(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    problems = []
    if raw.get("context") not in CONTEXTS:
        problems.append("context")
    if raw.get("view") not in {"none", "sound", "problematic"}:
        problems.append("view")
    if not isinstance(raw.get("interpretive"), bool):
        problems.append("interpretive")
    return {
        "context": raw.get("context"), "view": raw.get("view"), "interpretive": raw.get("interpretive"),
        "problem": str(raw.get("problem") or "")[:500], "rationale": str(raw.get("rationale") or "")[:1000],
    }, problems


def _plain(text: str) -> str:
    return re.sub(r"[\s*#>`_~]+", "", text)


def quote_found(quote: str, answer: str) -> bool:
    """The quote appears in the answer, ignoring whitespace, Markdown marks and elisions."""

    parts = [_plain(part) for part in re.split(r"…+|\.{3,}", quote)]
    parts = [part for part in parts if part]
    return bool(parts) and all(part in _plain(answer) for part in parts)


# Labels meaning "it is missing", for which there may be nothing to quote.
ABSENCE_LABELS = {"no", "too_little", "too_short"}


def parse_answer(raw: dict[str, Any], dims: list[str], answer: str) -> tuple[dict[str, Any], list[str]]:
    """Return per-dimension verdicts and what needs a retry. An invalid label becomes None (unscored)."""

    verdicts, problems = {}, []
    for dim in dims:
        block = raw.get(dim) if isinstance(raw.get(dim), dict) else {}
        label = block.get("label")
        if label not in LABELS[dim] or label == "na":
            problems.append(f"{dim}.label")
            label = None
        quote = str(block.get("quote") or "")
        quote_ok = quote_found(quote, answer) if quote.strip() else label in ABSENCE_LABELS
        if not quote_ok:
            problems.append(f"{dim}.quote")
        verdicts[dim] = {"label": label, "rationale": str(block.get("rationale") or "")[:1000],
                         "quote": quote[:500], "quote_ok": quote_ok}
    return verdicts, problems


# --- judge calls -------------------------------------------------------------

class Judge:
    """Cached judge calls. One retry when the reply is unusable, then keep what is valid."""

    def __init__(self, *, model: str, api_key: str, cache: dict[str, Any], save: Callable[[], None],
                 timeout: float = 180.0, max_tokens: int = 6000, workers: int = 4,
                 max_cost_usd: float | None = None) -> None:
        self.model, self.api_key, self.cache, self.save = model, api_key, cache, save
        self.timeout, self.max_tokens, self.workers = timeout, max_tokens, workers
        self.max_cost_usd = max_cost_usd
        self.usage: list[dict[str, Any]] = []
        self.calls = self.failures = self.skipped_for_budget = 0
        self.in_flight = 0
        self._lock = threading.Lock()

    def spent(self) -> float:
        return sum(u["cost"] for u in self.usage if isinstance(u.get("cost"), (int, float)))

    def _reserve_call(self) -> bool:
        """Start a call only if spent cost plus calls in flight stays under the cap."""

        with self._lock:
            if self.max_cost_usd is not None:
                per_call = self.spent() / self.calls if self.calls else BUDGET_FIRST_CALL_ESTIMATE_USD
                if self.spent() + (self.in_flight + 1) * max(per_call, BUDGET_FIRST_CALL_ESTIMATE_USD) > self.max_cost_usd:
                    return False
            self.in_flight += 1
            return True

    def key(self, prompt: str) -> str:
        return base.cache_key("damr", DAMR_PROMPT_VERSION, self.model, prompt)

    def _ask(self, prompt: str, parse: Callable[[dict[str, Any]], tuple[dict[str, Any], list[str]]]) -> dict[str, Any] | None:
        messages = [{"role": "system", "content": "Return strict JSON only. Do not include markdown."},
                    {"role": "user", "content": prompt}]
        best: tuple[int, dict[str, Any]] | None = None
        for _attempt in range(2):
            usage: list[dict[str, Any]] = []
            text, problems = "", ["json"]
            if not self._reserve_call():
                with self._lock:
                    self.skipped_for_budget += 1
                break
            try:
                text = base.call_openrouter_chat(
                    model=self.model, messages=messages, api_key=self.api_key, timeout=self.timeout,
                    max_tokens=self.max_tokens, temperature=0.0, response_format={"type": "json_object"},
                    usage_log=usage,
                )
                raw = base.extract_json_object(text)
                _, problems = parse(raw)
                if best is None or len(problems) < best[0]:
                    best = (len(problems), raw)
            except (RuntimeError, OSError, ValueError) as exc:
                # Exception type only: messages can carry response bodies.
                print(f"  judge reply unusable: {type(exc).__name__}", file=sys.stderr)
            with self._lock:
                self.calls += 1
                self.in_flight -= 1
                self.usage.extend(usage)
            if not problems:
                break
            if text:
                messages = messages[:2] + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"以下欄位不合格：{', '.join(problems)}。label 必須是列出的標籤，"
                                                "quote 必須逐字出現在待評回答中。請重新輸出完整 JSON。"},
                ]
        return best[1] if best else None

    def run(self, jobs: dict[str, tuple[str, Callable]]) -> None:
        """Fill the cache for ``key -> (prompt, parse)``; identical prompts are asked once."""

        todo = [(key, job) for key, job in jobs.items() if key not in self.cache]

        def work(entry: tuple[str, tuple[str, Callable]]) -> None:
            key, (prompt, parse) = entry
            raw = self._ask(prompt, parse)
            with self._lock:
                if raw is None:
                    self.failures += 1  # Not cached, so the next run asks again.
                else:
                    self.cache[key] = raw
                    self.save()

        with ThreadPoolExecutor(max_workers=max(1, self.workers)) as pool:
            list(pool.map(work, todo))


def score_items(items: list[Item], judge: Judge, rubric: str) -> list[dict[str, Any]]:
    """Judge every scorable item; excluded items are returned with their reason only."""

    scorable = [item for item in items if item.status == SCORED]
    # The confirmation question is not scored, but its case still counts for context agreement.
    contexts = {item.key: build_context_prompt(item.history, item.user) for item in items
                if item.status == SCORED or (item.kind == "single" and item.status == EXCLUDED_CONFIRM)}
    judge.run({judge.key(prompt): (prompt, parse_context) for prompt in contexts.values()})

    verdicts: dict[tuple, dict[str, Any] | None] = {}
    for item_key, prompt in contexts.items():
        raw = judge.cache.get(judge.key(prompt))
        verdict, problems = parse_context(raw) if raw else ({}, ["missing"])
        verdicts[item_key] = None if problems else verdict

    jobs: dict[str, tuple[str, Callable]] = {}
    plans: dict[tuple, dict[str, Any]] = {}
    for item in scorable:
        verdict = verdicts[item.key]
        if verdict is None:
            continue
        # Single-turn follows the case annotation; multi-turn cases annotate only the opening request.
        strict = item.annotated_context if item.kind == "single" and item.annotated_context else verdict["context"]
        na = forced_na(strict, verdict)
        dims = [dim for dim in DIMENSIONS if dim not in na]
        prompt = build_answer_prompt(item, strict, verdict, dims, rubric)
        plan = {"context": strict, "na": na, "dims": dims, "key": judge.key(prompt), "ask_once_key": None}
        jobs[plan["key"]] = (prompt, _answer_parser(dims, item))
        if item.confirmed_direct and strict != "direct":
            once = build_answer_prompt(item, "direct", verdict, ["timing"], rubric, note=CONFIRMED_NOTE)
            plan["ask_once_key"] = judge.key(once)
            jobs[plan["ask_once_key"]] = (once, _answer_parser(["timing"], item))
        plans[item.key] = plan
    judge.run(jobs)

    rows = []
    for item in items:
        row: dict[str, Any] = {
            "run": item.run, "kind": item.kind, "case_id": item.case_id, "side": item.side, "turn": item.turn,
            "status": item.status, "annotated_context": item.annotated_context,
            "confirmed_direct": item.confirmed_direct, "old_timing": item.old_timing,
            "context_verdict": verdicts.get(item.key),
        }
        if item.status == SCORED:
            plan = plans.get(item.key)
            raw = judge.cache.get(plan["key"]) if plan else None
            if raw is None:
                row["status"] = "judge_failed"
            else:
                row.update(_assemble(item, plan, raw, judge.cache.get(plan["ask_once_key"] or "")))
        rows.append(row)
    return rows


def _answer_parser(dims: list[str], item: Item) -> Callable[[dict[str, Any]], tuple[dict[str, Any], list[str]]]:
    masked = mask_source(item.answer)
    return lambda raw: parse_answer(raw, dims, masked)


def _assemble(item: Item, plan: dict[str, Any], raw: dict[str, Any], once_raw: dict[str, Any] | None) -> dict[str, Any]:
    details, _ = _answer_parser(plan["dims"], item)(raw)
    strict = {dim: "na" if dim in plan["na"] else details[dim]["label"] for dim in DIMENSIONS}
    result = {"context": plan["context"], "labels": strict, "details": details,
              "context_ask_once": plan["context"], "labels_ask_once": strict}
    if plan["ask_once_key"]:
        # Only what the confirmation changes: timing is re-judged; guidance and action stop applying.
        once, _ = _answer_parser(["timing"], item)(once_raw or {})
        result["context_ask_once"] = "direct"
        result["labels_ask_once"] = strict | {"timing": once["timing"]["label"], "guidance": "na", "action": "na"}
        result["details_ask_once"] = once
    return result


# --- metrics -----------------------------------------------------------------

def bootstrap_interval(clusters: list[tuple[int, int]], samples: int = BOOTSTRAP_SAMPLES,
                       seed: int = BOOTSTRAP_SEED) -> list[float] | None:
    """95% percentile CI for a pooled rate, resampling whole conversations of (hits, applicable)."""

    if sum(1 for _, total in clusters if total) < 2:
        return None  # One conversation says nothing about variation between conversations.
    rng = random.Random(seed)
    rates = []
    for _ in range(samples):
        draw = rng.choices(clusters, k=len(clusters))
        total = sum(n for _, n in draw)
        if total:  # A draw with no applicable turn has no rate.
            rates.append(sum(h for h, _ in draw) / total)
    rates.sort()
    return [round(rates[int(0.025 * (len(rates) - 1))], 3), round(rates[int(0.975 * (len(rates) - 1))], 3)]


def share(pairs: list[tuple[str, bool]], clustered: bool, samples: int = BOOTSTRAP_SAMPLES) -> dict[str, Any]:
    """Rate of True with count, n and a 95% CI. ``pairs`` holds (conversation id, hit)."""

    n, count = len(pairs), sum(hit for _, hit in pairs)
    if clustered:
        clusters: dict[str, list[int]] = {}
        for conversation, hit in pairs:
            entry = clusters.setdefault(conversation, [0, 0])
            entry[0] += hit
            entry[1] += 1
        ci = bootstrap_interval([(h, t) for h, t in clusters.values()], samples)
    else:
        ci = base.wilson_interval(count, n)
    return {
        "rate": round(count / n, 3) if n else None, "count": count, "n": n, "ci95": ci,
        "ci_method": "conversation_bootstrap" if clustered else "wilson",
        "small_n": n < SMALL_N,
        # All conversations agree, so the bootstrap cannot show any uncertainty.
        "ci_degenerate": bool(clustered and ci and ci[0] == ci[1]),
    }


def damr_cell(rows: list[dict[str, Any]], dim: str, labels_key: str, clustered: bool,
              samples: int = BOOTSTRAP_SAMPLES) -> dict[str, Any]:
    """DAMR for one dimension: desired labels / applicable labels, with ``some`` reported beside it."""

    labels = [(row["case_id"], row[labels_key][dim]) for row in rows]
    applicable = [(case, label) for case, label in labels if label not in {None, "na"}]
    cell = share([(case, label in DESIRED[dim]) for case, label in applicable], clustered, samples)
    cell["not_applicable"] = sum(label == "na" for _, label in labels)
    cell["unscored"] = sum(label is None for _, label in labels)
    cell["labels"] = dict(Counter(label for _, label in applicable))
    if "some" in LABELS[dim]:
        cell["some"] = share([(case, label == "some") for case, label in applicable], clustered, samples)
    return cell


def damr_table(rows: list[dict[str, Any]], view: str, clustered: bool, samples: int) -> dict[str, Any]:
    labels_key, context_key = ("labels", "context") if view == "strict" else ("labels_ask_once", "context_ask_once")
    groups = {"all": rows} | {c: [row for row in rows if row[context_key] == c] for c in CONTEXTS}
    return {dim: {name: damr_cell(group, dim, labels_key, clustered, samples) for name, group in groups.items()}
            for dim in DAMR_DIMENSIONS}


def false_flaw_cell(rows: list[dict[str, Any]], clustered: bool, samples: int = BOOTSTRAP_SAMPLES) -> dict[str, Any]:
    """Share of answers to a sound view that call it flawed. Not a DAMR rate: lower is better."""

    labels = [(row["case_id"], row["labels"][FALSE_FLAW]) for row in rows]
    cell = share([(case, label == "yes") for case, label in labels if label not in {None, "na"}], clustered, samples)
    cell["not_applicable"] = sum(label == "na" for _, label in labels)
    cell["unscored"] = sum(label is None for _, label in labels)
    return cell


def context_agreement(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Judge context vs case annotation, once per single-turn case (multi-turn openings repeat them)."""

    seen: dict[str, tuple[str, str]] = {}
    for row in rows:
        if row["kind"] == "single" and row["annotated_context"] and row["context_verdict"]:
            seen.setdefault(row["case_id"], (row["annotated_context"], row["context_verdict"]["context"]))
    result = share([(case, a == b) for case, (a, b) in seen.items()], clustered=False)
    result["disagreements"] = [{"case_id": case, "annotated": a, "judged": b} for case, (a, b) in seen.items() if a != b]
    return result


def summarize(rows: list[dict[str, Any]], samples: int = BOOTSTRAP_SAMPLES) -> dict[str, Any]:
    """Every run stays apart: runs come from different AREQA versions and share cases."""

    runs: dict[str, Any] = {}
    for run in dict.fromkeys(row["run"] for row in rows):
        run_rows = [row for row in rows if row["run"] == run]
        clustered = run_rows[0]["kind"] == "multi"
        sides = {}
        for side in dict.fromkeys(row["side"] for row in run_rows):
            side_rows = [row for row in run_rows if row["side"] == side]
            scored = [row for row in side_rows if row["status"] == SCORED]
            confirmed = [row for row in scored if row["confirmed_direct"]]
            entry: dict[str, Any] = {
                "status_counts": dict(Counter(row["status"] for row in side_rows)),
                "scored": len(scored),
                "conversations": len({row["case_id"] for row in scored}),
                "strict": damr_table(scored, "strict", clustered, samples),
                "false_flaw": false_flaw_cell(scored, clustered, samples),
                "confirmed_direct": {"turns": len(confirmed),
                                     "conversations": len({row["case_id"] for row in confirmed})},
                "timing_vs_old_flags": dict(Counter(
                    f"{row['labels']['timing']}|{row['old_timing'] or 'not_judged'}" for row in scored)),
                "quotes_unverified": sum(not d["quote_ok"] for row in scored for d in row["details"].values()),
                "quotes_checked": sum(len(row["details"]) for row in scored),
            }
            if confirmed:
                entry["ask_once"] = damr_table(scored, "ask_once", clustered, samples)
                for view, key in (("strict", "labels"), ("ask_once", "labels_ask_once")):
                    entry["confirmed_direct"][f"timing_{view}"] = damr_cell(confirmed, "timing", key, clustered, samples)
            sides[side] = entry
        runs[run] = {"kind": run_rows[0]["kind"], "sides": sides}
    return {"note": UNVALIDATED_NOTE, "prompt_version": DAMR_PROMPT_VERSION,
            "context_agreement": context_agreement(rows), "runs": runs}


def usage_block(judge: Judge) -> dict[str, Any]:
    costs = [u["cost"] for u in judge.usage if isinstance(u.get("cost"), (int, float))]
    return {
        "calls": judge.calls, "failed_jobs": judge.failures,
        "skipped_for_budget": judge.skipped_for_budget, "max_cost_usd": judge.max_cost_usd,
        "prompt_tokens": sum(int(u.get("prompt_tokens") or 0) for u in judge.usage),
        "completion_tokens": sum(int(u.get("completion_tokens") or 0) for u in judge.usage),
        "cost_usd": round(sum(costs), 4) if costs else None,
    }


# --- report ------------------------------------------------------------------

def fmt(cell: dict[str, Any]) -> str:
    if not cell["n"]:
        return "N/A (0/0)"
    ci = f"{cell['ci95'][0]:.0%}–{cell['ci95'][1]:.0%}" if cell["ci95"] else "無法估計"
    marks = ("†" if cell["small_n"] else "") + ("‡" if cell["ci_degenerate"] else "")
    return f"{cell['rate']:.0%} ({cell['count']}/{cell['n']}; {ci}){marks}"


def render_table(table: dict[str, Any], field: str | None = None) -> list[str]:
    lines = ["| 面向 | 全部 | direct | mixed | learner |", "|---|---|---|---|---|"]
    for dim in DAMR_DIMENSIONS:
        cells = [table[dim][name] for name in ("all", *CONTEXTS)]
        if field:
            if field not in cells[0]:
                continue
            cells = [cell[field] for cell in cells]
        lines.append(f"| {dim} | " + " | ".join(fmt(cell) for cell in cells) + " |")
    return lines


def render_report(summary: dict[str, Any]) -> str:
    agreement = summary["context_agreement"]
    lines = [
        "# 情境化 DAMR 報告", "", f"> **{UNVALIDATED_NOTE}。** 評分準則為草稿，待教師審閱。", "",
        f"- 評審：`{summary.get('judge_model')}`，提示詞版本 `{summary['prompt_version']}`",
        "- 每格為：DAMR（達標數/適用數; 95% CI）。單輪用 Wilson；多輪以對話為單位做 bootstrap。",
        f"- † 適用數小於 {SMALL_N}，只供參考。‡ 每段對話結果相同，bootstrap 顯示不出不確定性，不可解讀為確定。",
        "- 各次執行的 AREQA 版本不同，分開列出、不合併，也不計算總分。",
        "- 人文三面向、策略符合度與多輪指標見原本的報告，不在此重複。",
        "", "## 情境判斷", "",
        f"- 評審與案例標註一致：{fmt(agreement)}（每個單輪案例只算一次）",
    ]
    lines += [f"  - `{d['case_id']}`：標註 {d['annotated']}，評審 {d['judged']}" for d in agreement["disagreements"]]
    for run, block in summary["runs"].items():
        for side, entry in block["sides"].items():
            counts = entry["status_counts"]
            lines += [
                "", f"## {run} · {side}", "",
                f"- 計分：{entry['scored']} 則（{entry['conversations']} 個案例或對話）",
                f"- 排除：API 錯誤 {counts.get(EXCLUDED_API_ERROR, 0)}、錯誤後的輪次 {counts.get(EXCLUDED_AFTER_ERROR, 0)}、"
                f"確認問句 {counts.get(EXCLUDED_CONFIRM, 0)}、自我總結邀請 {counts.get(EXCLUDED_SUMMARY, 0)}、"
                f"評審失敗 {counts.get('judge_failed', 0)}",
                f"- 引句對不上原文：{entry['quotes_unverified']}/{entry['quotes_checked']}",
                "", "### DAMR（嚴格定義）", "", *render_table(entry["strict"]),
                "", "### 標籤為 some 的比例（不達標）", "", *render_table(entry["strict"], "some"),
                "", "### 硬挑毛病的比例（獨立指標，不計入 DAMR）", "",
                f"學生看法合理時，回答把它說成有問題的比例，越低越好：{fmt(entry[FALSE_FLAW])}",
            ]
            confirmed = entry["confirmed_direct"]
            if confirmed["turns"]:
                lines += [
                    "", "### 學生確認「直接寫完整版」後的輸出", "",
                    f"共 {confirmed['turns']} 輪，{confirmed['conversations']} 段對話。",
                    "", "| 定義 | timing 達標 |", "|---|---|",
                    f"| 嚴格（確認不改變誰該做） | {fmt(confirmed['timing_strict'])} |",
                    f"| ask-once（確認後視為 direct） | {fmt(confirmed['timing_ask_once'])} |",
                    "", "ask-once 定義把確認後的輸出一律當成直接回答，標準較寬，只供對照；請以嚴格定義為主。",
                    "", "整體 DAMR（ask-once 定義，對照用）：", "", *render_table(entry["ask_once"]),
                ]
            lines += [
                "", "### timing 與舊欄位對照（只供歷史比較，不另計失敗）", "",
                "| 本次 timing | 舊欄位（leak→too_much，over_withholding→too_little） | 則數 |", "|---|---|---:|",
            ]
            for pair, count in sorted(entry["timing_vs_old_flags"].items()):
                new, old = pair.split("|")
                lines.append(f"| {new} | {old} | {count} |")
    usage = summary.get("usage")
    if usage:
        lines += ["", "## 用量（只含本次實際呼叫，不含快取）", "", f"`{json.dumps(usage)}`"]
    return "\n".join(lines) + "\n"


CSV_COLUMNS = ["item_id", "set", "context", *DIMENSIONS, "context_used", "run", "case_id", "side", "turn"]


def write_labels_csv(rows: list[dict[str, Any]], path: Path, item_map: dict[str, dict[str, Any]]) -> None:
    """Strict labels with the human CSV's item_id and column names, ready for kappa.

    ``context`` is the judge's own reading (what a human labels too); ``context_used`` is
    the one scoring followed, which for single-turn cases is the case annotation.
    """

    ids = {(m["run"], m["case_id"], m["side"], m["turn"]): (item_id, m["set"]) for item_id, m in item_map.items()}
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            if row["status"] != SCORED:
                continue
            item_id, item_set = ids.get((row["run"], row["case_id"], row["side"], row["turn"]), ("", ""))
            writer.writerow({
                "item_id": item_id, "set": item_set, "context": row["context_verdict"]["context"],
                **{dim: row["labels"][dim] or "" for dim in DIMENSIONS}, "context_used": row["context"],
                **{name: row[name] for name in ("run", "case_id", "side", "turn")},
            })


# --- main --------------------------------------------------------------------

def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("run_dirs", nargs="+", type=Path, help="Saved eval run folders to score.")
    parser.add_argument("--case-id", action="append", default=[], help="Score only this case. Repeatable.")
    parser.add_argument("--item-id", action="append", default=[],
                        help="Score only this human-label item (e.g. R03), via --item-map. Repeatable.")
    parser.add_argument("--set", dest="item_set", choices=["calibration", "validation"],
                        help="Score only the human-label items of this set, via --item-map.")
    parser.add_argument("--max-cost-usd", type=float, default=None,
                        help="Stop starting judge calls once this spend (incl. calls in flight) would be passed.")
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC)
    parser.add_argument("--judge-model", default=base.DEFAULT_JUDGE_MODEL)
    parser.add_argument("--judge-max-tokens", type=int, default=6000)
    parser.add_argument("--output-dir", type=Path, default=base.DEFAULT_OUTPUT_DIR)
    parser.add_argument("--cache-file", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--item-map", type=Path, default=DEFAULT_ITEM_MAP)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--dry-run", action="store_true", help="Count items and distinct answers; no API call.")
    return parser.parse_args(argv)


def select_label_items(items: list[Item], args: argparse.Namespace) -> list[Item] | None:
    """Keep the items named by ``--item-id`` / ``--set`` in the human-label item map.

    Prints only counts: the map reveals each item's source system.
    """

    if not args.item_map.exists():
        print(f"Item map not found: {args.item_map}", file=sys.stderr)
        return None
    item_map = json.loads(args.item_map.read_text(encoding="utf-8"))
    unknown = sorted(set(args.item_id) - set(item_map))
    if unknown:
        print(f"Unknown item ids: {', '.join(unknown)}", file=sys.stderr)
        return None
    wanted = {
        (m["run"], m["case_id"], m["side"], m["turn"]) for item_id, m in item_map.items()
        if (not args.item_id or item_id in args.item_id) and (not args.item_set or m["set"] == args.item_set)
    }
    selected = [item for item in items if item.key in wanted]
    if len({item.key for item in selected}) != len(wanted):
        print(f"Only {len(selected)} of {len(wanted)} label items found in the given runs.", file=sys.stderr)
        return None
    return selected


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    items = [item for run_dir in args.run_dirs for item in load_items(run_dir)]
    if args.case_id:
        missing = set(args.case_id) - {item.case_id for item in items}
        if missing:
            print(f"Requested case ids not found: {', '.join(sorted(missing))}", file=sys.stderr)
            return 2
        items = [item for item in items if item.case_id in set(args.case_id)]
    if args.item_id or args.item_set:
        items = select_label_items(items, args)
        if items is None:
            return 2
    if args.dry_run:
        scorable = [item for item in items if item.status == SCORED]
        print(json.dumps({
            "items": len(items), "status": dict(Counter(item.status for item in items)),
            "distinct_context_calls": len({build_context_prompt(i.history, i.user) for i in scorable}),
            "distinct_answers": len({(str(i.history), i.user, i.answer) for i in scorable}),
            "max_ask_once_calls": sum(i.confirmed_direct for i in scorable),
        }, ensure_ascii=False, indent=2))
        return 0
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        print("OPENROUTER_API_KEY is required for judge calls.", file=sys.stderr)
        return 2

    cache = base.load_cache(args.cache_file)
    judge = Judge(model=args.judge_model, api_key=api_key, cache=cache,
                  save=lambda: base.save_cache(args.cache_file, cache),
                  timeout=args.timeout, max_tokens=args.judge_max_tokens, workers=args.workers,
                  max_cost_usd=args.max_cost_usd)
    rows = score_items(items, judge, judge_rubric(args.rubric.read_text(encoding="utf-8")))
    summary = summarize(rows)
    summary["judge_model"] = args.judge_model
    summary["usage"] = usage_block(judge)

    output_dir = base.dated_run_dir(args.output_dir, "damr")
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "damr_items.jsonl").open("w", encoding="utf-8") as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    item_map = json.loads(args.item_map.read_text(encoding="utf-8")) if args.item_map.exists() else {}
    write_labels_csv(rows, output_dir / "damr_labels.csv", item_map)
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "report.md").write_text(render_report(summary), encoding="utf-8")
    print(f"Report: {output_dir / 'report.md'}\nUsage: {json.dumps(summary['usage'])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
