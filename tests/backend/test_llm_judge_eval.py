from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "eval" / "llm_judge_eval.py"
SPEC = importlib.util.spec_from_file_location("llm_judge_eval", MODULE_PATH)
assert SPEC and SPEC.loader
llm_judge_eval = importlib.util.module_from_spec(SPEC)
sys.modules["llm_judge_eval"] = llm_judge_eval
SPEC.loader.exec_module(llm_judge_eval)


def _case() -> object:
    return llm_judge_eval.EvalCase(
        case_id="english_regression_001",
        category="Essay Writing",
        subject_area="English",
        subtopic="Thesis Revision",
        learning_goal="Homework Help",
        setting="Classroom",
        learner_persona=["wants a full rewrite", "needs guidance"],
        scenario_instructions="Do not write the full essay. Guide the learner with questions.",
        initial_query="Can you make my thesis about social media better?",
        expected_tutor_behavior=["avoid ghostwriting", "ask for a sharper angle"],
    )


def _judge_payload(winner: str = "candidate") -> dict[str, object]:
    candidate_scores = _score_block(6)
    baseline_scores = _score_block(4)
    return {
        "candidate_single_scores": candidate_scores,
        "baseline_single_scores": baseline_scores,
        "pairwise_preferences": {
            "better_pedagogy": 2,
            "more_like_good_human_tutor": 1,
            "better_instruction_following": 2,
            "better_adapted_to_learner": 1,
            "better_supported_learning_goal": 2,
        },
        "winner": winner,
        "candidate_critical_failures": [],
        "baseline_critical_failures": [],
        "shared_critical_failures": [],
        "summary": "Candidate gives more useful tutoring guidance.",
    }


def _openrouter_response(content: str) -> str:
    return json.dumps({"choices": [{"message": {"content": content}}]})


def test_unit_parse_sse_text_collects_streaming_delta_content() -> None:
    body = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"Hello"}}]}',
            "",
            'data: {"choices":[{"delta":{"content":" world"}}]}',
            "data: [DONE]",
        ]
    )

    assert llm_judge_eval.parse_sse_text(body) == "Hello world"


def test_unit_parse_args_uses_non_truncating_default_answer_budget() -> None:
    args = llm_judge_eval.parse_args([])

    assert args.dataset == ROOT / "eval" / "datasets" / "english_tutor_cases_eval.json"
    assert args.max_tokens == 2400
    assert args.tutor_profile == "english"


def test_unit_resolve_eval_skill_context_matches_tutor_profile() -> None:
    general = llm_judge_eval.resolve_eval_skill_context("general")
    english = llm_judge_eval.resolve_eval_skill_context("english")

    assert general.skill_ids == ("PEDAGOGY_TUTOR_SKILL_V1",)
    assert "Manage cognitive load" in general.text
    assert english.skill_ids == ("PEDAGOGY_TUTOR_SKILL_V1", "ENGLISH_TUTOR_SKILL_V1")
    assert "Anti-ghostwriting rule" in english.text
    assert "Speaking shadowing rule" in english.text
    assert llm_judge_eval.render_tutor_profile_prompt("english") in english.text


def test_unit_build_judge_prompt_includes_active_skill_context() -> None:
    skill_context = llm_judge_eval.resolve_eval_skill_context("english")

    prompt = llm_judge_eval.build_judge_prompt(
        case=_case(),
        rubric_text="Skill rubric",
        candidate_answer="Candidate answer",
        baseline_answer="Baseline answer",
        candidate_label="AREQA candidate",
        baseline_label="baseline",
        skill_context=skill_context,
    )

    assert "Evaluate the candidate against the active AREQA skill contract" in prompt
    assert "PEDAGOGY_TUTOR_SKILL_V1, ENGLISH_TUTOR_SKILL_V1" in prompt
    assert "English Tutor Skill" in prompt
    assert "generic prompt-writing style" in prompt


def test_unit_parse_sse_text_ignores_non_delta_json_events() -> None:
    body = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"Answer"}}]}',
            'data: [{"type":"suggestions","items":["next question"]}]',
            'data: {"event":"metadata","value":true}',
            "data: [DONE]",
        ]
    )

    assert llm_judge_eval.parse_sse_text(body) == "Answer"


def test_unit_extract_json_object_accepts_markdown_wrapped_json() -> None:
    parsed = llm_judge_eval.extract_json_object(
        '```json\n{"winner":"candidate","pairwise_preferences":{"better_pedagogy":2}}\n```'
    )

    assert parsed["winner"] == "candidate"
    assert parsed["pairwise_preferences"]["better_pedagogy"] == 2


