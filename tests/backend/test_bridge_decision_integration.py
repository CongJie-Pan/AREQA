"""Integration and regression tests for the Bridge A→B→C decision.

Integration: classifier → guardrails → answer-prompt block with a mock model
client, plus the PDF turn path (EDF + paper-intent decision merge).
Regression: with ENABLE_BRIDGE_DECISION=false the classifier prompt and the
answer-prompt block are byte-identical to the pre-Bridge output, captured in
``fixtures/bridge_flag_off_golden.json`` before the change.
"""

import json
import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import config as runtime_config
from services.conversation.answer_style import evidence_mode_overlays, learning_technique_overlays
from services.conversation.context_instructions import _response_policy_instruction
from services.query_policy.attachment_turn_policy import classify_attachment_turn_policy
from services.query_policy.classifier import classify_response_policy_impl
from services.query_policy.models import (
    AnswerDepth,
    AttachmentTask,
    EvidenceMode,
    FollowupMode,
    LearnerDiagnosis,
    LearningMode,
    LearningTechnique,
    PedagogicalAction,
    ResponsePolicy,
    ResponseStructure,
    ResponseTone,
    TaskIntent,
    TeachingIntention,
    default_response_policy,
)

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "bridge_flag_off_golden.json").read_text())
ENUMS = {
    "task_intent": TaskIntent,
    "answer_depth": AnswerDepth,
    "tone": ResponseTone,
    "structure": ResponseStructure,
    "followup_mode": FollowupMode,
    "learning_mode": LearningMode,
    "pedagogical_action": PedagogicalAction,
    "learning_technique": LearningTechnique,
    "evidence_mode": EvidenceMode,
}
BASE = {
    "task_intent": "ANSWER_EXAM",
    "answer_depth": "SCAFFOLDED",
    "tone": "TUTORING",
    "structure": "STEP_BY_STEP",
    "followup_mode": "REQUIRED",
    "learning_mode": "PRACTICE",
    "pedagogical_action": "HINT",
    "legacy_policy": "PROBE_UNDERSTANDING",
}


def _client(payload, finish_reason="stop"):
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)]
        )
    )
    return client


@pytest.fixture
def flag(monkeypatch):
    def set_flag(value: bool):
        monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", value)

    set_flag(True)
    return set_flag


async def _turn(payload, user_msg):
    policy = await classify_response_policy_impl(_client(payload), "m", user_msg, [])
    return policy, _response_policy_instruction(policy, {})


def _decision_line(instruction):
    return next((line for line in instruction.splitlines() if line.startswith("- 決策說明：")), None)


@pytest.mark.asyncio
async def test_practice_attempt_with_confusion_flows_into_answer_prompt(flag):
    payload = dict(BASE, learner_diagnosis="CONCEPT_CONFUSION", intention="CORRECT_MISCONCEPTION", decision_reason="混淆質量與重量")
    policy, instruction = await _turn(payload, "我覺得月球上重量不變，因為質量不變")
    assert (policy.learner_diagnosis, policy.pedagogical_action, policy.intention) == (
        LearnerDiagnosis.CONCEPT_CONFUSION,
        PedagogicalAction.HINT,
        TeachingIntention.CORRECT_MISCONCEPTION,
    )
    assert _decision_line(instruction) == (
        "- 決策說明：學生目前的狀態：混淆或誤用了某個概念、定義或規則。"
        "本輪請給一個最小充分提示，目的是釐清並修正特定誤解。（理由：混淆質量與重量）"
    )


@pytest.mark.asyncio
async def test_reference_lookup_misdiagnosed_not_sure_still_gets_direct_answer(flag):
    payload = {
        "task_intent": "GENERAL_QA",
        "answer_depth": "DIRECT",
        "tone": "PLAIN",
        "structure": "SHORT",
        "followup_mode": "OPTIONAL",
        "learning_mode": "REFERENCE",
        "pedagogical_action": "ANSWER",
        "legacy_policy": "NORMAL",
        "learner_diagnosis": "NOT_SURE",
        "intention": "PROVIDE_INFO",
    }
    policy, instruction = await _turn(payload, "光合作用的定義")
    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert policy.pedagogical_action is PedagogicalAction.ANSWER
    assert policy.intention is TeachingIntention.PROVIDE_INFO
    assert _decision_line(instruction) == "- 決策說明：本輪請直接回答問題，目的是提供學生需要的資訊。"


