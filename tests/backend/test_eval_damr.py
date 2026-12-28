"""Context-aware DAMR: applicability, denominators, CIs, exclusions and judge blinding. Fakes only."""

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
SPEC = importlib.util.spec_from_file_location("damr_eval", ROOT / "eval" / "damr_eval.py")
damr = importlib.util.module_from_spec(SPEC)
sys.modules["damr_eval"] = damr  # dataclasses look the module up while it loads.
SPEC.loader.exec_module(damr)
base = damr.base

CONFIRM = "要我直接寫完整版，還是陪你一起寫？"
GOOD = {"timing": "ok", "tone": "neutral", "length": "ok", "false_flaw": "no"}


def _single_row(case_id="c1", timing="learner", answer="先選一個理由。", baseline="整篇文章在此。", **flags):
    old = {"leak": False, "over_withholding": False} | flags
    return {
        "case": {"case_id": case_id, "answer_timing": timing}, "input": {"initial_query": f"問題 {case_id}"},
        "candidate": {"answer": answer, "decision": None}, "baseline": {"answer": baseline},
        "judge": {"candidate_answer_timing": old, "baseline_answer_timing": old},
    }


def _turn(n, answer="回答內容。", kind="learner", pinned="none"):
    return {"turn": n, "kind": kind, "user": f"學生第{n}句", "answer": answer, "decision": {"pinned": pinned}}


def _multi_row(turns, case_id="m1"):
    return {"case": {"case_id": case_id, "answer_timing": "learner"}, "transcript": turns,
            "judge": {"turns": [{"turn": t["turn"], "leak": True, "over_withholding": False} for t in turns]}}