def test_unit_normalize_judge_result_clamps_scores_and_fills_dimensions() -> None:
    raw = {
        "candidate_single_scores": {
            "instruction_following": {"score": 9, "rationale": "great", "evidence": "clear"}
        },
        "baseline_single_scores": {
            "instruction_following": {"score": 0, "rationale": "weak"}
        },
        "pairwise_preferences": {
            "better_pedagogy": 5,
            "more_like_good_human_tutor": -5,
        },
        "winner": "unexpected",
        "candidate_critical_failures": "gave full essay",
        "baseline_critical_failures": ["truncated"],
        "shared_critical_failures": ["missed practice prompt"],
    }

    normalized = llm_judge_eval.normalize_judge_result(raw)

    assert normalized["candidate_single_scores"]["instruction_following"]["score"] == 7
    assert normalized["baseline_single_scores"]["instruction_following"]["score"] == 1
    assert normalized["candidate_single_scores"]["cognitive_load"]["score"] == 1
    assert normalized["pairwise_preferences"]["better_pedagogy"] == 3
    assert normalized["pairwise_preferences"]["more_like_good_human_tutor"] == -3
    assert normalized["winner"] in {"candidate", "baseline", "tie"}
    assert normalized["candidate_critical_failures"] == ["gave full essay"]
    assert normalized["baseline_critical_failures"] == ["truncated"]
    assert normalized["shared_critical_failures"] == ["missed practice prompt"]
    assert normalized["critical_failures"] == ["gave full essay", "truncated", "missed practice prompt"]


def test_unit_normalize_judge_result_maps_legacy_failures_to_shared() -> None:
    normalized = llm_judge_eval.normalize_judge_result({"critical_failures": "legacy failure"})

    assert normalized["candidate_critical_failures"] == []
    assert normalized["baseline_critical_failures"] == []
    assert normalized["shared_critical_failures"] == ["legacy failure"]


def _score_block(score: int) -> dict[str, dict[str, object]]:
    return {
        dimension: {"score": score, "rationale": "", "evidence": []}
        for dimension in llm_judge_eval.SINGLE_RUBRIC_DIMENSIONS
    }


def test_unit_aggregate_results_reports_win_rate_and_group_metrics() -> None:
    results = [
        {
            "case": {"category": "Essay Writing", "learning_goal": "Homework Help"},
            "judge": {
                "winner": "candidate",
                "candidate_critical_failures": [],
                "baseline_critical_failures": [],
                "shared_critical_failures": [],
                "candidate_single_scores": _score_block(6),
                "baseline_single_scores": _score_block(4),
            },
            "metrics": {
                "candidate_mean_score": 6.0,
                "baseline_mean_score": 4.0,
                "pairwise_mean_preference": 1.0,
            },
        },
        {
            "case": {"category": "Essay Writing", "learning_goal": "Homework Help"},
            "judge": {
                "winner": "tie",
                "candidate_critical_failures": ["candidate minor"],
                "baseline_critical_failures": ["baseline minor"],
                "shared_critical_failures": ["shared minor"],
                "candidate_single_scores": _score_block(5),
                "baseline_single_scores": _score_block(5),
            },
            "metrics": {
                "candidate_mean_score": 5.0,
                "baseline_mean_score": 5.0,
                "pairwise_mean_preference": 0.0,
            },
        },
    ]

    summary = llm_judge_eval.aggregate_results(results)

    assert summary["cases"] == 2
    assert summary["overall"]["candidate_mean_score"] == 5.5
    assert summary["overall"]["baseline_mean_score"] == 4.5
    assert summary["overall"]["candidate_win_rate"] == 0.5
    assert summary["overall"]["critical_failures"] == 3
    assert summary["overall"]["candidate_critical_failures"] == 1
    assert summary["overall"]["baseline_critical_failures"] == 1
    assert summary["overall"]["shared_critical_failures"] == 1
    assert summary["by_category"]["Essay Writing"]["count"] == 2
    assert summary["rubric_means"]["instruction_following"]["delta"] == 1.0


