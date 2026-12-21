"""Two-judge agreement statistics checked against hand-computed values."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
SPEC = importlib.util.spec_from_file_location("judge_agreement", ROOT / "eval" / "judge_agreement.py")
judge_agreement = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(judge_agreement)


def test_cohen_kappa_known_value():
    # 2x2 table: both yes 20, both no 15, a-only 5, b-only 10 -> kappa = 0.4
    a = [True] * 20 + [False] * 15 + [True] * 5 + [False] * 10
    b = [True] * 20 + [False] * 15 + [False] * 5 + [True] * 10
    assert judge_agreement.cohen_kappa(a, b) == 0.4


def test_kappa_undefined_without_variance():
    assert judge_agreement.cohen_kappa([True] * 12, [True] * 12) is None
    assert judge_agreement.assess_boolean([True] * 12, [True] * 12)["status"] == "undetermined"


def test_icc_perfect_and_offset():
    a = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert judge_agreement.icc_2_1(a, a) == 1.0
    # A constant offset lowers absolute-agreement ICC below 1 while ranks stay identical.
    shifted = [x + 1 for x in a]
    assert judge_agreement.icc_2_1(a, shifted) < 1.0
    assert judge_agreement.spearman(a, shifted) == 1.0


def test_small_samples_are_undetermined_and_none_pairs_dropped():
    report = judge_agreement.agreement_report({
        "leak": ("bool", [(True, True), (False, None), (None, False)]),
        "score": ("score", [(5, 5), (4, 4)]),
    })
    assert report["leak"]["n"] == 1 and report["leak"]["status"] == "undetermined"
    assert report["score"]["status"] == "undetermined"


def test_low_agreement_is_flagged_unreliable():
    a = [True, False] * 6
    b = [False, True] * 6
    assert judge_agreement.assess_boolean(a, b)["status"] == "unreliable"
    assert judge_agreement.weakest({"x": {"kappa": -1.0}, "y": {"icc": 0.9}, "z": {"kappa": None}}) == [("x", -1.0), ("y", 0.9)]
