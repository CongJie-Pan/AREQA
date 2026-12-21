"""KELE-inspired decision changes: ONE_SIDED, the per-conversation decision
history, which policies count as model decisions, and the self-summary turn."""

import asyncio
import fnmatch
import json
import logging
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import config as runtime_config
import services.memory.store.service as mem_store_module
from services.conversation import context_instructions
from services.query_policy import decision_history, policy_backend
from services.query_policy.classifier import _BRIDGE_SCHEMA_HEAD, classify_response_policy_impl
from services.query_policy.decision_history import DecisionRecord, render_history, same_diagnosis_label
from services.query_policy.learning_guardrails import apply_self_summary_guardrail
from services.query_policy.models import (
    LEARNER_DIAGNOSIS_DEFINITIONS,
    AnswerDepth,
    LearnerDiagnosis,
    LearningMode,
    TeachingIntention,
    default_response_policy,
    response_policy_from_dict,
)
from services.next_step.rules import SUMMARY_VARIANT, NextStepCategory, build_action
from services.query_policy.teaching_decision import (
    DIAGNOSIS_QUESTION,
    QUESTIONS,
    TeachingDecision,
    classify_teaching_decision,
    policy_from_decision,
)

SECRET = "PRIVATE_LEARNER_TEXT"
SUMMARY_MESSAGE = build_action(NextStepCategory.MOVE_FORWARD, "甲午戰爭", variant=SUMMARY_VARIANT)["message"]
PARTIAL = DecisionRecord("PARTIAL", "HINT", "HINT_AT_GAP")


class FakePipeline:
    def __init__(self, redis):
        self.redis, self.ops = redis, []

    def rpush(self, key, value):
        self.ops.append(lambda: self.redis.lists.setdefault(key, []).append(value))

    def ltrim(self, key, start, end):
        def trim():
            items = self.redis.lists.get(key, [])
            self.redis.lists[key] = items[start:] if end == -1 else items[start:end + 1]
        self.ops.append(trim)

    def expire(self, key, seconds):
        self.ops.append(lambda: self.redis.ttl.__setitem__(key, seconds))

    async def execute(self):
        for op in self.ops:
            op()


class FakeRedis:
    def __init__(self):
        self.lists, self.ttl, self.data = {}, {}, {}

    def pipeline(self, transaction=True):
        return FakePipeline(self)

    async def lrange(self, key, start, end):
        return self.lists.get(key, [])[start:] if end == -1 else self.lists.get(key, [])[start:end + 1]

    async def delete(self, *keys):
        for key in keys:
            self.lists.pop(key, None)
            self.data.pop(key, None)

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def scan_iter(self, match="*", count=None):
        for key in [*self.lists, *self.data]:
            if fnmatch.fnmatchcase(key, match):
                yield key


class BrokenRedis(FakeRedis):
    async def lrange(self, *_args):
        raise ConnectionError("down")

    def pipeline(self, transaction=True):
        raise ConnectionError("down")


class SlowRedis(FakeRedis):
    async def lrange(self, *_args):
        await asyncio.sleep(1)
        return []


@pytest.fixture
def redis():
    fake = FakeRedis()
    with patch.object(decision_history, "_redis", return_value=fake):
        yield fake


@pytest.fixture
def bridge_on(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)


def _policy(diagnosis="PARTIAL", move="PRACTICE_HINT", intention="HINT_AT_GAP"):
    return policy_from_decision(TeachingDecision(move, "ANSWER_EXAM", "SCAFFOLDED", "NONE", "NONE", "NONE", diagnosis, intention))


def _decision_client(**overrides):
    answers = {"teaching_move": "PRACTICE_FEEDBACK", "task_intent": "DISCUSS_IDEA", "answer_depth": "SCAFFOLDED",
               "visual_support": "NONE", "evidence_mode": "NONE", "learning_technique": "NONE", "direct_output": "NONE",
               "learner_diagnosis": "ONE_SIDED", "intention": "ELICIT_REASONING", **overrides}

    async def post(*_args, body, **_kwargs):
        return {"answers": {name: {"choice": answers[name]} for name in body["questions"]}}

    client = MagicMock()
    client.with_options.return_value.post = AsyncMock(side_effect=post)
    return client