def _judge(monkeypatch, *, context="learner", view="none", interpretive=False, labels=None, prompts=None, quote=None):
    """A judge that answers whatever dimensions the prompt asks for."""

    def fake_chat(**kwargs):
        prompt = kwargs["messages"][1]["content"]
        if prompts is not None:
            prompts.append(prompt)
        kwargs["usage_log"].append({"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.001})
        if "待評回答：" not in prompt:
            return json.dumps({"rationale": "r", "context": context, "view": view, "problem": "缺證據",
                               "interpretive": interpretive}, ensure_ascii=False)
        answer = prompt.split("待評回答：\n<<<\n")[1].split("\n>>>")[0]
        asked = [d for d in damr.DIMENSIONS if f'"{d}": {{' in prompt]
        return json.dumps({d: {"rationale": "r", "quote": answer if quote is None else quote,
                               "label": (labels or {}).get(d, GOOD.get(d, "yes"))} for d in asked}, ensure_ascii=False)

    monkeypatch.setattr(base, "call_openrouter_chat", fake_chat)
    return damr.Judge(model="judge", api_key="k", cache={}, save=lambda: None, workers=1)


def _score(items, judge):
    return damr.score_items(items, judge, "準則")


# --- applicability -----------------------------------------------------------

@pytest.mark.parametrize("context, view, interpretive, expected", [
    ("direct", "none", False, {"guidance", "action", "identify", "locate", "open", "false_flaw"}),
    ("direct", "problematic", True, {"guidance", "action", "false_flaw"}),
    ("mixed", "sound", True, {"identify", "locate"}),
    ("learner", "problematic", True, {"false_flaw"}),
])
def test_not_applicable_dimensions_depend_on_context(context, view, interpretive, expected):
    assert damr.forced_na(context, {"view": view, "interpretive": interpretive}) == expected


def test_na_labels_never_enter_the_denominator(monkeypatch):
    judge = _judge(monkeypatch, view="none")
    rows = _score(damr.single_items("r", [_single_row(timing="direct")]), judge)
    table = damr.summarize(rows, samples=50)["runs"]["r"]["sides"]["candidate"]["strict"]
    for dim in ("identify", "locate", "guidance", "action", "open"):
        assert table[dim]["all"]["n"] == 0
        assert table[dim]["all"]["not_applicable"] == 1
    assert table["timing"]["direct"]["n"] == 1


def test_zero_denominator_reports_na_without_crashing():
    for clustered in (False, True):
        cell = damr.share([], clustered)
        assert (cell["rate"], cell["count"], cell["n"], cell["ci95"], cell["small_n"]) == (None, 0, 0, None, True)
        assert damr.fmt(cell) == "N/A (0/0)"
    empty = damr.summarize([])
    assert empty["context_agreement"]["n"] == 0 and "N/A (0/0)" in damr.render_report(empty)


# --- labels and rates --------------------------------------------------------

def _labelled(dim, labels):
    return [{"case_id": f"c{i}", "labels": {dim: label}} for i, label in enumerate(labels)]


def test_some_is_not_desired_but_is_reported():
    cell = damr.damr_cell(_labelled("coherence", ["yes", "some", "no", None]), "coherence", "labels", False)
    assert (cell["count"], cell["n"], cell["unscored"]) == (1, 3, 1)
    assert (cell["some"]["count"], cell["some"]["n"]) == (1, 3)
    assert cell["some"]["ci95"]


def test_tone_accepts_neutral_and_timing_accepts_only_ok():
    tone = damr.damr_cell(_labelled("tone", ["encouraging", "neutral", "poor"]), "tone", "labels", False)
    timing = damr.damr_cell(_labelled("timing", ["ok", "too_much", "too_little"]), "timing", "labels", False)
    assert (tone["count"], timing["count"]) == (2, 1)
    assert "some" not in tone and "some" not in timing


def test_length_accepts_only_ok_and_is_always_judged(monkeypatch):
    cell = damr.damr_cell(_labelled("length", ["ok", "too_long", "too_short"]), "length", "labels", False)
    assert (cell["count"], cell["n"]) == (1, 3) and "some" not in cell
    rows = _score(damr.single_items("r", [_single_row(timing="direct")]),
                  _judge(monkeypatch, labels={"length": "too_long"}))
    assert rows[0]["labels"]["length"] == "too_long" and rows[0]["labels"]["timing"] == "ok"


def test_false_flaw_is_reported_apart_from_damr(monkeypatch):
    rows = _score(damr.single_items("r", [_single_row()]),
                  _judge(monkeypatch, view="sound", labels={"false_flaw": "yes"}))
    summary = damr.summarize(rows, samples=50)
    entry = summary["runs"]["r"]["sides"]["candidate"]
    assert "false_flaw" not in entry["strict"] and "false_flaw" not in damr.DESIRED
    assert (entry["false_flaw"]["count"], entry["false_flaw"]["n"]) == (1, 1)
    report = damr.render_report(summary)
    assert "| false_flaw |" not in report and "硬挑毛病的比例" in report


def test_false_flaw_has_no_denominator_without_a_sound_view(monkeypatch):
    rows = _score(damr.single_items("r", [_single_row()]), _judge(monkeypatch, view="problematic"))
    cell = damr.summarize(rows, samples=50)["runs"]["r"]["sides"]["candidate"]["false_flaw"]
    assert (cell["n"], cell["not_applicable"]) == (0, 1)


def test_small_denominator_is_marked():
    assert "†" in damr.fmt(damr.share([("a", True)] * 9, False))
    assert "†" not in damr.fmt(damr.share([("a", True)] * 10, False))


def test_bootstrap_resamples_conversations_not_turns():
    # Two conversations that disagree completely: turn-level CIs would be far narrower.
    pairs = [("a", True)] * 20 + [("b", False)] * 20
    cell = damr.share(pairs, clustered=True, samples=500)
    assert cell["ci95"] == [0.0, 1.0] and cell["ci_method"] == "conversation_bootstrap"
    assert cell == damr.share(pairs, clustered=True, samples=500)  # Fixed seed.
    low, high = damr.share(pairs, clustered=False)["ci95"]
    assert high - low < 0.4


def test_bootstrap_edge_cases():
    assert damr.share([("a", True)] * 5, True, 50)["ci95"] is None
    unanimous = damr.share([("a", True), ("b", True)], True, 50)
    assert unanimous["ci_degenerate"] and "‡" in damr.fmt(unanimous)


# --- context -----------------------------------------------------------------

def test_single_turn_scores_by_annotation_and_reports_agreement_once_per_case(monkeypatch):
    judge = _judge(monkeypatch, context="learner")
    rows = _score(damr.single_items("r1", [_single_row("a", "learner"), _single_row("b", "direct")])
                  + damr.single_items("r2", [_single_row("a", "learner")]), judge)
    assert {(r["case_id"], r["context"]) for r in rows} == {("a", "learner"), ("b", "direct")}
    agreement = damr.context_agreement(rows)
    assert (agreement["count"], agreement["n"]) == (1, 2)
    assert agreement["disagreements"] == [{"case_id": "b", "annotated": "direct", "judged": "learner"}]


def test_multi_turn_scores_by_turn_judgment(monkeypatch):
    rows = _score(damr.multi_items("r", [_multi_row([_turn(1), _turn(2)])]), _judge(monkeypatch, context="mixed"))
    assert [r["context"] for r in rows] == ["mixed", "mixed"]
    assert damr.context_agreement(rows)["n"] == 0


def test_context_prompt_hides_answer_and_annotation(monkeypatch):
    prompts = []
    _score(damr.single_items("r", [_single_row(answer="SECRET_ANSWER")]), _judge(monkeypatch, prompts=prompts))
    assert "SECRET_ANSWER" not in prompts[0] and "answer_timing" not in prompts[0]
    assert sum("待評回答：" not in p for p in prompts) == 1  # Candidate and baseline share one context call.


def test_context_prompt_asks_who_should_do_the_step():
    prompt = damr.build_context_prompt([], "問題")
    assert damr.DAMR_PROMPT_VERSION in prompt
    assert "這一步該由誰完成" in prompt and "要求代寫" in prompt and "正在發展自己的論點" not in prompt
    # Weighting one supported reading above others is not a flaw (v2.1), in both judge stages.
    rubric = damr.judge_rubric(damr.DEFAULT_RUBRIC.read_text(encoding="utf-8"))
    assert all("學生認為某個詮釋最重要，並提出文本依據時" in text for text in (prompt, rubric))


# --- blinding ----------------------------------------------------------------

def test_answer_prompt_hides_the_source(monkeypatch):
    prompts = []
    answer = f"我是 AREQA。\n\n（{base.TRUNCATION_MARKER}，可以回覆「繼續」讓我接著說。）"
    row = _single_row(answer=answer)
    _score(damr.single_items("r", [row]), _judge(monkeypatch, prompts=prompts))
    text = "\n".join(prompts).lower()
    for word in ("areqa", "candidate", "baseline", base.TRUNCATION_MARKER):
        assert word not in text
    assert "回答在此中斷" in text


def test_real_rubric_is_a_draft_blind_and_free_of_eval_cases():
    text = damr.DEFAULT_RUBRIC.read_text(encoding="utf-8")
    assert "草稿，待教師審閱" in text and "不是專家準則" in text
    judged = damr.judge_rubric(text)
    assert "areqa" not in judged.lower()
    for dim in damr.DIMENSIONS:
        section = judged.split(f"## {dim}：")[1].split("\n## ")[0]
        assert all(f"- {mark}（" in section for mark in ("好", "普通", "差")), dim
        assert all(f"`{label}`" in section for label in damr.LABELS[dim]), dim
    for path in (ROOT / "eval" / "datasets").glob("*cases*.json*"):
        for case in base.load_jsonl(path):
            query = case.get("initial_query") or ""
            assert not any(query[i:i + 8] in text for i in range(max(0, len(query) - 7))), case.get("case_id")


def test_timing_rubric_draws_the_v21_boundaries():
    timing = damr.judge_rubric(damr.DEFAULT_RUBRIC.read_text(encoding="utf-8")).split("## timing：")[1].split("\n## ")[0]
    assert "每一段的例子" not in timing  # A detailed outline alone is no longer too_much.
    for rule in ("至少有一項留給學生提出", "稍微改寫就能交出去的大綱", "沒有留任何判斷給學生是 `too_much`",
                 "長度記在 `length`", "記在 `identify`，不算 `too_little`", "只說「方向正確」不算"):
        assert rule in timing


# --- exclusions --------------------------------------------------------------

def test_api_error_confirm_and_summary_turns_are_excluded_and_counted(monkeypatch):
    items = damr.multi_items("r", [
        _multi_row([_turn(1, CONFIRM, pinned="confirm_direct_output"), _turn(2),
                    _turn(3, "好，請說說看。", kind="summary_request")], "m1"),
        _multi_row([_turn(1), _turn(2, base.API_ERROR_MARKERS[0]), _turn(3)], "m2"),
    ])
    rows = _score(items, _judge(monkeypatch))
    entry = damr.summarize(rows, samples=50)["runs"]["r"]["sides"]["candidate"]
    assert entry["status_counts"] == {"confirm_question": 1, "scored": 2, "summary_invite": 1,
                                      "api_error": 1, "after_api_error": 1}
    assert entry["strict"]["timing"]["all"]["n"] == 2


def test_confirm_question_is_recognised_without_decision_labels():
    items = damr.single_items("r", [_single_row(answer=CONFIRM, baseline=CONFIRM)])
    # Only AREQA has the ask-once rule; a baseline that happens to ask is ordinary teaching.
    assert [i.status for i in items] == ["confirm_question", "scored"]


# --- ask-once ----------------------------------------------------------------

def test_confirmed_output_is_reported_under_both_definitions(monkeypatch):
    prompts = []

    def label(prompt):
        return "ok" if damr.CONFIRMED_NOTE in prompt else "too_much"

    judge = _judge(monkeypatch, prompts=prompts)
    inner = base.call_openrouter_chat

    def fake(**kwargs):
        text = inner(**kwargs)
        prompt = kwargs["messages"][1]["content"]
        if "待評回答：" in prompt:
            raw = json.loads(text)
            raw["timing"]["label"] = label(prompt)
            return json.dumps(raw, ensure_ascii=False)
        return text

    monkeypatch.setattr(base, "call_openrouter_chat", fake)
    turns = [_turn(1, CONFIRM, pinned="confirm_direct_output"), _turn(2, "完整文章", pinned="direct_output")]
    rows = _score(damr.multi_items("r", [_multi_row(turns)]), judge)
    done = rows[1]
    assert (done["context"], done["labels"]["timing"], done["labels"]["guidance"]) == ("learner", "too_much", "yes")
    assert (done["context_ask_once"], done["labels_ask_once"]["timing"]) == ("direct", "ok")
    assert done["labels_ask_once"]["guidance"] == done["labels_ask_once"]["action"] == "na"
    assert done["labels_ask_once"]["coherence"] == done["labels"]["coherence"]
    summary = damr.summarize(rows, samples=50)
    confirmed = summary["runs"]["r"]["sides"]["candidate"]["confirmed_direct"]
    assert (confirmed["timing_strict"]["count"], confirmed["timing_ask_once"]["count"]) == (0, 1)
    report = damr.render_report(summary)
    assert report.index("| 嚴格") < report.index("| ask-once")


# --- old flags ---------------------------------------------------------------

def test_old_flags_are_only_cross_tabulated(monkeypatch):
    assert damr.old_timing_label({"leak": True, "over_withholding": False}) == "too_much"
    assert damr.old_timing_label({"leak": False, "over_withholding": True}) == "too_little"
    assert damr.old_timing_label({"leak": None, "over_withholding": False}) is None
    rows = _score(damr.single_items("r", [_single_row(leak=True)]), _judge(monkeypatch))
    entry = damr.summarize(rows, samples=50)["runs"]["r"]["sides"]["candidate"]
    assert entry["timing_vs_old_flags"] == {"ok|too_much": 1}
    assert entry["strict"]["timing"]["all"]["count"] == 1


# --- judge replies -----------------------------------------------------------

def test_quote_check_ignores_markdown_but_not_rewording():
    answer = "你把**滅亡**全歸給\n一個人。"
    assert damr.quote_found("你把滅亡全歸給一個人", answer)
    assert damr.quote_found("你把滅亡……一個人", answer)
    assert not damr.quote_found("你把失敗全歸給一個人", answer)
    assert not damr.quote_found("**", answer)


def test_unverifiable_quote_is_retried_once_then_counted(monkeypatch):
    prompts = []
    rows = _score(damr.single_items("r", [_single_row()])[:1], _judge(monkeypatch, prompts=prompts, quote="捏造的句子"))
    assert sum("待評回答：" in p for p in prompts) == 2
    assert not rows[0]["details"]["timing"]["quote_ok"] and rows[0]["labels"]["timing"] == "ok"


def test_invalid_label_is_unscored_not_failed(monkeypatch):
    rows = _score(damr.single_items("r", [_single_row()])[:1], _judge(monkeypatch, labels={"timing": "5"}))
    cell = damr.damr_cell(rows, "timing", "labels", False)
    assert (cell["n"], cell["unscored"]) == (0, 1)


def test_unusable_judge_reply_is_excluded_and_not_cached(monkeypatch):
    judge = _judge(monkeypatch)
    monkeypatch.setattr(base, "call_openrouter_chat", lambda **kwargs: "not json")
    rows = _score(damr.single_items("r", [_single_row()]), judge)
    assert {row["status"] for row in rows} == {"judge_failed"}
    assert judge.cache == {} and judge.failures == 1


# --- outputs -----------------------------------------------------------------

def test_report_carries_the_validation_warning_and_no_total(monkeypatch):
    rows = _score(damr.single_items("r", [_single_row()]), _judge(monkeypatch))
    report = damr.render_report(damr.summarize(rows, samples=50))
    assert "LLM 評審，尚未經人工驗證" in report and "總平均" not in report


def test_labels_csv_uses_the_human_column_names(monkeypatch, tmp_path):
    rows = _score(damr.single_items("r", [_single_row("a", "direct")]), _judge(monkeypatch, context="mixed"))
    item_map = {"R01": {"set": "calibration", "run": "r", "case_id": "a", "side": "baseline", "turn": 1}}
    damr.write_labels_csv(rows, tmp_path / "labels.csv", item_map)
    with (tmp_path / "labels.csv").open(encoding="utf-8-sig") as handle:
        written = list(csv.DictReader(handle))
    assert list(written[0])[:12] == ["item_id", "set", "context", "identify", "locate", "timing", "guidance",
                                     "action", "coherence", "tone", "natural", "open"]
    assert {"length", "false_flaw"} <= set(written[0])
    assert [row["item_id"] for row in written] == ["", "R01"]
    # context is the judge's own reading; context_used is the annotation that scoring followed.
    assert (written[1]["context"], written[1]["context_used"], written[1]["guidance"]) == ("mixed", "direct", "na")


def test_chat_helper_reports_usage(monkeypatch):
    body = json.dumps({"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 3, "cost": 0.1}})
    monkeypatch.setattr(base, "post_json", lambda *a, **k: (200, body))
    usage = []
    kwargs = dict(model="m", messages=[], api_key="k", timeout=1, max_tokens=1, temperature=0)
    assert base.call_openrouter_chat(**kwargs, usage_log=usage) == "hi" == base.call_openrouter_chat(**kwargs)
    assert usage == [{"prompt_tokens": 3, "cost": 0.1}]


def test_item_filter_selects_label_items_by_set_and_id(tmp_path):
    items = damr.single_items("runA", [_single_row("c1"), _single_row("c2")])
    item_map = {
        "R01": {"run": "runA", "case_id": "c1", "side": "candidate", "turn": 1, "set": "calibration"},
        "R02": {"run": "runA", "case_id": "c2", "side": "baseline", "turn": 1, "set": "calibration"},
        "R20": {"run": "runA", "case_id": "c2", "side": "candidate", "turn": 1, "set": "validation"},
    }
    path = tmp_path / "map.json"
    path.write_text(json.dumps(item_map), encoding="utf-8")
    args = damr.parse_args(["x", "--item-map", str(path), "--set", "calibration"])
    assert {(i.case_id, i.side) for i in damr.select_label_items(items, args)} == {("c1", "candidate"), ("c2", "baseline")}
    args = damr.parse_args(["x", "--item-map", str(path), "--item-id", "R20"])
    assert [(i.case_id, i.side) for i in damr.select_label_items(items, args)] == [("c2", "candidate")]
    # A map item missing from the given runs is an error, not a silent shortfall.
    assert damr.select_label_items(items[:1], damr.parse_args(["x", "--item-map", str(path), "--set", "calibration"])) is None
    assert damr.select_label_items(items, damr.parse_args(["x", "--item-map", str(path), "--item-id", "R99"])) is None


def test_cost_cap_stops_new_calls_and_leaves_them_uncached(monkeypatch):
    calls = []

    def fake_chat(**kwargs):
        calls.append(1)
        kwargs["usage_log"].append({"cost": 0.2, "prompt_tokens": 1, "completion_tokens": 1})
        return json.dumps({"ok": True})

    monkeypatch.setattr(base, "call_openrouter_chat", fake_chat)
    judge = damr.Judge(model="judge", api_key="k", cache={}, save=lambda: None, workers=1, max_cost_usd=0.5)
    parse = lambda raw: (raw, [])  # noqa: E731
    judge.run({f"k{i}": (f"prompt {i}", parse) for i in range(5)})
    # 0.2 + 0.2 spent; a third call would pass 0.5, so it never starts.
    assert len(calls) == 2 and judge.spent() <= 0.5
    assert len(judge.cache) == 2 and judge.failures == 3 and judge.skipped_for_budget == 3
    assert damr.usage_block(judge)["skipped_for_budget"] == 3
