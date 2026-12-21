"""Decision-model teaching decision, Bridge two-call order, and the gemini / decision backends."""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

import config as runtime_config
from services.query_policy import policy_backend
from services.query_policy.models import (
    AnswerDepth,
    FollowupMode,
    LearningMode,
    PedagogicalAction,
    ResponseStructure,
    ResponseTone,
    TaskIntent,
    VisualReason,
    VisualSupport,
    default_response_policy,
)
from services.query_policy.decisions_api import DECISIONS_ENDPOINT
from services.query_policy.models import LearnerDiagnosis, TeachingIntention
from services.query_policy.policy_backend import classify_with_backend
from services.query_policy.teaching_decision import (
    DIAGNOSIS_QUESTION,
    INTENTION_QUESTION,
    QUESTIONS,
    TEACHING_MOVES,
    TeachingDecision,
    bounded_context,
    classify_teaching_decision,
    policy_from_decision,
    previous_turn,
)

SECRET = "PRIVATE_LEARNER_TEXT"


def _decision(move="PRACTICE_HINT", intent="ANSWER_EXAM", depth="SCAFFOLDED", visual="NONE", evidence="NONE", technique="NONE"):
    return TeachingDecision(move, intent, depth, visual, evidence, technique)


def _decision_client(**overrides):
    """A client whose decision model answers whichever questions each call asks."""

    answers = {"teaching_move": "PRACTICE_HINT", "task_intent": "ANSWER_EXAM", "answer_depth": "DIRECT",
               "visual_support": "NONE", "evidence_mode": "NONE", "learning_technique": "NONE", "direct_output": "NONE",
               "learner_diagnosis": "PARTIAL", "intention": "HINT_AT_GAP", **overrides}

    async def post(*_args, body, **_kwargs):
        return {"answers": {name: {"choice": answers[name]} for name in body["questions"]}}

    client = MagicMock()
    client.with_options.return_value.post = AsyncMock(side_effect=post)
    return client


@pytest.fixture(autouse=True)
def bridge_off(monkeypatch):
    """Most tests pin the single-call path; Bridge tests turn it on explicitly."""

    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", False)


@pytest.mark.parametrize("move", sorted(TEACHING_MOVES))
def test_every_offered_move_maps_to_a_coherent_policy(move):
    policy = policy_from_decision(_decision(move=move))

    mode, action = move.split("_", 1)
    assert (policy.learning_mode.value, policy.pedagogical_action.value) == (mode, action)
    if mode == "PRACTICE":
        assert policy.pedagogical_action is not PedagogicalAction.ANSWER
        assert policy.followup_mode is FollowupMode.REQUIRED
        assert policy.legacy_policy == "PROBE_UNDERSTANDING"


def test_reference_direct_answers_plainly_and_briefly():
    policy = policy_from_decision(_decision(move="REFERENCE_ANSWER", intent="GENERAL_QA", depth="DIRECT"))

    assert (policy.tone, policy.structure, policy.followup_mode) == (ResponseTone.PLAIN, ResponseStructure.SHORT, FollowupMode.OPTIONAL)
    assert policy.legacy_policy == "NORMAL"


@pytest.mark.parametrize(("intent", "structure", "tone"), [
    ("WRITE_NOTE", ResponseStructure.NOTE_DRAFT, ResponseTone.TUTORING),
    ("DISCUSS_IDEA", ResponseStructure.ARGUMENT, ResponseTone.ANALYTICAL),
    ("EXPLAIN_TEXT", ResponseStructure.STEP_BY_STEP, ResponseTone.PLAIN),
])
def test_task_intent_shapes_structure_and_tone(intent, structure, tone):
    policy = policy_from_decision(_decision(move="LEARN_EXPLAIN_PREREQ", intent=intent))

    assert (policy.task_intent, policy.structure, policy.tone) == (TaskIntent(intent), structure, tone)


@pytest.mark.parametrize(("visual", "move", "reason"), [
    ("REQUIRED", "LEARN_EXPLAIN_PREREQ", VisualReason.EXPLICIT_VISUAL_REQUEST),
    ("OPTIONAL", "LEARN_EXPLAIN_PREREQ", VisualReason.KNOWLEDGE_EXPLANATION),
    ("OPTIONAL", "PRACTICE_HINT", VisualReason.ANSWER_SEEKING),
    ("NONE", "LEARN_EXPLAIN_PREREQ", VisualReason.NOT_NEEDED),
])
def test_visual_reason_follows_visual_support(visual, move, reason):
    policy = policy_from_decision(_decision(move=move, visual=visual))

    assert (policy.visual_support, policy.visual_reason) == (VisualSupport(visual), reason)