def _bodies(client):
    return [call.kwargs["body"] for call in client.with_options.return_value.post.await_args_list]


def _chat_client(content):
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")]
    ))
    return client


CHAT_JSON = json.dumps({
    "learner_diagnosis": "ONE_SIDED", "task_intent": "DISCUSS_IDEA", "answer_depth": "SCAFFOLDED",
    "tone": "ANALYTICAL", "structure": "ARGUMENT", "followup_mode": "REQUIRED", "learning_technique": "NONE",
    "learning_mode": "PRACTICE", "pedagogical_action": "FEEDBACK", "evidence_mode": "NONE",
    "visual_support": "NONE", "visual_reason": "NOT_NEEDED", "attachment_task": "NONE",
    "attachment_reason": "NO_ATTACHMENT", "legacy_policy": "PROBE_UNDERSTANDING",
    "intention": "ELICIT_REASONING", "decision_reason": "only one view",
})


# --- ONE_SIDED -------------------------------------------------------------

def test_one_sided_is_offered_with_boundaries_on_both_paths():
    definition = LEARNER_DIAGNOSIS_DEFINITIONS["ONE_SIDED"]
    assert "viewpoint" in definition and "OVERSIMPLIFIED_CAUSE" in definition and "WEAK_EVIDENCE" in definition
    assert "causes" in LEARNER_DIAGNOSIS_DEFINITIONS["OVERSIMPLIFIED_CAUSE"]
    assert "evidence" in LEARNER_DIAGNOSIS_DEFINITIONS["WEAK_EVIDENCE"]
    assert "ONE_SIDED" in DIAGNOSIS_QUESTION["learner_diagnosis"]["criteria"]
    assert '"ONE_SIDED"' in _BRIDGE_SCHEMA_HEAD


def test_one_sided_parses_and_unknown_falls_back():
    assert response_policy_from_dict({"learner_diagnosis": "ONE_SIDED"}).learner_diagnosis is LearnerDiagnosis.ONE_SIDED
    assert response_policy_from_dict({"learner_diagnosis": "TWO_SIDED"}).learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    policy = _policy(diagnosis="ONE_SIDED", move="PRACTICE_FEEDBACK", intention="ELICIT_REASONING")
    assert policy.learner_diagnosis is LearnerDiagnosis.ONE_SIDED
    assert policy.intention is TeachingIntention.ELICIT_REASONING


def test_one_sided_renders_in_the_answer_prompt(bridge_on):
    sentence = context_instructions._bridge_decision_sentence(_policy(diagnosis="ONE_SIDED", move="PRACTICE_FEEDBACK"))
    assert "只從單一立場或觀點論述，尚未考慮反方論點或其他詮釋" in sentence


# --- Redis store -----------------------------------------------------------

@pytest.mark.asyncio
async def test_records_keep_only_the_last_three_with_ttl(redis):
    for diagnosis in ("GUESS", "PARTIAL", "ONE_SIDED", "CORRECT"):
        await decision_history.record("u1", "c1", _policy(diagnosis=diagnosis))
    key = decision_history.history_key("u1", "c1")
    assert redis.ttl[key] == decision_history.TTL_SECONDS
    records = await decision_history.load_recent("u1", "c1")
    assert [r.diagnosis for r in records] == ["PARTIAL", "ONE_SIDED", "CORRECT"]
    assert records[-1] == DecisionRecord("CORRECT", "HINT", "HINT_AT_GAP")
    # Only enum labels are stored.
    assert set(json.loads(redis.lists[key][0])) == {"d", "a", "i"}