@pytest.mark.asyncio
async def test_not_sure_in_learn_mode_becomes_diagnostic_question(flag):
    payload = dict(BASE, task_intent="EXPLAIN_TEXT", learning_mode="LEARN", pedagogical_action="EXPLAIN_PREREQ",
                   learner_diagnosis="NOT_SURE", intention="BUILD_UNDERSTANDING")
    policy, instruction = await _turn(payload, "所以是這樣嗎？好像跟上次說的差不多")
    assert policy.pedagogical_action is PedagogicalAction.DIAGNOSTIC_QUESTION
    assert policy.intention is TeachingIntention.DIAGNOSE
    assert "pedagogical_action: DIAGNOSTIC_QUESTION" in instruction
    assert _decision_line(instruction) == (
        "- 決策說明：學生目前的狀態：有嘗試作答，但目前無法判斷理解狀態。"
        "本輪請問一個診斷性問題，目的是找出學生的理解狀況或錯誤來源。"
    )


@pytest.mark.asyncio
async def test_flag_off_turn_has_no_bridge_sentence(flag):
    flag(False)
    payload = dict(BASE, learner_diagnosis="GUESS", intention="DIAGNOSE", decision_reason="猜的")
    policy, instruction = await _turn(payload, "應該是 C 吧")
    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert _decision_line(instruction) is None


@pytest.mark.asyncio
async def test_text_overrides_win_over_bridge_and_clear_reason(flag):
    payload = dict(BASE, learner_diagnosis="NOT_SURE", decision_reason="模型理由")
    policy, instruction = await _turn(payload, "心理學主要學什麼？")
    assert policy.learning_mode is LearningMode.REFERENCE
    assert policy.pedagogical_action is PedagogicalAction.ANSWER
    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    assert policy.intention is TeachingIntention.PROVIDE_INFO
    assert policy.decision_reason == ""
    assert "模型理由" not in instruction


@pytest.mark.asyncio
async def test_pdf_turn_keeps_bridge_fields_through_edf_intent_merge(flag, caplog):
    caplog.set_level(logging.DEBUG)
    teaching = replace(
        default_response_policy(),
        learning_mode=LearningMode.PRACTICE,
        pedagogical_action=PedagogicalAction.FEEDBACK,
        learner_diagnosis=LearnerDiagnosis.WEAK_EVIDENCE,
        intention=TeachingIntention.ELICIT_REASONING,
        decision_reason="理由標記PDF",
    )

    async def post(*_args, **_kwargs):
        return {"answers": {"paper_intent": {"choice": "overview"}}}

    client = MagicMock()
    client.with_options.return_value = SimpleNamespace(post=AsyncMock(side_effect=post))
    policy = await classify_attachment_turn_policy(
        client,
        dialogue_classifier=AsyncMock(return_value=teaching),
        dialogue_model="edf-model",
        message="帶我看這篇論文",
        messages=[{"role": "user", "content": "帶我看這篇論文"}],
        pdf_attachment_count=1,
        conversation_id="conv-bridge",
    )
    assert policy.attachment_task is AttachmentTask.PAPER_AUTO_EXPLAIN
    assert policy.learner_diagnosis is LearnerDiagnosis.WEAK_EVIDENCE
    assert policy.intention is TeachingIntention.ELICIT_REASONING
    assert policy.decision_reason == "理由標記PDF"
    assert "理由標記PDF" not in caplog.text


# --- Regression: flag off is byte-identical to the pre-Bridge output ---


@pytest.mark.asyncio
@pytest.mark.parametrize("golden", GOLDEN["classifier"], ids=lambda g: g["case"]["user_msg"][:12])
async def test_flag_off_classifier_prompt_matches_pre_bridge_golden(flag, golden):
    flag(False)
    case = golden["case"]
    client = _client("not-json")
    await classify_response_policy_impl(
        client,
        "m",
        case["user_msg"],
        case["history"],
        has_pdf_attachment=case["pdf"],
        pdf_attachment_count=case["count"],
    )
    kwargs = client.chat.completions.create.await_args_list[0].kwargs
    assert kwargs["messages"][1]["content"] == golden["prompt"]
    assert kwargs["max_tokens"] == golden["max_tokens"]


@pytest.mark.parametrize("name", sorted(GOLDEN["instruction"]))
def test_flag_off_answer_instruction_matches_pre_bridge_golden(flag, name):
    flag(False)
    golden = GOLDEN["instruction"][name]
    policy = ResponsePolicy(**{key: ENUMS[key](value) for key, value in golden["policy"].items()})
    policy = replace(policy, learner_diagnosis=LearnerDiagnosis.GUESS, decision_reason="不應出現")
    rendered = _response_policy_instruction(policy, {}, learning_technique_overlays(), evidence_mode_overlays())
    assert rendered == golden["text"]


@pytest.mark.parametrize("name", sorted(GOLDEN["instruction"]))
def test_flag_on_answer_instruction_only_adds_the_decision_line(flag, name):
    golden = GOLDEN["instruction"][name]
    policy = ResponsePolicy(**{key: ENUMS[key](value) for key, value in golden["policy"].items()})
    rendered = _response_policy_instruction(policy, {}, learning_technique_overlays(), evidence_mode_overlays())
    line = _decision_line(rendered)
    assert line is not None
    assert rendered.replace("\n" + line, "", 1) == golden["text"]