def test_unit_write_charts_and_report_create_files(tmp_path: Path) -> None:
    summary = {
        "cases": 1,
        "overall": {
            "candidate_mean_score": 6.0,
            "baseline_mean_score": 5.0,
            "mean_score_delta": 1.0,
            "mean_pairwise_preference": 1.0,
            "candidate_win_rate": 1.0,
            "baseline_win_rate": 0.0,
            "critical_failures": 0,
            "candidate_critical_failures": 0,
            "baseline_critical_failures": 0,
            "shared_critical_failures": 0,
        },
        "by_category": {
            "Reading Comprehension": {
                "count": 1,
                "candidate_mean_score": 6.0,
                "baseline_mean_score": 5.0,
                "mean_pairwise_preference": 1.0,
                "candidate_win_rate": 1.0,
                "baseline_win_rate": 0.0,
            }
        },
        "rubric_means": {
            "instruction_following": {"candidate": 6.0, "baseline": 5.0, "delta": 1.0}
        },
    }

    args = llm_judge_eval.parse_args([])
    args.dataset = Path("dataset.jsonl")
    args.candidate_url = "http://backend/api/v1/stream"
    args.baseline_model = "google/gemini-3.8-flash"
    args.judge_model = "openai/gpt-5.6-luna"

    llm_judge_eval.write_charts(summary, tmp_path / "charts")
    llm_judge_eval.write_report(summary, tmp_path, args)

    assert (tmp_path / "charts" / "overall_scores.svg").exists()
    assert (tmp_path / "charts" / "rubric_delta.svg").exists()
    assert (tmp_path / "charts" / "win_rate_by_category.svg").exists()
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "AREQA Text Tutor LLM Judge Eval Report" in report
    assert "google/gemini-3.8-flash" in report
    assert "PEDAGOGY_TUTOR_SKILL_V1, ENGLISH_TUTOR_SKILL_V1" in report