@pytest.mark.asyncio
async def test_invalid_entries_are_dropped(redis):
    key = decision_history.history_key("u1", "c1")
    redis.lists[key] = ["not json", json.dumps({"d": "HACKED", "a": "HINT", "i": "DIAGNOSE"}),
                        json.dumps({"d": "PARTIAL", "a": "HINT", "i": "HINT_AT_GAP"})]
    assert await decision_history.load_recent("u1", "c1") == [PARTIAL]


@pytest.mark.asyncio
@pytest.mark.parametrize("fake", [BrokenRedis(), SlowRedis()])
async def test_unreadable_history_is_empty_and_logged_without_text(fake, caplog):
    with patch.object(decision_history, "_redis", return_value=fake), caplog.at_level(logging.WARNING):
        assert await decision_history.load_recent("u1", "c1", timeout_s=0.05) == []
        await decision_history.record("u1", "c1", _policy())
    assert "decision_history.failed stage=load" in caplog.text


@pytest.mark.asyncio
async def test_missing_ids_read_and_write_nothing(redis):
    assert await decision_history.load_recent("", "c1") == []
    await decision_history.record("u1", "", _policy())
    assert redis.lists == {}


@pytest.mark.asyncio
async def test_clear_conversation_and_user_only_touch_their_keys(redis):
    for user, conversation in (("u1", "c1"), ("u1", "c2"), ("u2", "c1")):
        await decision_history.record(user, conversation, _policy())
    await decision_history.clear_conversation("u1", "c2")
    assert decision_history.history_key("u1", "c2") not in redis.lists
    assert await decision_history.clear_user("u1") == 1
    assert set(redis.lists) == {decision_history.history_key("u2", "c1")}


@pytest.mark.asyncio
async def test_clear_all_memory_removes_decision_history():
    fake = FakeRedis()
    fake.lists.update({decision_history.history_key("u1", "c1"): ["{}"], decision_history.history_key("u2", "c1"): ["{}"]})
    with patch("services.memory.store.service.get_redis", return_value=fake):
        await mem_store_module.MemoryStore().clear_all_memory("u1")
    assert set(fake.lists) == {decision_history.history_key("u2", "c1")}


def test_render_notes_a_repeated_diagnosis_only():
    assert render_history([PARTIAL]) == "oldest→newest: PARTIAL/HINT/HINT_AT_GAP"
    repeated = render_history([DecisionRecord("GUESS", "HINT", "DIAGNOSE"), PARTIAL, PARTIAL])
    assert repeated.endswith("The last 2 turns were both diagnosed PARTIAL.")
    no_attempt = DecisionRecord("NO_ATTEMPT", "ANSWER", "PROVIDE_INFO")
    assert "both diagnosed" not in render_history([no_attempt, no_attempt])
    assert same_diagnosis_label([], _policy()) == "na"
    assert same_diagnosis_label([PARTIAL], _policy()) == "yes"
    assert same_diagnosis_label([PARTIAL], _policy(diagnosis="CORRECT")) == "no"


# --- Which policies are recorded -----------------------------------------

