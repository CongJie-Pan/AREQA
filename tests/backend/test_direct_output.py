"""Ask once, then do the work: the direct-output flow and its prompt blocks."""

from __future__ import annotations

from dataclasses import replace

import pytest

from services.conversation import context_instructions
from services.orchestration import eval_trace
from services.orchestration.turn_plan import TurnPlanService, TurnRoute
from services.query_policy import direct_output, policy_backend
from services.query_policy.decision_history import DecisionRecord
from services.query_policy.direct_output import DirectState, next_state
from services.query_policy.models import (
    DirectOutputRequest,
    LearningMode,
    OutputMode,
    PedagogicalAction,
    ResponsePolicy,
    default_response_policy,
)
from services.query_policy.teaching_decision import (
    _STEP_A_QUESTIONS,
    _STEP_BC_QUESTIONS,
    QUESTIONS,
    TeachingDecision,
    policy_from_decision,
)
from services.teaching.engine import TeachingRequest, render_system_prompt

R = DirectOutputRequest


class FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.data: dict[str, str] = {}
        self.fail = fail

    async def get(self, key):
        if self.fail:
            raise ConnectionError("down")
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        if self.fail:
            raise ConnectionError("down")
        self.data[key] = value

    async def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)

    async def scan_iter(self, match, count=None):
        prefix = match.rstrip("*")
        for key in list(self.data):
            if key.startswith(prefix):
                yield key


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(direct_output, "_redis", lambda: fake)
    return fake


def _decided(request: DirectOutputRequest) -> ResponsePolicy:
    return replace(
        default_response_policy(), learning_mode=LearningMode.PRACTICE, pedagogical_action=PedagogicalAction.HINT,
        decided_by_model=True, direct_output_request=request,
    )


# --- State machine ---------------------------------------------------------

@pytest.mark.parametrize(("current", "request_label", "expected"), [
    (DirectState.NONE, R.REQUESTS_FINISHED_WORK, (DirectState.OFFERED, OutputMode.CONFIRM_DIRECT)),
    (DirectState.NONE, R.NONE, (DirectState.NONE, OutputMode.LEARNING)),
    (DirectState.NONE, R.WANTS_TO_LEARN, (DirectState.NONE, OutputMode.LEARNING)),
    # No stored state (anonymous chat, Redis down) but the reply answers the question: no second ask.
    (DirectState.NONE, R.CONFIRMS_FINISHED_WORK, (DirectState.ON, OutputMode.DIRECT)),
    (DirectState.OFFERED, R.CONFIRMS_FINISHED_WORK, (DirectState.ON, OutputMode.DIRECT)),
    (DirectState.OFFERED, R.REQUESTS_FINISHED_WORK, (DirectState.ON, OutputMode.DIRECT)),
    (DirectState.OFFERED, R.WANTS_TO_LEARN, (DirectState.NONE, OutputMode.LEARNING)),
    (DirectState.OFFERED, R.NONE, (DirectState.NONE, OutputMode.LEARNING)),
    (DirectState.ON, R.NONE, (DirectState.ON, OutputMode.DIRECT)),
    (DirectState.ON, R.REQUESTS_FINISHED_WORK, (DirectState.ON, OutputMode.DIRECT)),
    (DirectState.ON, R.WANTS_TO_LEARN, (DirectState.NONE, OutputMode.LEARNING)),
])
def test_next_state(current, request_label, expected):
    assert next_state(current, request_label) == expected


def test_a_turn_without_a_model_label_keeps_the_state():
    assert next_state(DirectState.ON, None) == (DirectState.ON, OutputMode.DIRECT)
    assert next_state(DirectState.OFFERED, None) == (DirectState.OFFERED, OutputMode.LEARNING)
    assert next_state(DirectState.NONE, None) == (DirectState.NONE, OutputMode.LEARNING)


# --- One conversation through apply() ---------------------------------------

@pytest.mark.asyncio
async def test_request_confirm_then_direct_until_the_learner_asks_to_learn(redis):
    async def turn(request):
        return await direct_output.apply(_decided(request), user_id="u1", conversation_id="c1")

    first = await turn(R.REQUESTS_FINISHED_WORK)
    assert first.output_mode is OutputMode.CONFIRM_DIRECT
    assert redis.data == {"areqa:direct_output:u1:c1": "offered"}

    second = await turn(R.CONFIRMS_FINISHED_WORK)
    assert second.output_mode is OutputMode.DIRECT
    assert second.learning_mode is LearningMode.REFERENCE
    assert second.pedagogical_action is PedagogicalAction.ANSWER

    # A later turn that is not a request stays direct: the mode lasts for the conversation.
    assert (await turn(R.NONE)).output_mode is OutputMode.DIRECT
    # A decision timeout does not drop it either.
    late = await direct_output.apply(default_response_policy(), user_id="u1", conversation_id="c1")
    assert late.output_mode is OutputMode.DIRECT

    assert (await turn(R.WANTS_TO_LEARN)).output_mode is OutputMode.LEARNING
    assert redis.data == {}


@pytest.mark.asyncio
async def test_choosing_to_write_together_returns_to_learning(redis):
    await direct_output.apply(_decided(R.REQUESTS_FINISHED_WORK), user_id="u1", conversation_id="c1")
    policy = _decided(R.WANTS_TO_LEARN)
    assert await direct_output.apply(policy, user_id="u1", conversation_id="c1") is policy
    assert redis.data == {}