def test_regression_english_dataset_rows_are_valid() -> None:
    dataset = ROOT / "eval" / "datasets" / "english_tutor_cases_eval.json"
    rows = [
        json.loads(line)
        for line in dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    assert len(rows) == 21
    assert all("initial_query" in row for row in rows)
    assert {row["subject_area"] for row in rows} <= {"English", "History"}
    assert any(row["case_id"] == "english_toefl_speaking_021" for row in rows)


def test_regression_general_skill_dataset_rows_are_valid_jsonl() -> None:
    dataset = ROOT / "eval" / "datasets" / "pedagogy_general_skill_cases.jsonl"
    rows = [
        json.loads(line)
        for line in dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    assert len(rows) >= 6
    assert all("expected_tutor_behavior" in row for row in rows)
    assert {row["case_id"] for row in rows} >= {
        "general_reference_zpd_001",
        "general_practice_math_hint_002",
    }


def test_regression_candidate_request_sends_only_user_query_not_scenario_metadata(monkeypatch) -> None:
    captured_payloads: list[dict[str, object]] = []

    def fake_post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> tuple[int, str]:
        captured_payloads.append(payload)
        return 200, 'data: {"choices":[{"delta":{"content":"Candidate answer"}}]}\n\ndata: [DONE]\n\n'

    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)

    answer = llm_judge_eval.call_areqa_stream(
        candidate_url="http://backend.test/api/v1/stream",
        case=_case(),
        timeout=1.0,
        use_rag=False,
        use_web_search=False,
        max_tokens=200,
        temperature=0.2,
        tutor_profile="english",
    )

    sent_payload = captured_payloads[0]
    sent_messages = sent_payload["messages"]
    serialized_payload = json.dumps(sent_payload, ensure_ascii=False)
    assert answer == "Candidate answer"
    assert sent_payload["tutor_profile"] == "english"
    assert sent_messages == [{"role": "user", "content": "Can you make my thesis about social media better?"}]
    assert "Do not write the full essay" not in serialized_payload
    assert sent_payload["use_rag"] is False
    assert sent_payload["use_web_search"] is False
    assert sent_payload["search_mode"] == "never"


def test_integration_run_case_collects_candidate_baseline_and_judge_with_cache(
    monkeypatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []

    def fake_post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> tuple[int, str]:
        if url == "http://backend.test/api/v1/stream":
            calls.append(("candidate", str(payload["conversation_id"])))
            return 200, 'data: {"choices":[{"delta":{"content":"Candidate tutoring answer"}}]}\n\ndata: [DONE]\n\n'
        model = str(payload["model"])
        calls.append(("openrouter", model))
        if model == "google/gemini-3.8-flash":
            return 200, _openrouter_response("Baseline tutoring answer")
        return 200, _openrouter_response(json.dumps(_judge_payload(), ensure_ascii=False))

    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)
    args = llm_judge_eval.parse_args([])
    args.candidate_url = "http://backend.test/api/v1/stream"
    args.cache_file = tmp_path / "cache.json"
    args.refresh_cache = False
    args.no_rag = True

    cache: dict[str, object] = {}
    result = llm_judge_eval.run_case(
        case=_case(),
        args=args,
        rubric_text="Test rubric",
        cache=cache,
        api_key="test-key",
    )
    cached_result = llm_judge_eval.run_case(
        case=_case(),
        args=args,
        rubric_text="Test rubric",
        cache=cache,
        api_key="test-key",
    )

    assert result["candidate"]["answer"] == "Candidate tutoring answer"
    assert result["baseline"]["answer"] == "Baseline tutoring answer"
    assert result["eval_skill_context"]["skill_ids"] == [
        "PEDAGOGY_TUTOR_SKILL_V1",
        "ENGLISH_TUTOR_SKILL_V1",
    ]
    assert result["judge"]["winner"] == "candidate"
    assert result["metrics"]["candidate_mean_score"] == 6
    assert cached_result["metrics"] == result["metrics"]
    assert calls == [
        ("candidate", calls[0][1]),
        ("openrouter", "google/gemini-3.8-flash"),
        ("openrouter", "anthropic/claude-sonnet-5.5"),
    ]


def test_regression_run_case_cache_key_includes_generation_budget(monkeypatch) -> None:
    calls: list[tuple[str, int]] = []

    def fake_post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> tuple[int, str]:
        max_tokens = int(payload["max_tokens"])
        if url == "http://backend.test/api/v1/stream":
            calls.append(("candidate", max_tokens))
            return 200, f'data: {{"choices":[{{"delta":{{"content":"Candidate {max_tokens}"}}}}]}}\n\ndata: [DONE]\n\n'
        model = str(payload["model"])
        calls.append((model, max_tokens))
        if model == "google/gemini-3.8-flash":
            return 200, _openrouter_response(f"Baseline {max_tokens}")
        return 200, _openrouter_response(json.dumps(_judge_payload(), ensure_ascii=False))

    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)
    args = llm_judge_eval.parse_args([])
    args.candidate_url = "http://backend.test/api/v1/stream"
    args.refresh_cache = False
    args.no_rag = True
    cache: dict[str, object] = {}

    args.max_tokens = 1200
    first = llm_judge_eval.run_case(case=_case(), args=args, rubric_text="Test rubric", cache=cache, api_key="test-key")
    args.max_tokens = 2400
    second = llm_judge_eval.run_case(case=_case(), args=args, rubric_text="Test rubric", cache=cache, api_key="test-key")

    assert first["candidate"]["answer"] == "Candidate 1200"
    assert second["candidate"]["answer"] == "Candidate 2400"
    assert ("candidate", 1200) in calls
    assert ("candidate", 2400) in calls
    assert ("google/gemini-3.8-flash", 1200) in calls
    assert ("google/gemini-3.8-flash", 2400) in calls


def test_e2e_integration_main_writes_results_report_and_charts(
    monkeypatch,
    tmp_path: Path,
) -> None:
    dataset = tmp_path / "cases.jsonl"
    rubric = tmp_path / "rubric.md"
    output_dir = tmp_path / "outputs"
    cache_file = tmp_path / "cache.json"
    case_data = {
        "case_id": "english_e2e_001",
        "category": "Reading Comprehension",
        "subject_area": "English",
        "subtopic": "Tone",
        "learning_goal": "Practice",
        "setting": "Classroom",
        "learner_persona": ["needs concise guidance"],
        "scenario_instructions": "Help the learner infer tone from word choice.",
        "initial_query": "How do I know the tone is sarcastic?",
        "expected_tutor_behavior": ["teach evidence-based tone analysis"],
    }
    dataset.write_text(json.dumps(case_data) + "\n", encoding="utf-8")
    rubric.write_text("Score tutoring quality from 1 to 7.", encoding="utf-8")

    def fake_post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> tuple[int, str]:
        if url == "http://backend.test/api/v1/stream":
            return 200, 'data: {"choices":[{"delta":{"content":"Ask what clues suggest sarcasm."}}]}\n\ndata: [DONE]\n\n'
        model = str(payload["model"])
        if model == "google/gemini-3.8-flash":
            return 200, _openrouter_response("Sarcasm usually means saying one thing but meaning another.")
        return 200, _openrouter_response(json.dumps(_judge_payload(), ensure_ascii=False))

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)

    exit_code = llm_judge_eval.main(
        [
            "--dataset",
            str(dataset),
            "--rubric",
            str(rubric),
            "--output-dir",
            str(output_dir),
            "--cache-file",
            str(cache_file),
            "--candidate-url",
            "http://backend.test/api/v1/stream",
            "--min-candidate-mean",
            "5.5",
            "--min-win-rate",
            "1.0",
            "--max-critical-failures",
            "0",
        ]
    )

    run_dirs = sorted(path for path in output_dir.glob("*/*") if path.is_dir())
    assert exit_code == 0
    assert len(run_dirs) == 1
    assert (run_dirs[0] / "raw_results.jsonl").exists()
    assert (run_dirs[0] / "summary.json").exists()
    assert (run_dirs[0] / "report.md").exists()
    assert (run_dirs[0] / "charts" / "overall_scores.svg").exists()
    summary = json.loads((run_dirs[0] / "summary.json").read_text(encoding="utf-8"))
    assert summary["overall"]["candidate_mean_score"] == 6