def test_deep_learning_turn_pushes_the_limit_and_diagnostic_learn_requires_followup():
    deep = policy_from_decision(_decision(move="LEARN_MODEL_ANALOGY", intent="EXPLAIN_TEXT", depth="DEEP_DIVE"))
    diagnostic = policy_from_decision(_decision(move="LEARN_DIAGNOSTIC_QUESTION", intent="GENERAL_QA"))

    assert (deep.answer_depth, deep.legacy_policy) == (AnswerDepth.DEEP_DIVE, "PUSH_LIMIT")
    assert diagnostic.followup_mode is FollowupMode.REQUIRED


def test_previous_turn_is_the_message_before_the_latest_user_turn():
    messages = [
        {"role": "user", "content": "old"},
        {"role": "assistant", "content": "剛給了提示"},
        {"role": "user", "content": "那下一步呢？"},
    ]

    assert previous_turn(messages) == "剛給了提示"
    assert previous_turn([{"role": "user", "content": "hi"}]) == ""


@pytest.mark.asyncio
async def test_teaching_decision_sends_only_bounded_message_and_topic():
    client = _decision_client()

    decision = await classify_teaching_decision(client, "x" * 5000, "a" * 200 + "y" * 400 + "z" * 300)

    client.with_options.assert_called_once_with(max_retries=0)
    post = client.with_options.return_value.post
    assert post.await_args.args == (DECISIONS_ENDPOINT,)
    body = post.await_args.kwargs["body"]
    assert body["model"] == runtime_config.settings.model_decision == "google/gemini-decision-2"
    assert body["state"] == {"latest_user_message": "x" * 4000, "previous_topic": "a" * 200 + "…" + "z" * 300}
    assert set(body["questions"]) == set(QUESTIONS)
    assert decision.learning_mode == "PRACTICE"


def test_bounded_context_keeps_the_closing_question_of_a_long_previous_turn():
    answer = "開頭" * 100 + "中間的說明" * 200 + "你覺得普洛斯彼羅為什麼最後選擇原諒？"

    bounded = bounded_context(answer)

    assert bounded == answer[:200] + "…" + answer[-300:]
    assert bounded.endswith("你覺得普洛斯彼羅為什麼最後選擇原諒？")
    assert len(bounded) == 501


@pytest.mark.parametrize("length", [0, 1, 499, 500])
def test_bounded_context_keeps_short_turns_unchanged(length):
    text = "字" * length

    assert bounded_context(text) == text


