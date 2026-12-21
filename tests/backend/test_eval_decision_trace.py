"""Offline-eval decision trace: enum-only payload, off by default, never on Render."""

import json

import pytest

import config as runtime_config
from services.orchestration import eval_trace
from services.query_policy.models import default_response_policy
from dataclasses import replace

ALLOWED_KEYS = {
    "learner_diagnosis", "pedagogical_action", "intention", "learning_mode",
    "source", "decided_by_model", "history_len", "pinned",
}


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setattr(runtime_config.settings, "eval_decision_trace", True)
    monkeypatch.delenv("RENDER", raising=False)


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    assert runtime_config.Settings.model_fields["eval_decision_trace"].default is False
    monkeypatch.setattr(runtime_config.settings, "eval_decision_trace", False)
    assert eval_trace.eval_trace_enabled() is False
    first, second = eval_trace.guest_user_id("c1"), eval_trace.guest_user_id("c1")
    assert first != second and first.startswith("guest:") and "c1" not in first


def test_render_fails_closed(flag_on, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    assert eval_trace.eval_trace_enabled() is False
    assert eval_trace.guest_user_id("c1") != eval_trace.guest_user_id("c1")


def test_guest_id_is_stable_per_conversation_when_on(flag_on):
    assert eval_trace.guest_user_id("c1") == eval_trace.guest_user_id("c1") == "guest:eval:c1"
    assert eval_trace.guest_user_id("") != eval_trace.guest_user_id("")


def test_payload_holds_only_allowlisted_labels(flag_on):
    policy = replace(default_response_policy(), decision_reason="SECRET reason text")
    payload = eval_trace.decision_payload(policy, source="classifier", history_len=2, pinned="none")
    assert set(payload) == ALLOWED_KEYS
    event = eval_trace.decision_event(payload)
    assert event.startswith("event: areqa_decision\ndata: ")
    assert "SECRET" not in event
    assert json.loads(event.split("data: ", 1)[1]) == payload
    bad = eval_trace.decision_payload(policy, source="free text!", history_len=0, pinned="anything")
    assert bad["source"] == "unknown" and bad["pinned"] == "none"