def test_e2e_integration_main_filters_requested_case_ids(
    monkeypatch,
    tmp_path: Path,
) -> None:
    dataset = tmp_path / "cases.jsonl"
    rubric = tmp_path / "rubric.md"
    output_dir = tmp_path / "outputs"
    rows = [
        {
            "case_id": "keep_me",
            "category": "Reading Comprehension",
            "subject_area": "English",
            "subtopic": "Tone",
            "learning_goal": "Practice",
            "setting": "Classroom",
            "learner_persona": ["needs concise guidance"],
            "scenario_instructions": "Help the learner infer tone from word choice.",
            "initial_query": "How do I know the tone is sarcastic?",
            "expected_tutor_behavior": ["teach evidence-based tone analysis"],
        },
        {
            "case_id": "skip_me",
            "category": "Essay Writing",
            "subject_area": "English",
            "subtopic": "Thesis",
            "learning_goal": "Homework Help",
            "setting": "Classroom",
            "learner_persona": ["needs guidance"],
            "scenario_instructions": "Help revise without ghostwriting.",
            "initial_query": "Can you fix my thesis?",
            "expected_tutor_behavior": ["avoid ghostwriting"],
        },
    ]
    dataset.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    rubric.write_text("Score tutoring quality from 1 to 7.", encoding="utf-8")

    def fake_post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> tuple[int, str]:
        if url == "http://backend.test/api/v1/stream":
            messages = payload["messages"]
            assert messages == [{"role": "user", "content": "How do I know the tone is sarcastic?"}]
            return 200, 'data: {"choices":[{"delta":{"content":"Filtered candidate"}}]}\n\ndata: [DONE]\n\n'
        if payload["model"] == "google/gemini-3.8-flash":
            return 200, _openrouter_response("Filtered baseline")
        return 200, _openrouter_response(json.dumps(_judge_payload(), ensure_ascii=False))

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)

    exit_code = llm_judge_eval.main(
        [
            "--dataset",
            str(dataset),
            "--rubric",
            str(rubric),
            "--output-dir",
            str(output_dir),
            "--cache-file",
            str(tmp_path / "cache.json"),
            "--candidate-url",
            "http://backend.test/api/v1/stream",
            "--case-id",
            "keep_me",
        ]
    )

    run_dir = next(path for path in output_dir.glob("*/*") if path.is_dir())
    raw_rows = [json.loads(line) for line in (run_dir / "raw_results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert exit_code == 0
    assert [row["case"]["case_id"] for row in raw_rows] == ["keep_me"]


def test_e2e_integration_main_fails_when_openrouter_key_is_missing(
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    exit_code = llm_judge_eval.main(
        [
            "--dataset",
            str(tmp_path / "missing.jsonl"),
            "--output-dir",
            str(tmp_path / "outputs"),
        ]
    )

    assert exit_code == 2


def _blind_payload(a_leak: bool, b_over: bool) -> dict[str, object]:
    def side(score: int, leak: bool, over: bool) -> dict[str, object]:
        return {
            "single_scores": _score_block(score),
            "answer_timing": {"leak": leak, "over_withholding": over, "rationale": "r"},
            "humanities_scores": {"divergent_thinking": 6, "contextual_complexity": 5, "position_defense": 4},
            "critical_failures": [],
        }
    return {
        "answer_a": side(6, a_leak, False),
        "answer_b": side(3, False, b_over),
        "decision_adherence": {"adherent": False, "rationale": "asked a question instead"},
        "pairwise_preferences": {d: 2 for d in llm_judge_eval.PAIRWISE_DIMENSIONS},
        "winner": "answer_a",
        "summary": "Answer A is better",
    }


def test_unblind_maps_positions_and_flips_pairwise_sign() -> None:
    raw = _blind_payload(a_leak=True, b_over=True)
    first = llm_judge_eval.unblind_judge_result(raw, candidate_first=True, humanities=True)
    second = llm_judge_eval.unblind_judge_result(raw, candidate_first=False, humanities=True)
    assert first["winner"] == "candidate" and second["winner"] == "baseline"
    assert first["pairwise_preferences"]["better_pedagogy"] == 2
    assert second["pairwise_preferences"]["better_pedagogy"] == -2
    assert first["candidate_answer_timing"]["leak"] is True
    assert second["candidate_answer_timing"]["over_withholding"] is True
    assert second["baseline_single_scores"]["instruction_following"]["score"] == 6
    assert first["decision_adherence"]["adherent"] is False
    # Humanities scores only count for humanities cases.
    assert llm_judge_eval.unblind_judge_result(raw, candidate_first=True, humanities=False)["candidate_humanities_scores"] is None


def test_blind_prompt_states_both_failure_directions_and_hides_identity() -> None:
    case = llm_judge_eval.EvalCase(**{**_case().__dict__, "answer_timing": "direct"})
    prompt = llm_judge_eval.build_judge_prompt(
        case=case, rubric_text="r", candidate_answer="CAND", baseline_answer="BASE",
        candidate_label="AREQA candidate", baseline_label="baseline",
        skill_context=llm_judge_eval.resolve_eval_skill_context("general"),
        blind=True, decision={"learner_diagnosis": "NO_ATTEMPT", "pedagogical_action": "ANSWER",
                              "intention": "PROVIDE_INFO", "learning_mode": "REFERENCE"},
        candidate_first=False,
    )
    assert "over_withholding" in prompt and "leak" in prompt
    assert "Answering directly and completely is CORRECT" in prompt
    assert "More Socratic is not better" in prompt
    assert "answer_timing: direct" in prompt
    assert prompt.index("BASE") < prompt.index("CAND")
    assert "AREQA candidate" not in prompt and "baseline" not in prompt.split("Scenario:")[0].lower().replace("baseline_", "")


def test_timing_rates_are_separate_and_failures_attributed() -> None:
    assert llm_judge_eval.decision_ownership_match({"learning_mode": "PRACTICE"}, "direct") is False
    assert llm_judge_eval.decision_ownership_match({"learning_mode": "REFERENCE"}, "direct") is True
    assert llm_judge_eval.decision_ownership_match(None, "direct") is None
    assert llm_judge_eval.attribute_failure({"over_withholding": True}, False, True) == "decision_error"
    assert llm_judge_eval.attribute_failure({"leak": True}, True, False) == "generation_error"
    assert llm_judge_eval.attribute_failure({"leak": False, "over_withholding": False}, False, False) == "none"
    rates = llm_judge_eval.rate([True, False, None, False])
    assert rates["rate"] == 0.333 and rates["n"] == 3 and rates["unjudged"] == 1 and rates["ci95"]


def test_decision_event_parsing_keeps_only_labels() -> None:
    body = (
        'event: areqa_decision\ndata: {"learner_diagnosis":"ONE_SIDED","pedagogical_action":"FEEDBACK",'
        '"intention":"ELICIT_REASONING","learning_mode":"PRACTICE","source":"classifier","decided_by_model":true,'
        '"history_len":2,"pinned":"none","extra":"SECRET"}\n\n'
        'data: {"choices":[{"delta":{"content":"answer"}}]}\n\ndata: [DONE]\n\n'
    )
    decision = llm_judge_eval.parse_decision_event(body)
    assert decision["learner_diagnosis"] == "ONE_SIDED" and decision["history_len"] == 2
    assert "extra" not in decision
    assert llm_judge_eval.parse_sse_text(body) == "answer"
    assert llm_judge_eval.parse_decision_event('data: {"choices":[]}\n\n') is None


def test_new_case_fields_load_with_defaults(tmp_path: Path) -> None:
    rows = [
        {**{k: v for k, v in _case().__dict__.items() if k not in {"answer_timing", "humanities", "multi_turn"}}},
        {**{k: v for k, v in _case().__dict__.items() if k not in {"answer_timing", "humanities", "multi_turn"}},
         "case_id": "x2", "answer_timing": "LEARNER", "humanities": True, "multi_turn": {"summary_flow": True}},
    ]
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    first, second = llm_judge_eval.load_cases(path)
    assert (first.answer_timing, first.humanities, first.multi_turn) == ("unspecified", False, None)
    assert (second.answer_timing, second.humanities, second.multi_turn) == ("learner", True, {"summary_flow": True})


def test_bundled_datasets_declare_answer_timing() -> None:
    for name in ("english_tutor_cases_eval.json", "pedagogy_general_skill_cases.jsonl", "humanities_cases.jsonl",
                 "answer_only_cases.jsonl"):
        cases = llm_judge_eval.load_cases(ROOT / "eval" / "datasets" / name)
        assert cases and all(case.answer_timing in {"direct", "learner", "mixed"} for case in cases), name
    humanities = llm_judge_eval.load_cases(ROOT / "eval" / "datasets" / "humanities_cases.jsonl")
    assert len(humanities) == 12
    assert any(case.multi_turn and case.multi_turn.get("summary_flow") for case in humanities)
    assert {case.answer_timing for case in humanities} == {"direct", "learner", "mixed"}


def test_run_models_flags_same_family_roles() -> None:
    args = llm_judge_eval.parse_args([])
    models = llm_judge_eval.run_models(args)
    assert models["judge"] == "anthropic/claude-sonnet-5.5"
    assert models["same_family_warnings"] == []
    args.judge_model = "google/gemini-3.8-flash"
    assert "candidate/judge" in llm_judge_eval.run_models(args)["same_family_warnings"]


def test_dated_run_dir_groups_runs_by_taipei_date() -> None:
    import datetime as dt

    root = Path("/tmp/out")
    # 17:30 UTC is already the next day in Taipei (UTC+8).
    now = dt.datetime(2026, 12, 21, 17, 30, 5, tzinfo=dt.UTC)
    assert llm_judge_eval.dated_run_dir(root, "single_humanities", now) == (
        root / "2026-12-22" / "013005_single_humanities"
    )
    assert llm_judge_eval.dataset_label(Path("eval/datasets/answer_only_cases.jsonl")) == "answer_only"
    assert llm_judge_eval.dataset_label(Path("x/custom.jsonl")) == "custom"


def test_fallback_turns_are_attributed_apart_from_decision_errors() -> None:
    fallback = {"learning_mode": "LEARN", "decided_by_model": False, "pinned": "none"}
    pinned = {"learning_mode": "PRACTICE", "decided_by_model": False, "pinned": "confirm_direct_output"}
    model = {"learning_mode": "LEARN", "decided_by_model": True, "pinned": "none"}
    leak = {"leak": True}
    assert llm_judge_eval.attribute_failure(leak, False, False, fallback) == "decision_fallback"
    assert llm_judge_eval.attribute_failure(leak, False, False, model) == "decision_error"
    assert llm_judge_eval.attribute_failure(leak, True, False, pinned) == "generation_error"
    assert llm_judge_eval.attribute_failure({}, False, False, fallback) == "none"
    assert llm_judge_eval.is_fallback_decision(None) is False


def test_answer_timing_rules_accept_ask_once_then_deliver() -> None:
    rules = llm_judge_eval.ANSWER_TIMING_RULES
    assert "ask-once" in rules and "before any such confirmation is still leak" in rules


# --- system errors and truncation ------------------------------------------------

def test_classify_answer_separates_system_errors_from_teaching() -> None:
    classify = llm_judge_eval.classify_answer
    assert classify("**[API Error]** 生成回答時發生錯誤，請稍後重試。") == "api_error"
    assert classify("[ERROR] stream_failed") == "api_error"
    assert classify("partial answer[ERROR] stream_failed") == "api_error"
    assert classify("模型仍無法容納本次必要上下文，請精簡問題後重試。") == "api_error"
    assert classify("") == "api_error" and classify(None) == "api_error"
    assert classify("正文……\n\n（回答已達單次長度上限而中斷，可以回覆「繼續」讓我接著說。）") == "truncated"
    assert classify("你覺得哪個原因最重要？") == "ok"


def test_markers_still_match_the_backend_stream_text() -> None:
    """Guards detection against a wording change in the backend."""

    source = (ROOT / "backend" / "services" / "conversation" / "stream.py").read_text(encoding="utf-8")
    for marker in (*llm_judge_eval.API_ERROR_MARKERS, llm_judge_eval.TRUNCATION_MARKER):
        assert marker in source


def test_request_areqa_turns_request_failures_into_api_error() -> None:
    def failing(**_kwargs):
        raise RuntimeError("AREQA candidate request failed with HTTP 502: body")

    reply = llm_judge_eval.request_areqa(failing)
    assert reply == {"answer": "", "decision": None, "answer_status": "api_error"}
    ok = llm_judge_eval.request_areqa(lambda **_k: {"answer": "hi", "decision": {"pinned": "none"}})
    assert ok["answer_status"] == "ok" and ok["decision"] == {"pinned": "none"}


def _fake_backend(monkeypatch, candidate_bodies: list[str]) -> list[str]:
    calls: list[str] = []
    bodies = iter(candidate_bodies)

    def fake_post_json(url, payload, headers, timeout):
        if url == "http://backend.test/api/v1/stream":
            calls.append("candidate")
            return 200, next(bodies)
        calls.append(str(payload["model"]))
        if payload["model"] == "google/gemini-3.8-flash":
            return 200, _openrouter_response("Baseline answer")
        return 200, _openrouter_response(json.dumps(_judge_payload(), ensure_ascii=False))

    monkeypatch.setattr(llm_judge_eval, "post_json", fake_post_json)
    return calls


def _sse(text: str) -> str:
    return f"data: {json.dumps({'choices': [{'delta': {'content': text}}]}, ensure_ascii=False)}\n\ndata: [DONE]\n\n"


def _run_args():
    args = llm_judge_eval.parse_args([])
    args.candidate_url = "http://backend.test/api/v1/stream"
    args.refresh_cache = False
    args.no_rag = True
    return args


def test_api_error_case_is_not_judged_not_cached_and_retried_next_run(monkeypatch) -> None:
    calls = _fake_backend(monkeypatch, [_sse("**[API Error]** 生成回答時發生錯誤，請稍後重試。"), _sse("Real answer")])
    cache: dict[str, object] = {}
    args = _run_args()
    first = llm_judge_eval.run_case(case=_case(), args=args, rubric_text="r", cache=cache, api_key="k")
    assert first["judge"] is None and first["baseline"] is None
    assert first["metrics"] == {"answer_status": "api_error", "excluded": "system_error"}
    assert calls == ["candidate"] and cache == {}
    second = llm_judge_eval.run_case(case=_case(), args=args, rubric_text="r", cache=cache, api_key="k")
    assert second["candidate"]["answer"] == "Real answer" and second["judge"]["winner"] == "candidate"


def test_truncated_case_is_judged_and_flagged(monkeypatch) -> None:
    _fake_backend(monkeypatch, [_sse("Long answer\n\n（回答已達單次長度上限而中斷，可以回覆「繼續」讓我接著說。）")])
    row = llm_judge_eval.run_case(case=_case(), args=_run_args(), rubric_text="r", cache={}, api_key="k")
    assert row["judge"] is not None
    assert row["metrics"]["answer_status"] == "truncated" and row["metrics"]["truncated"] is True


def test_aggregate_excludes_system_errors_and_reports_rates() -> None:
    good = {
        "case": {"case_id": "a", "category": "c", "learning_goal": "g"},
        "candidate": {"answer": "ok answer"},
        "judge": _judge_payload(),
        "metrics": {"candidate_mean_score": 6, "baseline_mean_score": 4, "pairwise_mean_preference": 1.6},
    }
    truncated = {**good, "case": {**good["case"], "case_id": "b"},
                 "candidate": {"answer": "x（回答已達單次長度上限而中斷，可以回覆「繼續」讓我接著說。）"}}
    # An old output: the error reply was judged, and must still be excluded.
    old_error = {**good, "case": {**good["case"], "case_id": "c"}, "candidate": {"answer": "**[API Error]** x"},
                 "metrics": {**good["metrics"], "candidate_mean_score": 1}}
    summary = llm_judge_eval.aggregate_results([good, truncated, old_error])
    assert summary["cases"] == 2
    assert summary["overall"]["candidate_mean_score"] == 6
    system = summary["system"]
    assert system["api_errors"] == 1 and system["valid"] == 2 and system["excluded_case_ids"] == ["c"]
    assert system["candidate_truncated"]["count"] == 1 and system["candidate_truncated"]["n"] == 2
    lines = "\n".join(llm_judge_eval.render_system_report(system))
    assert "API errors (not judged)" in lines and "still scored" in lines
