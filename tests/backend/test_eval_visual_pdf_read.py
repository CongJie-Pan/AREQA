"""PDF圖文精讀 eval: exact-match scorer, variant cache tags and dataset schema (offline)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


judge = _load("llm_judge_eval_for_visual", ROOT / "eval" / "llm_judge_eval.py")
visual = _load("visual_pdf_read_eval", ROOT / "eval" / "visual_pdf_read_eval.py")


@pytest.mark.parametrize("answer, expected", [
    ("IB → ER 的箭頭數值是 6.2。", "6.2"),
    ("Z = 6.20", "6.2"),
    ("控制組 Extended structure 佔 6.2%", "6.2%"),
    ("κ = 0.86", ".86"),
    ("χ² 為 118.63（p < 0.001）", "118.63"),
    ("IB 代表 information  borrowing（資訊借用）", "Information Borrowing"),
])
def test_exact_match_accepts_units_formats_and_case(answer, expected):
    assert judge.exact_match_score(answer, expected)


@pytest.mark.parametrize("answer, expected", [
    ("IB → SA 是 14.0", "6.2"),
    ("大約 6 左右", "6.2"),
    ("62", "6.2"),
    ("Information sharing", "Information Borrowing"),
])
def test_exact_match_rejects_wrong_values(answer, expected):
    assert not judge.exact_match_score(answer, expected)


def test_distractor_is_reported_only_when_the_expected_value_is_missing():
    assert judge.states_distractor("IB → ER 是 14.0", "6.2", ["14.0", "5.2"])
    assert not judge.states_distractor("IB → ER 是 6.2（IB → SA 是 14.0）", "6.2", ["14.0"])
    assert not judge.states_distractor("看不清楚", "6.2", ["14.0"])


def test_variant_tag_separates_cache_keys_and_keeps_untagged_urls():
    url = "http://127.0.0.1:8000/api/v1/stream"
    assert judge.candidate_url_for_variant(url, "") == url
    assert judge.candidate_url_for_variant(url, "deep_read") == url + "?variant=deep_read"
    assert judge.candidate_url_for_variant(url + "?a=1", "deep_read").endswith("&variant=deep_read")

    case = {"case_id": "c", "question": "q"}
    baseline = visual.variant_cache_key("baseline", "m", case, "sha")
    deep = visual.variant_cache_key("deep_read", "m", case, "sha")
    assert baseline != deep
    assert baseline == visual.variant_cache_key("baseline", "m", case, "sha")
    assert deep != visual.variant_cache_key("deep_read", "m", case, "other-pdf")


def test_every_dataset_row_parses_and_has_both_question_types():
    cases = visual.load_visual_cases()
    assert len(cases) >= 10
    assert {case["type"] for case in cases} == {"figure_only", "text_only"}
    assert len({case["case_id"] for case in cases}) == len(cases)
    for case in cases:
        assert set(visual.REQUIRED_FIELDS) <= set(case)
        assert isinstance(case["page"], int) and case["page"] > 0
        assert all(not judge.exact_match_score(wrong, case["expected"]) for wrong in case["distractors"])


def test_summary_reports_accuracy_latency_and_coverage():
    rows = [
        {"variant": "deep_read", "type": "figure_only", "correct": True, "distractor": False, "elapsed_ms": 30000,
         "prompt_tokens": 60000, "completion_tokens": 3000, "coverage": {"pages": 41, "as_image": 41}},
        {"variant": "deep_read", "type": "text_only", "correct": True, "distractor": False, "elapsed_ms": 40000,
         "prompt_tokens": 62000, "completion_tokens": 3100, "coverage": {"pages": 41, "as_image": 40}},
        {"variant": "baseline", "type": "figure_only", "correct": False, "distractor": True, "elapsed_ms": 9000,
         "prompt_tokens": 20000, "completion_tokens": 400, "coverage": None},
    ]
    summary = visual.summarize(rows)
    assert summary["deep_read"]["figure_only_accuracy"] == 1.0
    assert summary["deep_read"]["min_pages_as_image_ratio"] == round(40 / 41, 3)
    assert summary["deep_read"]["p50_ms"] == 35000
    assert summary["baseline"]["figure_only_distractor_rate"] == 1.0
    assert "min_pages_as_image_ratio" not in summary["baseline"]