@pytest.mark.asyncio
async def test_bridge_steps_send_the_bounded_previous_turn(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    client = _decision_client()
    context = "說明" * 300 + "請你試著回答：這段獨白的重點是什麼？"

    await classify_teaching_decision(client, "我覺得是在講放下", context)

    for call in client.with_options.return_value.post.await_args_list:
        assert call.kwargs["body"]["state"]["previous_topic"] == bounded_context(context)
        assert call.kwargs["body"]["state"]["previous_topic"].endswith("這段獨白的重點是什麼？")


@pytest.mark.asyncio
async def test_teaching_decision_rejects_labels_that_were_not_offered():
    with pytest.raises(ValueError):
        await classify_teaching_decision(_decision_client(teaching_move="PRACTICE_ANSWER"), "hi", "")


@pytest.mark.asyncio
async def test_bridge_asks_diagnosis_first_then_move_and_intention_with_diagnosis_in_state(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    client = _decision_client(learner_diagnosis="CONCEPT_CONFUSION", intention="CORRECT_MISCONCEPTION")

    decision = await classify_teaching_decision(client, "我覺得是 B", "剛問了學生選哪個")

    first, second = (call.kwargs["body"] for call in client.with_options.return_value.post.await_args_list)
    assert set(first["questions"]) == set(DIAGNOSIS_QUESTION) | (set(QUESTIONS) - {"teaching_move"})
    assert "learner_diagnosis" not in first["state"]
    assert set(second["questions"]) == {"teaching_move"} | set(INTENTION_QUESTION)
    assert second["state"]["learner_diagnosis"].startswith("CONCEPT_CONFUSION: ")
    assert second["state"]["latest_user_message"] == "我覺得是 B"
    policy = policy_from_decision(decision)
    assert policy.learner_diagnosis is LearnerDiagnosis.CONCEPT_CONFUSION
    assert policy.intention is TeachingIntention.CORRECT_MISCONCEPTION
    assert policy.decision_reason == ""


@pytest.mark.asyncio
async def test_bridge_off_makes_one_call_with_the_original_questions():
    client = _decision_client()

    decision = await classify_teaching_decision(client, "hi", "")

    assert client.with_options.return_value.post.await_count == 1
    policy = policy_from_decision(decision)
    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert policy.intention is TeachingIntention.BUILD_UNDERSTANDING


def test_not_sure_outside_reference_becomes_a_diagnostic_question_with_followup():
    decision = TeachingDecision("LEARN_EXPLAIN_PREREQ", "EXPLAIN_TEXT", "SCAFFOLDED", "NONE", "NONE", "NONE",
                                learner_diagnosis="NOT_SURE", intention="BUILD_UNDERSTANDING")

    policy = policy_from_decision(decision)

    assert (policy.learning_mode, policy.pedagogical_action) == (LearningMode.LEARN, PedagogicalAction.DIAGNOSTIC_QUESTION)
    assert policy.intention is TeachingIntention.DIAGNOSE
    assert policy.followup_mode is FollowupMode.REQUIRED
    assert policy.legacy_policy == "PROBE_UNDERSTANDING"


def test_reference_turn_clears_any_diagnosis_and_keeps_the_direct_answer():
    decision = TeachingDecision("REFERENCE_ANSWER", "GENERAL_QA", "DIRECT", "NONE", "NONE", "NONE",
                                learner_diagnosis="NOT_SURE", intention="PROVIDE_INFO")

    policy = policy_from_decision(decision)

    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert policy.pedagogical_action is PedagogicalAction.ANSWER
    assert policy.intention is TeachingIntention.PROVIDE_INFO


def test_decision_is_the_default_backend():
    from config import Settings

    assert Settings.model_fields["policy_classifier_backend"].default == "decision"
    assert Settings.model_fields["model_decision"].default == "google/gemini-decision-2"


@pytest.mark.asyncio
async def test_gemini_backend_never_calls_the_decision_model(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "gemini")
    client = _decision_client()
    served = default_response_policy()

    result = await classify_with_backend(AsyncMock(return_value=served), client, "hi", [])

    assert result is served
    client.with_options.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["decision", "jev", "jev_shadow", "shadow", "unknown"])
async def test_decision_and_retired_backends_serve_the_decision_model(monkeypatch, backend):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", backend)
    gemini = AsyncMock()

    result = await classify_with_backend(gemini, _decision_client(), "Solve 3x + 5 = 20", [])

    gemini.assert_not_called()
    assert (result.learning_mode, result.pedagogical_action) == (LearningMode.PRACTICE, PedagogicalAction.HINT)


@pytest.mark.asyncio
async def test_decision_backend_logs_labels_only(monkeypatch, caplog):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "decision")

    with caplog.at_level(logging.INFO, logger=policy_backend.__name__):
        await classify_with_backend(AsyncMock(), _decision_client(), SECRET, [{"role": "assistant", "content": SECRET}])

    line = next(r.getMessage() for r in caplog.records if "policy.decision_selected" in r.getMessage())
    assert "model=google/gemini-decision-2 move=PRACTICE_HINT depth=DIRECT" in line
    assert "diagnosis=PARTIAL intention=HINT_AT_GAP bridge=on" in line
    assert SECRET not in caplog.text


@pytest.mark.asyncio
async def test_decision_backend_fails_soft_to_the_default_policy(monkeypatch, caplog):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "decision")
    client = MagicMock()
    client.with_options.return_value.post = AsyncMock(side_effect=RuntimeError(SECRET))

    with caplog.at_level(logging.WARNING, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, SECRET, [])

    assert result.learning_mode is LearningMode.LEARN
    assert "policy.decision_failed reason=RuntimeError bridge=off" in caplog.text
    assert SECRET not in caplog.text


def _scripted_client(*steps):
    """A client whose calls follow ``steps`` in order: an exception (raised), a delay in seconds
    (sleep, then answer), or None (answer at once). Answers cover whichever questions are asked."""

    answers = {"teaching_move": "PRACTICE_HINT", "task_intent": "ANSWER_EXAM", "answer_depth": "DIRECT",
               "visual_support": "NONE", "evidence_mode": "NONE", "learning_technique": "NONE", "direct_output": "NONE",
               "learner_diagnosis": "PARTIAL", "intention": "HINT_AT_GAP"}
    script = iter(steps)

    async def post(*_args, body, **_kwargs):
        step = next(script, None)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, (int, float)):
            await asyncio.sleep(step)
        return {"answers": {name: {"choice": answers[name]} for name in body["questions"]}}

    client = MagicMock()
    client.with_options.return_value.post = AsyncMock(side_effect=post)
    return client


def _bodies(client):
    return [call.kwargs["body"] for call in client.with_options.return_value.post.await_args_list]


@pytest.fixture
def bridge_on(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "decision")
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_timeout_ms", 1500)


