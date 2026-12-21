"""Agreement between two LLM judges, standing in for human validation.

Pure Python. Boolean dimensions use Cohen's kappa; score dimensions use ICC(2,1)
and Spearman. A dimension is flagged unreliable below KAPPA_MIN or ICC_MIN, and
undetermined when there are too few paired items or no variance. Agreement only
shows that two models judge alike; it does not show that either is correct.
"""

from __future__ import annotations

import statistics
from typing import Any

KAPPA_MIN = 0.4
ICC_MIN = 0.5
MIN_ITEMS = 10


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    """Cohen's kappa for two binary raters; None when undefined (no variance or no data)."""

    n = len(a)
    if n == 0 or n != len(b):
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    if expected >= 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def icc_2_1(a: list[float], b: list[float]) -> float | None:
    """ICC(2,1): two-way random effects, absolute agreement, single rater."""

    n, k = len(a), 2
    if n < 2 or n != len(b):
        return None
    rows = list(zip(a, b))
    grand = statistics.fmean(a + b)
    row_means = [statistics.fmean(row) for row in rows]
    col_means = [statistics.fmean(a), statistics.fmean(b)]
    ss_rows = k * sum((m - grand) ** 2 for m in row_means)
    ss_cols = n * sum((m - grand) ** 2 for m in col_means)
    ss_total = sum((x - grand) ** 2 for row in rows for x in row)
    ss_error = ss_total - ss_rows - ss_cols
    ms_rows = ss_rows / (n - 1)
    ms_cols = ss_cols / (k - 1)
    ms_error = ss_error / ((n - 1) * (k - 1))
    denominator = ms_rows + (k - 1) * ms_error + k * (ms_cols - ms_error) / n
    if denominator <= 0:
        return None
    return round((ms_rows - ms_error) / denominator, 3)


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for position in range(i, j + 1):
            ranks[order[position]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2 or len(a) != len(b):
        return None
    ra, rb = _ranks(a), _ranks(b)
    if statistics.pstdev(ra) == 0 or statistics.pstdev(rb) == 0:
        return None
    return round(statistics.correlation(ra, rb), 3)


def assess_boolean(a: list[bool], b: list[bool]) -> dict[str, Any]:
    kappa = cohen_kappa(a, b)
    agreement = round(sum(x == y for x, y in zip(a, b)) / len(a), 3) if a else None
    return {"n": len(a), "kappa": kappa, "raw_agreement": agreement, "status": _status(len(a), kappa, KAPPA_MIN)}


def assess_scores(a: list[float], b: list[float]) -> dict[str, Any]:
    icc = icc_2_1(a, b)
    return {"n": len(a), "icc": icc, "spearman": spearman(a, b), "status": _status(len(a), icc, ICC_MIN)}


def _status(n: int, value: float | None, minimum: float) -> str:
    if n < MIN_ITEMS or value is None:
        return "undetermined"
    return "ok" if value >= minimum else "unreliable"


def paired(items: list[tuple[Any, Any]]) -> tuple[list[Any], list[Any]]:
    """Keep only pairs where both judges gave a value."""

    kept = [(x, y) for x, y in items if x is not None and y is not None]
    return [x for x, _ in kept], [y for _, y in kept]


def agreement_report(pairs: dict[str, tuple[str, list[tuple[Any, Any]]]]) -> dict[str, Any]:
    """``pairs`` maps dimension -> (kind, [(judge1, judge2), ...]) with kind ``bool`` or ``score``."""

    report = {}
    for dimension, (kind, items) in pairs.items():
        a, b = paired(items)
        report[dimension] = assess_boolean(a, b) if kind == "bool" else assess_scores(a, b)
    return report


def single_turn_pairs(results: list[dict[str, Any]], dimensions: list[str], humanities: list[str],
                      pairwise: list[str]) -> dict[str, tuple[str, list[tuple[Any, Any]]]]:
    """Collect judge-1 vs judge-2 values from single-turn results that have a second verdict."""

    rows = [row for row in results if row.get("second_judge")]
    pairs: dict[str, tuple[str, list[tuple[Any, Any]]]] = {}
    for side in ("candidate", "baseline"):
        for flag in ("leak", "over_withholding"):
            pairs[f"{side}.{flag}"] = ("bool", [
                ((r["judge"].get(f"{side}_answer_timing") or {}).get(flag),
                 (r["second_judge"].get(f"{side}_answer_timing") or {}).get(flag)) for r in rows
            ])
        for dimension in dimensions:
            pairs[f"{side}.{dimension}"] = ("score", [
                (r["judge"][f"{side}_single_scores"][dimension]["score"],
                 r["second_judge"][f"{side}_single_scores"][dimension]["score"]) for r in rows
            ])
        for dimension in humanities:
            pairs[f"{side}.{dimension}"] = ("score", [
                ((r["judge"].get(f"{side}_humanities_scores") or {}).get(dimension),
                 (r["second_judge"].get(f"{side}_humanities_scores") or {}).get(dimension)) for r in rows
            ])
    pairs["decision_adherence"] = ("bool", [
        ((r["judge"].get("decision_adherence") or {}).get("adherent"),
         (r["second_judge"].get("decision_adherence") or {}).get("adherent")) for r in rows
    ])
    for dimension in pairwise:
        pairs[f"pairwise.{dimension}"] = ("score", [
            (r["judge"]["pairwise_preferences"][dimension], r["second_judge"]["pairwise_preferences"][dimension])
            for r in rows
        ])
    return pairs


def weakest(report: dict[str, Any], count: int = 3) -> list[tuple[str, float]]:
    """Lowest-agreement dimensions that have a value (kappa or ICC)."""

    scored = [(name, entry.get("kappa", entry.get("icc"))) for name, entry in report.items()]
    scored = [(name, value) for name, value in scored if value is not None]
    return sorted(scored, key=lambda item: item[1])[:count]