@pytest.mark.asyncio
async def test_only_model_decisions_are_scheduled_and_only_with_bridge_on(redis, monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", True)
    assert decision_history.schedule_record("u1", "c1", default_response_policy()) is False
    assert decision_history.schedule_record("u1", "c1", _policy()) is True
    await asyncio.gather(*decision_history._pending_writes)
    assert len(redis.lists[decision_history.history_key("u1", "c1")]) == 1
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", False)
    assert decision_history.schedule_record("u1", "c1", _policy()) is False


def test_decided_by_model_survives_replace_but_not_equality():
    policy = _policy()
    assert policy.decided_by_model is True
    assert replace(policy, answer_depth=AnswerDepth.DIRECT).decided_by_model is True
    assert replace(policy, decided_by_model=False) == policy
    assert "decided_by_model" not in policy.safe_log_metadata()


@pytest.mark.asyncio
async def test_decision_path_marks_success_but_not_its_fallback(bridge_on):
    assert (await policy_backend.classify_decision_policy(
        _decision_client(), SECRET, [], has_pdf_attachment=False)).decided_by_model is True
    broken = MagicMock()
    broken.with_options.return_value.post = AsyncMock(side_effect=RuntimeError("down"))
    assert (await policy_backend.classify_decision_policy(
        broken, SECRET, [], has_pdf_attachment=False)).decided_by_model is False


@pytest.mark.asyncio
async def test_chat_path_marks_success_but_not_its_fallback(bridge_on):
    assert (await classify_response_policy_impl(_chat_client(CHAT_JSON), "m", SECRET, [])).decided_by_model is True
    assert (await classify_response_policy_impl(_chat_client("NORMAL"), "m", SECRET, [])).decided_by_model is True
    assert (await classify_response_policy_impl(_chat_client("{broken"), "m", SECRET, [])).decided_by_model is False


# --- History reaches both decision paths --------------------------------

@pytest.mark.asyncio
async def test_decisions_api_receives_history_in_both_bridge_steps():
    client = _decision_client()
    await classify_teaching_decision(client, SECRET, "", bridge=True, history=[PARTIAL, PARTIAL])
    step_a, step_bc = _bodies(client)
    for body in (step_a, step_bc):
        assert body["state"]["recent_decisions"].endswith("both diagnosed PARTIAL.")
    assert decision_history.HISTORY_CONTEXT_NOTE in step_a["questions"]["learner_diagnosis"]["instructions"]
    assert decision_history.HISTORY_MOVE_NOTE in step_bc["questions"]["teaching_move"]["instructions"]
    # The shared question definitions are not mutated.
    assert decision_history.HISTORY_MOVE_NOTE not in QUESTIONS["teaching_move"]["instructions"]


@pytest.mark.asyncio
async def test_decisions_api_without_history_sends_the_same_request_as_before():
    with_empty, without = _decision_client(), _decision_client()
    await classify_teaching_decision(with_empty, SECRET, "prev", bridge=True, history=[])
    await classify_teaching_decision(without, SECRET, "prev", bridge=True)
    assert _bodies(with_empty) == _bodies(without)
    assert all("recent_decisions" not in body["state"] for body in _bodies(without))


@pytest.mark.asyncio
async def test_decision_backend_reads_history_and_logs_only_labels(bridge_on, caplog):
    client = _decision_client()
    loader = AsyncMock(return_value=[DecisionRecord("ONE_SIDED", "FEEDBACK", "ELICIT_REASONING")])
    with caplog.at_level(logging.INFO):
        await policy_backend.classify_with_backend(
            AsyncMock(), client, SECRET, [{"role": "user", "content": SECRET}], load_history=loader,
        )
    loader.assert_awaited_once()
    assert "recent_decisions" in _bodies(client)[0]["state"]
    selected = next(r.getMessage() for r in caplog.records if "policy.decision_selected" in r.getMessage())
    assert "history_len=1 same_diagnosis_as_previous=yes" in selected
    assert SECRET not in caplog.text and "only one view" not in caplog.text


@pytest.mark.asyncio
async def test_failed_history_read_still_decides(bridge_on, caplog):
    loader = AsyncMock(side_effect=ConnectionError("down"))
    with caplog.at_level(logging.INFO):
        policy = await policy_backend.classify_with_backend(AsyncMock(), _decision_client(), SECRET, [], load_history=loader)
    assert policy.decided_by_model is True
    assert "history_len=0 same_diagnosis_as_previous=na" in caplog.text


@pytest.mark.asyncio
async def test_bridge_off_never_reads_history(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", False)
    loader = AsyncMock(return_value=[PARTIAL])
    client = _decision_client()
    await policy_backend.classify_with_backend(AsyncMock(), client, SECRET, [], load_history=loader)
    loader.assert_not_awaited()
    assert "recent_decisions" not in _bodies(client)[0]["state"]


@pytest.mark.asyncio
async def test_gemini_backend_receives_the_history(bridge_on, monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "policy_classifier_backend", "gemini")
    gemini = AsyncMock(return_value=default_response_policy())
    await policy_backend.classify_with_backend(gemini, MagicMock(), SECRET, [], load_history=AsyncMock(return_value=[PARTIAL]))
    gemini.assert_awaited_once_with([PARTIAL])


@pytest.mark.asyncio
async def test_chat_classifier_prompt_carries_history_only_when_present(bridge_on, caplog):
    with_history, without = _chat_client(CHAT_JSON), _chat_client(CHAT_JSON)
    with caplog.at_level(logging.INFO):
        await classify_response_policy_impl(with_history, "m", SECRET, [], decision_history=[PARTIAL, PARTIAL])
    await classify_response_policy_impl(without, "m", SECRET, [], decision_history=[])
    prompt = with_history.chat.completions.create.await_args.kwargs["messages"][1]["content"]
    assert "Recent decisions:\noldest→newest: PARTIAL/HINT/HINT_AT_GAP; PARTIAL/HINT/HINT_AT_GAP" in prompt
    assert decision_history.HISTORY_CONTEXT_NOTE in prompt and decision_history.HISTORY_MOVE_NOTE in prompt
    assert "Recent decisions" not in without.chat.completions.create.await_args.kwargs["messages"][1]["content"]
    assert "history_len=2 same_diagnosis_as_previous=no" in caplog.text
    assert SECRET not in caplog.text and "only one view" not in caplog.text


@pytest.mark.asyncio
async def test_chat_classifier_ignores_history_with_bridge_off(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "enable_bridge_decision", False)
    client = _chat_client(CHAT_JSON)
    await classify_response_policy_impl(client, "m", SECRET, [], decision_history=[PARTIAL])
    assert "Recent decisions" not in client.chat.completions.create.await_args.kwargs["messages"][1]["content"]


# --- Self-summary turn -----------------------------------------------------

@pytest.mark.parametrize("served", [
    _policy(diagnosis="NO_ATTEMPT", move="REFERENCE_ANSWER", intention="PROVIDE_INFO"),
    _policy(diagnosis="NO_ATTEMPT", move="PRACTICE_HINT"),
    default_response_policy(),  # timeout or failure fallback
])
def test_self_summary_request_is_pinned_to_an_invitation(served):
    policy = apply_self_summary_guardrail(served, user_msg=SUMMARY_MESSAGE)
    assert policy.answer_depth is AnswerDepth.DIRECT
    assert policy.learning_mode is LearningMode.PRACTICE
    assert policy.learner_diagnosis is LearnerDiagnosis.NO_ATTEMPT
    # Not a model decision, so it never enters the decision history.
    assert policy.decided_by_model is False


def test_other_messages_are_left_alone():
    served = _policy()
    assert apply_self_summary_guardrail(served, user_msg="我想總結一下甲午戰爭") is served
    assert context_instructions._self_summary_instruction("我想總結一下甲午戰爭") == ""


def test_self_summary_prompt_forbids_summarizing_for_the_learner():
    block = context_instructions._self_summary_instruction(SUMMARY_MESSAGE)
    assert "【學生自我總結】" in block
    assert "不得列出任何重點、定義、摘要或範例" in block


def test_summary_turn_prompt_replaces_the_per_turn_strategy():
    from services.teaching.engine import TeachingRequest, render_system_prompt

    pinned = apply_self_summary_guardrail(default_response_policy(), user_msg=SUMMARY_MESSAGE)
    summary_prompt = render_system_prompt(TeachingRequest(last_user_msg=SUMMARY_MESSAGE, response_policy=pinned))
    normal_prompt = render_system_prompt(TeachingRequest(last_user_msg="請解釋甲午戰爭", response_policy=default_response_policy()))
    assert "【學生自我總結】" in summary_prompt and "【本回合回答策略】" not in summary_prompt
    assert "【學生自我總結】" not in normal_prompt and "【本回合回答策略】" in normal_prompt