@pytest.mark.asyncio
async def test_pinned_turns_are_not_model_decisions(redis):
    """Neither pinned turn may enter the decision history as a teaching decision."""

    confirm = await direct_output.apply(_decided(R.REQUESTS_FINISHED_WORK), user_id="u1", conversation_id="c1")
    direct = await direct_output.apply(_decided(R.CONFIRMS_FINISHED_WORK), user_id="u1", conversation_id="c1")
    assert confirm.decided_by_model is False and direct.decided_by_model is False


@pytest.mark.asyncio
async def test_redis_failure_fails_soft_to_learning(monkeypatch):
    monkeypatch.setattr(direct_output, "_redis", lambda: FakeRedis(fail=True))
    policy = _decided(R.NONE)
    assert await direct_output.apply(policy, user_id="u1", conversation_id="c1") is policy


@pytest.mark.asyncio
async def test_clear_user_and_conversation(redis):
    redis.data = {"areqa:direct_output:u1:c1": "on", "areqa:direct_output:u1:c2": "offered",
                  "areqa:direct_output:u2:c1": "on"}
    await direct_output.clear_conversation("u1", "c1")
    assert "areqa:direct_output:u1:c1" not in redis.data
    assert await direct_output.clear_user("u1", redis) == 1
    assert list(redis.data) == ["areqa:direct_output:u2:c1"]


# --- Decision question -------------------------------------------------------

def test_direct_output_is_asked_in_step_a_and_the_single_call():
    assert "direct_output" in _STEP_A_QUESTIONS and "direct_output" in QUESTIONS
    assert "direct_output" not in _STEP_BC_QUESTIONS
    assert set(QUESTIONS["direct_output"]["criteria"]) == {item.value for item in DirectOutputRequest}


def test_policy_carries_the_direct_output_label():
    decision = TeachingDecision(
        teaching_move="PRACTICE_HINT", task_intent="ANSWER_EXAM", answer_depth="SCAFFOLDED",
        visual_support="NONE", evidence_mode="NONE", learning_technique="NONE",
        direct_output="REQUESTS_FINISHED_WORK",
    )
    assert policy_from_decision(decision).direct_output_request is R.REQUESTS_FINISHED_WORK


# --- Prompt blocks -----------------------------------------------------------

def test_confirm_turn_prompt_is_only_the_question():
    pinned = direct_output.confirm_policy(default_response_policy())
    prompt = render_system_prompt(TeachingRequest(last_user_msg="幫我寫一篇論說文", response_policy=pinned))
    assert direct_output.CONFIRM_QUESTION_ZH in prompt
    assert "【先確認再代勞】" in prompt and "【本回合回答策略】" not in prompt


def test_direct_turn_prompt_drops_the_learning_rules():
    pinned = direct_output.direct_policy(default_response_policy())
    prompt = render_system_prompt(TeachingRequest(last_user_msg="直接寫", response_policy=pinned))
    assert "【直接輸出模式】" in prompt
    assert "【本回合回答策略】" not in prompt and "PRACTICE 防代做邊界" not in prompt


def test_learning_turn_has_no_direct_output_block():
    assert context_instructions._direct_output_instruction(default_response_policy()) == ""


def _instruction(mode: LearningMode, action: PedagogicalAction) -> str:
    policy = replace(default_response_policy(), learning_mode=mode, pedagogical_action=action)
    return context_instructions._response_policy_instruction(policy, {}, {}, {})


def test_practice_hint_is_a_single_hint_but_feedback_is_not():
    assert "【PRACTICE 單一提示】" in _instruction(LearningMode.PRACTICE, PedagogicalAction.HINT)
    assert "【PRACTICE 單一提示】" not in _instruction(LearningMode.PRACTICE, PedagogicalAction.FEEDBACK)
    assert "每點最多一句方向" in _instruction(LearningMode.PRACTICE, PedagogicalAction.FEEDBACK)


def test_learn_mode_does_not_hand_over_submittable_work():
    assert "不要替學習者寫出可直接提交" in _instruction(LearningMode.LEARN, PedagogicalAction.EXPLAIN_PREREQ)


# --- Fallback and routing ----------------------------------------------------

def test_fallback_keeps_the_last_practice_move():
    policy = policy_backend.fallback_policy([DecisionRecord("PARTIAL", "HINT", "HINT_AT_GAP")])
    assert policy.learning_mode is LearningMode.PRACTICE
    assert policy.pedagogical_action is PedagogicalAction.HINT
    assert policy.decided_by_model is False


def test_fallback_without_practice_history_is_the_default():
    assert policy_backend.fallback_policy([]) == default_response_policy()
    explain = [DecisionRecord("NO_ATTEMPT", "EXPLAIN_PREREQ", "BUILD_UNDERSTANDING")]
    assert policy_backend.fallback_policy(explain) == default_response_policy()


def test_sensitive_words_deny_memory_but_keep_the_teaching_decision():
    from types import SimpleNamespace

    message = "〈背影〉裡父親爬月台那段，我覺得是在表現父愛"
    plan = TurnPlanService().plan(
        user_message=message, use_rag=False, has_attachments=False,
        search_decision=SimpleNamespace(should_search=False, reason=SimpleNamespace(value="NONE")),
        settings=SimpleNamespace(enable_policy_classifier_for_general_chat=True),
    )
    assert plan.route is TurnRoute.SENSITIVE_NO_RECALL
    assert plan.requires_policy_classifier is True
    assert plan.allow_long_term_memory_query is False


def test_eval_trace_allows_the_new_pinned_labels():
    for label in ("confirm_direct_output", "direct_output"):
        payload = eval_trace.decision_payload(default_response_policy(), source="classifier", history_len=0, pinned=label)
        assert payload["pinned"] == label
    assert eval_trace.decision_payload(
        default_response_policy(), source="classifier", history_len=0, pinned="free text")["pinned"] == "none"