@pytest.mark.asyncio
async def test_step_a_failure_retries_one_single_call_decision(bridge_on, caplog):
    client = _scripted_client(RuntimeError(SECRET))

    with caplog.at_level(logging.INFO, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, SECRET, [])

    first, retry = _bodies(client)
    assert "learner_diagnosis" in first["questions"]
    assert set(retry["questions"]) == set(QUESTIONS)
    assert (result.learning_mode, result.pedagogical_action) == (LearningMode.PRACTICE, PedagogicalAction.HINT)
    assert result.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert "bridge=on bridge_fallback=step_a" in caplog.text
    assert "policy.decision_selected" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.asyncio
async def test_step_bc_failure_retries_one_single_call_decision(bridge_on, caplog):
    # Step B/C answers a move that was never offered, which decide() rejects.
    client = _decision_client()
    calls = []
    original = client.with_options.return_value.post.side_effect

    async def post(*args, body, **kwargs):
        calls.append(body)
        reply = await original(*args, body=body, **kwargs)
        if len(calls) == 2:
            reply["answers"]["teaching_move"] = {"choice": "PRACTICE_ANSWER"}
        return reply

    client.with_options.return_value.post.side_effect = post

    with caplog.at_level(logging.INFO, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, "我覺得是 B", [])

    assert [set(body["questions"]) >= {"teaching_move"} for body in calls] == [False, True, True]
    assert set(calls[2]["questions"]) == set(QUESTIONS)
    assert "learner_diagnosis" not in calls[2]["state"]
    assert (result.learning_mode, result.pedagogical_action) == (LearningMode.PRACTICE, PedagogicalAction.HINT)
    assert "bridge=on bridge_fallback=step_bc" in caplog.text


@pytest.mark.asyncio
async def test_slow_bridge_step_times_out_and_the_retry_fits_in_the_budget(bridge_on, monkeypatch, caplog):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_timeout_ms", 700)
    # Bridge gets 700 - 400 = 300 ms; step A takes 1 s, so it times out and the retry runs.
    client = _scripted_client(1.0)

    with caplog.at_level(logging.INFO, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, "hi", [])

    assert len(_bodies(client)) == 2
    assert result.pedagogical_action is PedagogicalAction.HINT
    line = next(r.getMessage() for r in caplog.records if "policy.decision_selected" in r.getMessage())
    assert "bridge_fallback=step_a" in line
    assert float(line.rsplit("duration_ms=", 1)[1]) < 700


@pytest.mark.asyncio
async def test_no_retry_when_too_little_time_is_left(bridge_on, monkeypatch, caplog):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_timeout_ms", 400)
    monkeypatch.setattr(policy_backend, "_SINGLE_CALL_RESERVE_MS", 0)
    # Bridge uses the whole 400 ms budget, so nothing is left for a retry.
    client = _scripted_client(1.0)

    with caplog.at_level(logging.WARNING, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, "hi", [])

    assert len(_bodies(client)) == 1
    assert result.pedagogical_action is default_response_policy().pedagogical_action
    assert "policy.decision_failed reason=TimeoutError bridge=on bridge_fallback=step_a" in caplog.text


@pytest.mark.asyncio
async def test_failed_retry_falls_back_to_the_default_policy(bridge_on, caplog):
    client = _scripted_client(RuntimeError("a"), RuntimeError("b"))

    with caplog.at_level(logging.WARNING, logger=policy_backend.__name__):
        result = await classify_with_backend(AsyncMock(), client, "hi", [])

    assert len(_bodies(client)) == 2
    assert result.pedagogical_action is default_response_policy().pedagogical_action
    assert "policy.decision_failed reason=RuntimeError bridge=on bridge_fallback=step_a" in caplog.text


@pytest.mark.asyncio
async def test_successful_bridge_logs_no_fallback(bridge_on, caplog):
    with caplog.at_level(logging.INFO, logger=policy_backend.__name__):
        await classify_with_backend(AsyncMock(), _decision_client(), "hi", [])

    assert "bridge=on bridge_fallback=none" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["decision", "gemini"])
async def test_orchestration_entry_point_uses_the_configured_backend(monkeypatch, backend):
    """Integration: the orchestration classifier wrapper routes through the backend selector."""

    from services.orchestration.utils import classify_dialogue_policy

    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", backend)
    client = _decision_client()
    client.chat.completions.create = AsyncMock(side_effect=RuntimeError("gemini unavailable"))

    policy = await classify_dialogue_policy(client, "model", "Solve 3x + 5 = 20", [{"role": "user", "content": "Solve 3x + 5 = 20"}])

    if backend == "decision":
        client.chat.completions.create.assert_not_awaited()
        assert policy.pedagogical_action is PedagogicalAction.HINT
    else:
        client.with_options.assert_not_called()
        client.chat.completions.create.assert_awaited()
