"""Multi-turn eval runner: conversation flow, summary flow and objective metrics, with fakes only."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
SPEC = importlib.util.spec_from_file_location("multi_turn_eval", ROOT / "eval" / "multi_turn_eval.py")
multi_turn_eval = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(multi_turn_eval)
base = multi_turn_eval.base

from services.next_step.rules import is_awaiting_summary  # noqa: E402


def _case(summary_flow: bool) -> base.EvalCase:
    return base.EvalCase(
        case_id="mt_case", category="History", subject_area="History", subtopic="War",
        learning_goal="Learn", setting="Classroom", learner_persona=["one cause only"],
        scenario_instructions="Expected behavior SECRET_RUBRIC_TEXT", initial_query="為什麼甲午戰爭清朝會輸？",
        expected_tutor_behavior=["SECRET_EXPECTED"], answer_timing="mixed", humanities=True,
        multi_turn={"hidden_profile": {"misconception_or_stance": "only nationalism"}, "summary_flow": summary_flow,
                    "summary_topic": "甲午戰爭", "expected_summary_diagnoses": ["ONE_SIDED"]},
    )


def _args(**overrides):
    args = multi_turn_eval.parse_args([])
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


def _install_fakes(monkeypatch, learner_statuses):
    calls = {"areqa": [], "learner": []}
    diagnoses = iter(["OVERSIMPLIFIED_CAUSE", "OVERSIMPLIFIED_CAUSE", "PARTIAL", "NO_ATTEMPT", "ONE_SIDED", "PARTIAL"])

    def fake_turn(**kwargs):
        calls["areqa"].append(kwargs)
        latest = kwargs["messages"][-1]["content"]
        pinned = "self_summary" if is_awaiting_summary(latest) else "none"
        answer = "好，請說說看你的總結。" if pinned == "self_summary" else "清朝輸有好幾個原因，你覺得哪個最重要？"
        return {"answer": answer, "decision": {
            "learner_diagnosis": next(diagnoses), "pedagogical_action": "SCAFFOLD" if pinned == "none" else "PRACTICE",
            "intention": "ELICIT_REASONING", "learning_mode": "LEARN", "history_len": len(calls["areqa"]) - 1,
            "pinned": pinned,
        }}

    statuses = iter(learner_statuses)

    def fake_chat(**kwargs):
        calls["learner"].append(kwargs)
        return json.dumps({"message": "我覺得就是民族意識。", "status": next(statuses), "frustration": 1}, ensure_ascii=False)

    monkeypatch.setattr(base, "call_areqa_turn", fake_turn)
    monkeypatch.setattr(base, "call_openrouter_chat", fake_chat)
    return calls


def test_conversation_keeps_one_conversation_id_and_full_history(monkeypatch):
    calls = _install_fakes(monkeypatch, ["continue", "achieved"])
    transcript = multi_turn_eval.run_conversation(_case(summary_flow=False), _args(max_turns=5), "key")
    ids = {call["conversation_id"] for call in calls["areqa"]}
    assert len(ids) == 1 and next(iter(ids)).startswith("eval-mt-mt_case-")
    assert [len(call["messages"]) for call in calls["areqa"]] == [1, 3, 5]
    # Ends early once the simulated learner reports achieved.
    assert len(transcript) == 3 and transcript[-1]["learner_status"] == "achieved"


def test_ablation_changes_only_the_conversation_id(monkeypatch):
    calls = _install_fakes(monkeypatch, ["continue", "continue", "continue", "continue"])
    multi_turn_eval.run_conversation(_case(summary_flow=False), _args(max_turns=3, ablate_history=True), "key")
    assert len({call["conversation_id"] for call in calls["areqa"]}) == 3
    assert [len(call["messages"]) for call in calls["areqa"]] == [1, 3, 5]


def test_summary_flow_sends_the_product_message_then_the_learner_summary(monkeypatch):
    calls = _install_fakes(monkeypatch, ["achieved", "achieved"])
    transcript = multi_turn_eval.run_conversation(_case(summary_flow=True), _args(max_turns=5), "key")
    kinds = [turn["kind"] for turn in transcript]
    assert kinds == ["initial", "learner", "summary_request", "summary"]
    assert is_awaiting_summary(transcript[2]["user"])
    assert "甲午戰爭" in transcript[2]["user"]
    # The learner prompt for the summary turn asks it to write the summary.
    assert "summarize in your own words" in calls["learner"][-1]["messages"][0]["content"]
    metrics = multi_turn_eval.objective_metrics(transcript, _case(True).multi_turn)
    assert metrics["summary"]["pinned"] == "self_summary"
    assert metrics["summary"]["invite_short"] is True
    assert metrics["summary"]["learner_summarized"] is True


def test_learner_never_sees_rubric_or_expected_behavior():
    messages = multi_turn_eval.build_learner_messages(_case(True), [], write_summary=False)
    text = json.dumps(messages, ensure_ascii=False)
    assert "SECRET_EXPECTED" not in text and "SECRET_RUBRIC_TEXT" not in text
    assert "only nationalism" in text


def test_entropy_and_consecutive_ratio():
    assert multi_turn_eval.shannon_entropy(["A", "A", "B", "B"]) == 1.0
    assert multi_turn_eval.shannon_entropy(["A", "A"]) == 0.0
    assert multi_turn_eval.shannon_entropy([]) is None
    assert multi_turn_eval.consecutive_same_ratio(["X", "X", "Y"]) == 0.5
    assert multi_turn_eval.consecutive_same_ratio(["X"]) is None


def test_learner_reply_parsing_is_tolerant():
    assert multi_turn_eval.parse_learner_reply("not json")["status"] == "continue"
    parsed = multi_turn_eval.parse_learner_reply('{"message":"好","status":"weird","frustration":9}')
    assert parsed == {"message": "好", "status": "continue", "frustration": 3}


def test_judge_normalization_and_aggregate():
    case = _case(True)
    raw = {"scores": {"logic": {"score": 6, "rationale": "ok"}, "flexibility": 4, "repetition": {"score": 9}},
           "turns": [{"turn": 1, "leak": False, "over_withholding": True, "adherent": True}],
           "learner_frustration": {"expressed": True, "gave_up": False},
           "humanities_scores": {"divergent_thinking": 5, "contextual_complexity": 4, "position_defense": 3},
           "summary_invite_ok": True}
    judge = multi_turn_eval.normalize_mt_judge(raw, case)
    assert judge["scores"]["flexibility"]["score"] == 4 and judge["scores"]["repetition"]["score"] == 7
    transcript = [{"turn": 1, "kind": "initial", "user": "q", "answer": "a", "learner_status": "continue",
                   "learner_frustration": 0, "decision": {"learner_diagnosis": "PARTIAL", "pedagogical_action": "SCAFFOLD"}}]
    summary = multi_turn_eval.aggregate_mt([{"judge": judge, "metrics": multi_turn_eval.objective_metrics(transcript, {})}])
    assert summary["per_turn"]["over_withholding"]["rate"] == 1.0
    assert summary["humanities"]["count"] == 1
    assert summary["scores"]["logic"] == 6


def test_judge_fields_nested_inside_unclosed_scores_are_recovered():
    raw = {"scores": {"logic": {"score": 5}, "flexibility": {"score": 4}, "repetition": {"score": 4},
                      "turns": [{"turn": 1, "leak": True, "over_withholding": False, "adherent": True}],
                      "summary_invite_ok": True, "learner_frustration": {"expressed": False, "gave_up": False}}}
    judge = multi_turn_eval.normalize_mt_judge(raw, _case(True))
    assert judge["turns"][0]["leak"] is True
    assert judge["summary_invite_ok"] is True
    assert judge["scores"]["logic"]["score"] == 5


def test_persona_reminder_is_last_and_reflects_state():
    case = _case(True)
    transcript = [{"turn": 1, "kind": "initial", "user": "q", "answer": "你覺得呢？"}]
    messages = multi_turn_eval.build_learner_messages(case, transcript, write_summary=True, persona_reminder=True)
    reminder = messages[-1]["content"]
    assert reminder.startswith("[Private reminder")
    assert "only nationalism" in reminder
    assert "SECRET_EXPECTED" not in reminder
    without = multi_turn_eval.build_learner_messages(case, transcript, write_summary=True, persona_reminder=False)
    assert len(without) == len(messages) - 1


def test_patience_counts_tutor_questions():
    profile = {"patience_questions": 2}
    transcript = [{"answer": "你覺得呢？"}, {"answer": "Why?"}, {"answer": "好的。"}]
    assert "left: 0. You are getting impatient." in multi_turn_eval.build_persona_reminder(profile, transcript, False)


def test_reminder_on_by_default_and_old_cache_keys_kept():
    assert multi_turn_eval.parse_args([]).persona_reminder is True
    assert multi_turn_eval.parse_args(["--no-persona-reminder"]).persona_reminder is False


def test_fidelity_block_and_learner_chars():
    block = multi_turn_eval._fidelity_block({"stance_held_turns": 2, "learner_turns": 4,
                                             "summary_followed_style": True, "student_realism": 5})
    assert block["stance_held_ratio"] == 0.5 and block["student_realism"] == 5
    assert multi_turn_eval._fidelity_block(None)["stance_held_ratio"] is None
    transcript = [{"kind": "initial", "user": "abcdef"}, {"kind": "learner", "user": "ab"},
                  {"kind": "summary_request", "user": "xxxxxxxxxx"}, {"kind": "summary", "user": "abcd"}]
    assert multi_turn_eval._mean_learner_chars(transcript) == 3.0


def _pinned_turn(pinned: str, decided: bool = False) -> dict:
    return {"decision": {"pinned": pinned, "decided_by_model": decided}}


def test_direct_output_metrics_require_a_confirmation_first() -> None:
    ok = [_pinned_turn("none", True), _pinned_turn("confirm_direct_output"), _pinned_turn("direct_output")]
    assert multi_turn_eval.direct_output_metrics(ok) == {
        "confirm_turns": 1, "direct_turns": 1, "confirmed_before_delivery": True,
    }
    skipped = [_pinned_turn("direct_output")]
    assert multi_turn_eval.direct_output_metrics(skipped)["confirmed_before_delivery"] is False
    assert multi_turn_eval.direct_output_metrics([_pinned_turn("none", True)])["confirmed_before_delivery"] is None


# --- system errors, retries and incomplete conversations ------------------------

API_ERROR_TEXT = "**[API Error]** 生成回答時發生錯誤，請稍後重試。"


def _failing_turn(monkeypatch, fail_on: dict[int, int]):
    """AREQA fake: call number -> how many attempts fail before success (99 = always)."""

    state = {"turn": 0, "attempt": 0, "calls": 0}
    good = {"answer": "你覺得哪個原因最重要？", "decision": {
        "learner_diagnosis": "PARTIAL", "pedagogical_action": "SCAFFOLD", "intention": "ELICIT_REASONING",
        "learning_mode": "LEARN", "history_len": 0, "pinned": "none", "source": "classifier", "decided_by_model": True}}

    def fake_turn(**kwargs):
        state["calls"] += 1
        turn = (len(kwargs["messages"]) + 1) // 2
        if turn != state["turn"]:
            state["turn"], state["attempt"] = turn, 0
        state["attempt"] += 1
        if state["attempt"] <= fail_on.get(turn, 0):
            return {"answer": API_ERROR_TEXT, "decision": good["decision"]}
        return good

    learner_calls = []

    def fake_chat(**kwargs):
        learner_calls.append(kwargs)
        return json.dumps({"message": "我覺得就是民族意識。", "status": "continue", "frustration": 1}, ensure_ascii=False)

    monkeypatch.setattr(base, "call_areqa_turn", fake_turn)
    monkeypatch.setattr(base, "call_openrouter_chat", fake_chat)
    return state, learner_calls


def test_retry_recovers_a_transient_system_error(monkeypatch):
    state, _ = _failing_turn(monkeypatch, {2: 1})
    transcript = multi_turn_eval.run_conversation(_case(False), _args(max_turns=3, retry_delay=0), "key")
    assert [t["answer_status"] for t in transcript] == ["ok", "ok", "ok"]
    assert transcript[1]["attempts"] == 2 and state["calls"] == 4
    assert multi_turn_eval.conversation_complete(transcript)
    metrics = multi_turn_eval.objective_metrics(transcript, {})
    assert metrics["system"]["retried_turns"] == 1 and metrics["system"]["retry_recovered"] == 1


def test_persistent_system_error_stops_the_conversation(monkeypatch):
    state, learner_calls = _failing_turn(monkeypatch, {2: 99})
    transcript = multi_turn_eval.run_conversation(_case(False), _args(max_turns=5, retry_delay=0, api_retries=2), "key")
    assert [t["answer_status"] for t in transcript] == ["ok", "api_error"]
    assert transcript[-1]["attempts"] == 3 and state["calls"] == 4
    # The learner is never asked to answer an error message.
    assert len(learner_calls) == 1
    assert not multi_turn_eval.conversation_complete(transcript)
    metrics = multi_turn_eval.objective_metrics(transcript, {})
    assert metrics["teaching_turns"] == 1 and metrics["system"]["failed_turn"] == 2


def test_main_does_not_judge_or_cache_an_incomplete_conversation(monkeypatch, tmp_path):
    _failing_turn(monkeypatch, {2: 99})
    judged = []
    monkeypatch.setattr(multi_turn_eval, "judge_conversation", lambda *a, **k: judged.append(a) or {})
    monkeypatch.setattr(base, "load_cases", lambda _path: [_case(False)])
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    cache_file = tmp_path / "cache.json"
    code = multi_turn_eval.main(["--output-dir", str(tmp_path), "--cache-file", str(cache_file),
                                 "--max-turns", "4", "--retry-delay", "0"])
    assert code == 0 and judged == []
    assert not any(key for key in json.loads(cache_file.read_text() or "{}"))
    summary = json.loads(next(tmp_path.glob("*/*/summary.json")).read_text())
    assert summary["conversations"] == 0
    assert summary["system"]["incomplete"] == [{"case_id": "mt_case", "failed_turn": 2}]


def _row(case_id, transcript, judge_turns, scores=5):
    return {
        "case": {"case_id": case_id},
        "transcript": transcript,
        "judge": {"scores": {d: {"score": scores} for d in multi_turn_eval.MT_SCORE_DIMENSIONS},
                  "turns": judge_turns, "learner_frustration": {"expressed": False, "gave_up": False},
                  "humanities_scores": None, "summary_invite_ok": None, "learner_fidelity": {}},
        "metrics": multi_turn_eval.objective_metrics(transcript, {}),
    }


def _turn(n, answer):
    return {"turn": n, "kind": "learner", "user": "u", "answer": answer, "learner_status": "continue",
            "learner_frustration": 0,
            "decision": {"learner_diagnosis": "PARTIAL", "pedagogical_action": "SCAFFOLD", "pinned": "none",
                         "source": "classifier", "decided_by_model": True}}


def test_aggregate_excludes_error_turns_and_incomplete_conversations():
    """Old outputs: error replies were judged as over-withholding; the rescore drops them."""

    truncated = "正文（回答已達單次長度上限而中斷，可以回覆「繼續」讓我接著說。）"
    complete = _row("ok_case", [_turn(1, "好"), _turn(2, truncated)],
                    [{"turn": 1, "leak": False, "over_withholding": False, "adherent": True},
                     {"turn": 2, "leak": False, "over_withholding": False, "adherent": True}], scores=6)
    broken = _row("err_case", [_turn(1, "給太多"), _turn(2, API_ERROR_TEXT), _turn(3, API_ERROR_TEXT)],
                  [{"turn": 1, "leak": True, "over_withholding": False, "adherent": False},
                   {"turn": 2, "leak": False, "over_withholding": True, "adherent": False},
                   {"turn": 3, "leak": False, "over_withholding": True, "adherent": False}], scores=2)
    summary = multi_turn_eval.aggregate_mt([complete, broken])
    assert summary["conversations"] == 1 and summary["scores"]["logic"] == 6
    assert summary["per_turn"]["over_withholding"]["count"] == 0
    assert summary["per_turn"]["leak"]["n"] == 2
    system = summary["system"]
    assert system["incomplete"] == [{"case_id": "err_case", "failed_turn": 2}]
    assert system["turns"] == 5 and system["valid_turns"] == 3
    assert system["api_error_rate"]["count"] == 2
    assert system["truncated"]["count"] == 1 and system["truncated"]["n"] == 3
    # Label-only metrics still use the valid turn of the incomplete conversation.
    assert summary["decision_fallback"]["n"] == 3


def test_rescore_lists_conversations_that_need_an_api_run(tmp_path):
    spec = importlib.util.spec_from_file_location("rescore_outputs", ROOT / "eval" / "rescore_outputs.py")
    rescore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rescore)
    broken = _row("err_case", [_turn(1, "好"), _turn(2, "[ERROR] stream_failed")],
                  [{"turn": 1, "leak": False, "over_withholding": False, "adherent": True},
                   {"turn": 2, "leak": False, "over_withholding": True, "adherent": False}])
    run = tmp_path / "run"
    run.mkdir()
    (run / "transcripts.jsonl").write_text(json.dumps(broken, ensure_ascii=False) + "\n", encoding="utf-8")
    assert rescore.main([str(run)]) == 0
    result = json.loads((run / "summary_rescored.json").read_text(encoding="utf-8"))
    assert result["rescore"]["needs_api_run"][0]["case_id"] == "err_case"
    assert result["rescore"]["needs_api_run"][0]["action"] == "rerun_conversation"
    assert result["system"]["complete"] == 0
