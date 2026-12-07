"""PDF圖文精讀 Phase 4 integration: prepare_answer runs the real harness on a fixture PDF."""

from __future__ import annotations

import functools
import json
from types import SimpleNamespace

import pytest

from services.orchestration import answer_preparation
from services.orchestration.deep_read import DEEP_READ_NOTES_HEADER
from services.orchestration.progress import ProgressRelay
from services.query_policy.models import AttachmentTask
from tests.backend.agent_harness_fakes import reply, tool_call


@functools.lru_cache(maxsize=None)
def _pdf_bytes(pages=4):
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for index in range(pages):
        document.new_page(width=600, height=400).insert_text((40, 60), f"Page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


class _Client:
    """Survey calls echo page labels; loop calls optionally zoom once, then write notes."""

    def __init__(self, fail=False, zoom_page=None):
        self.fail = fail
        self.zoom_page = zoom_page
        self.calls = 0
        self.survey_calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        if "tools" in kwargs:
            already_zoomed = any(m.get("role") == "tool" for m in kwargs["messages"])
            if self.zoom_page and not already_zoomed and kwargs.get("tool_choice") != "none":
                return reply(calls=[tool_call("z1", "zoom", page=self.zoom_page, bbox=[0, 0, 0.5, 0.5])])
            return reply("## Reading notes\n- p.2: value 6.2 (figure)")
        self.survey_calls += 1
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
    import services.agent_harness.cache as cache_module

    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", False)
    monkeypatch.setattr(answer_preparation.settings, "document_deep_read_budget_seconds", 30.0)
    monkeypatch.setattr(cache_module, "_shared", None)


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


class _ImageService:
    def __init__(self):
        self.candidates = None

    async def prepare_attachment_image_blocks(self, *, candidates, **kwargs):
        self.candidates = list(candidates)
        return {c.slot_id: SimpleNamespace(slot_id=c.slot_id) for c in candidates}


@pytest.mark.asyncio
async def test_zoom_crops_become_answer_image_blocks(monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", True)
    service = _Service(_Client(zoom_page=3))
    service.output_image_service = _ImageService()

    messages, blocks = await answer_preparation._apply_deep_read(
        service, [{"role": "system", "content": "BASE"}], conversation_id="c-img", last_user_msg="q",
        attachment_visual_sources=[{"filename": "deck.pdf", "pdf_bytes": _pdf_bytes()}], attachments=[],
        progress=None, trace=SimpleNamespace(mark=lambda _name: None),
    )

    assert list(blocks) == ["pdf_deep_1"]
    candidate = service.output_image_service.candidates[0]
    assert candidate.page_number == 3 and candidate.crop_applied and candidate.crop_reason == "deep_read_zoom"
    assert candidate.image_data_uri.startswith("data:image/png;base64,")
    assert "agent_harness.answer_images_prepared conversation_id=c-img image_count=1" in caplog.text
    assert DEEP_READ_NOTES_HEADER in messages[0]["content"]


@pytest.mark.asyncio
async def test_follow_up_reuses_cached_notes_and_coverage(caplog):
    caplog.set_level("INFO")
    first = _Client()
    await _prepare(_Service(first), deep_read=True)
    assert first.survey_calls == 1

    follow_up = _Client()
    relay = ProgressRelay()
    messages = await _prepare(_Service(follow_up), deep_read=True, progress=relay.report)
    frames = []
    while not relay._queue.empty():
        frames.append(json.loads(relay._queue.get_nowait().split("data: ", 1)[1]))
    # No survey on a cached follow-up, yet every frame reports the carried-over coverage.
    assert [frame["action"] for frame in frames] == ["outline", "notes"]
    assert all(frame["current"] == 4 and frame["total"] == 4 for frame in frames)

    assert follow_up.survey_calls == 0 and follow_up.calls == 1
    assert "agent_harness.cache_miss" in caplog.text and "agent_harness.cache_hit" in caplog.text
    system = messages[0]["content"]
    assert "以圖片看過: 1-4" in system and "未讀: none" in system
    assert "回答的第一句必須" not in system
    assert "value 6.2" not in caplog.text and "請用圖片讀" not in caplog.text


class _VisualService(_Service):
    """The preflight surface prepare_answer reaches when enable_visual_preflight is on."""

    def __init__(self, client):
        super().__init__(client)
        self.output_image_service = _ImageService()
        self.page_thumbnail_runs = 0
        decision = SimpleNamespace(
            allowed=True, blocking_allowed=False, trigger="response_policy_optional",
            visual_support="OPTIONAL", visual_reason="KNOWLEDGE_EXPLANATION",
            explicit_visual_request=False, known_visual_affordance=False, max_images=2,
        )
        self.visual_answer_service = SimpleNamespace(preflight_decision=lambda *args, **kwargs: decision)

    async def _extract_attachment_visual_candidates(self, sources, conversation_id, **kwargs):
        self.page_thumbnail_runs += 1
        return [SimpleNamespace(slot_id="pdf_img_1")]

    def _add_verified_visual_instruction(self, messages, blocks, **kwargs):
        return messages


async def _prepare_images(service, *, attachment_task=AttachmentTask.NONE):
    policy = SimpleNamespace(legacy_policy="DIRECT_ANSWER", attachment_task=attachment_task,
                             attachment_reason=SimpleNamespace(value="test"))
    *_, blocks = await answer_preparation.prepare_answer(
        service, user_id="u", conversation_id="c-vis", messages=[{"role": "user", "content": "q"}],
        use_rag=False, use_web_search=False, force_think=False, context_results_obj=None,
        last_user_msg="請用圖片讀", run_state=SimpleNamespace(context_prompt="", web_search_results=None),
        trace=SimpleNamespace(mark=lambda _name: None), turn_plan=None, turn_plan_enabled=False,
        response_policy=policy, interface_language="zh-TW", tutor_profile="general",
        response_mode="text", has_attachments=True, attachments=[{"type": "text", "text": "doc"}],
        attachment_visual_sources=[{"filename": "deck.pdf", "pdf_bytes": _pdf_bytes()}],
        pdf_attachment_count=1, max_tokens=2048, deep_read=True,
    )
    return blocks


@pytest.mark.asyncio
async def test_deep_read_images_replace_the_page_thumbnail_preflight(monkeypatch, caplog):
    """Production deep-read turns never used the thumbnails, which cost ~7 s and the memory peak."""
    caplog.set_level("INFO")
    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", True)
    service = _VisualService(_Client(zoom_page=3))

    blocks = await _prepare_images(service)

    assert service.page_thumbnail_runs == 0
    assert list(blocks) == ["pdf_deep_1"]
    assert "visual.attachment_preflight_skipped conversation_id=c-vis reason=deep_read_images" in caplog.text
    assert "pdf_visual_preflight_started" not in caplog.text


@pytest.mark.asyncio
async def test_deep_read_without_images_keeps_the_page_thumbnail_preflight(monkeypatch):
    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", True)
    service = _VisualService(_Client())  # the reader never zooms, so deep read yields no image

    blocks = await _prepare_images(service)

    assert service.page_thumbnail_runs == 1
    assert list(blocks) == ["pdf_img_1"]


@pytest.mark.asyncio
async def test_paper_walkthrough_keeps_its_figure_preflight_next_to_deep_read(monkeypatch):
    monkeypatch.setattr(answer_preparation.settings, "enable_visual_preflight", True)
    monkeypatch.setattr(answer_preparation.settings, "enable_pdf_paper_auto_explain", True)
    service = _VisualService(_Client(zoom_page=3))

    blocks = await _prepare_images(service, attachment_task=AttachmentTask.PAPER_AUTO_EXPLAIN)

    assert service.page_thumbnail_runs == 1
    assert list(blocks) == ["pdf_deep_1", "pdf_img_1"]
