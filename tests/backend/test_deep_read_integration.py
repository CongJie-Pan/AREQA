"""PDF圖文精讀 Phase 4 integration: prepare_answer runs the real harness on a fixture PDF."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.orchestration import answer_preparation
from services.orchestration.deep_read import DEEP_READ_NOTES_HEADER
from services.orchestration.progress import ProgressRelay
from services.query_policy.models import AttachmentTask
from tests.backend.agent_harness_fakes import reply


def _pdf_bytes(pages=4):
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for index in range(pages):
        document.new_page(width=600, height=400).insert_text((40, 60), f"Page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


class _Client:
    """Survey calls echo page labels; the loop call writes notes without tools."""

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        if "tools" in kwargs:
            return reply("## Reading notes\n- p.2: value 6.2 (figure)")
        labels = [p["text"] for p in kwargs["messages"][1]["content"] if p["type"] == "text"]
        return reply("\n".join(f"- {label.rstrip(':').replace('Page ', 'p.')}: seen" for label in labels))


class _Service:
    def __init__(self, client):
        self.client = client

    async def _node_prompt_assembly(self, *args, **kwargs):
        return [{"role": "system", "content": "BASE"}, {"role": "user", "content": "q"}]

    def _attach_to_latest_user_message(self, messages, attachments):
        return messages

    def _add_attachment_grounding_instruction(self, messages):
        return messages

    def _add_paper_auto_explain_instruction(self, messages):
        return messages


async def _prepare(service, *, deep_read, progress=None):
    policy = SimpleNamespace(legacy_policy="DIRECT_ANSWER", attachment_task=AttachmentTask.NONE,
                             attachment_reason=SimpleNamespace(value="test"))
    messages, *_ = await answer_preparation.prepare_answer(
        service, user_id="u", conversation_id="c", messages=[{"role": "user", "content": "q"}],
        use_rag=False, use_web_search=False, force_think=False, context_results_obj=None,
        last_user_msg="請用圖片讀", run_state=SimpleNamespace(context_prompt=""),
        trace=SimpleNamespace(mark=lambda _name: None), turn_plan=None, turn_plan_enabled=False,
        response_policy=policy, interface_language="zh-TW", tutor_profile="general",
        response_mode="text", has_attachments=True, attachments=[{"type": "text", "text": "doc"}],
        attachment_visual_sources=[{"filename": "deck.pdf", "pdf_bytes": _pdf_bytes()}],
        pdf_attachment_count=1, max_tokens=2048, progress=progress, deep_read=deep_read,
    )
    return messages


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", False)
    monkeypatch.setattr(answer_preparation.settings, "document_deep_read_budget_seconds", 30.0)


@pytest.mark.asyncio
async def test_deep_read_notes_and_coverage_join_the_system_prompt():
    relay = ProgressRelay()
    messages = await _prepare(_Service(_Client()), deep_read=True, progress=relay.report)

    system = messages[0]["content"]
    assert system.startswith("BASE\n\n" + DEEP_READ_NOTES_HEADER)
    assert "value 6.2" in system and "以圖片看過: 1-4" in system and "未讀: none" in system
    frames = []
    while not relay._queue.empty():
        frames.append(json.loads(relay._queue.get_nowait().split("data: ", 1)[1]))
    assert frames[0] == {"step": "deep_reading", "current": 0, "total": 4, "action": "outline"}
    assert {"step": "deep_reading", "current": 4, "total": 4, "action": "view", "pages": [1, 4]} in frames


@pytest.mark.asyncio
async def test_failed_deep_read_leaves_the_normal_prompt_unchanged():
    messages = await _prepare(_Service(_Client(fail=True)), deep_read=True)
    assert messages == [{"role": "system", "content": "BASE"}, {"role": "user", "content": "q"}]


@pytest.mark.asyncio
async def test_turn_without_deep_read_makes_no_harness_calls():
    client = _Client()
    messages = await _prepare(_Service(client), deep_read=False)
    assert client.calls == 0
    assert messages[0]["content"] == "BASE"
