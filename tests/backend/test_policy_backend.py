"""Decision-model teaching decision, Bridge two-call order, and the gemini / decision backends."""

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
               "visual_support": "NONE", "evidence_mode": "NONE", "learning_technique": "NONE",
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

    decision = await classify_teaching_decision(client, "x" * 5000, "y" * 900)

    client.with_options.assert_called_once_with(max_retries=0)
    post = client.with_options.return_value.post
    assert post.await_args.args == (DECISIONS_ENDPOINT,)
    body = post.await_args.kwargs["body"]
    assert body["model"] == runtime_config.settings.model_decision == "google/gemini-decision-2"
    assert body["state"] == {"latest_user_message": "x" * 4000, "previous_topic": "y" * 500}
    assert set(body["questions"]) == set(QUESTIONS)
    assert decision.learning_mode == "PRACTICE"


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


@pytest.mark.asyncio
async def test_decision_backend_bridge_second_call_failure_fails_soft(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "decision")
    client = _decision_client(teaching_move="PRACTICE_ANSWER")

    result = await classify_with_backend(AsyncMock(), client, "hi", [])

    assert client.with_options.return_value.post.await_count == 2
    assert result.pedagogical_action is default_response_policy().pedagogical_action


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
