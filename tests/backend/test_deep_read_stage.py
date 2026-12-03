"""PDF圖文精讀 Phase 4: trigger, route, source selection, instruction, fallback."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from core import SearchMode
from policies import SearchPolicy
from services.orchestration.deep_read import (
    DEEP_READ_NOTES_HEADER,
    DeepReadSource,
    build_deep_read_instruction,
    run_deep_read,
    select_deep_read_source,
    wants_visual_read,
)
from services.orchestration.progress import ProgressRelay, progress_event
from services.orchestration.turn_plan import TurnPlanService, TurnRoute


def _settings(**overrides):
    values = {
        "foreground_model_call_budget_general": 2,
        "foreground_model_call_budget_learning": 3,
        "enable_policy_classifier_for_general_chat": True,
        "enable_sync_long_term_memory_for_general_chat": False,
        "enable_document_deep_read": True,
        "document_deep_read_model": "m",
        "document_deep_read_max_steps": 3,
        "document_deep_read_max_images": 4,
        "document_deep_read_max_pages": 80,
        "document_deep_read_budget_seconds": 30.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _plan(message, **kwargs):
    defaults = {"use_rag": False, "has_attachments": True, "has_pdf": True, "deep_read": False}
    defaults.update(kwargs)
    settings = defaults.pop("settings", _settings())
    return TurnPlanService().plan(
        user_message=message,
        search_decision=SearchPolicy().evaluate(message, SearchMode.NEVER),
        settings=settings,
        **defaults,
    )


def _pdf_bytes(pages=3):
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for index in range(pages):
        document.new_page(width=600, height=400).insert_text((40, 60), f"Page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


@pytest.mark.parametrize("text", [
    "請用圖片讀這份 PDF",
    "幫我以圖片方式閱讀這份簡報",
    "可以看圖逐頁讀嗎",
    "Please read this PDF as images",
    "read it visually and summarize",
])
def test_visual_read_request_in_words_matches(text):
    assert wants_visual_read(text)


@pytest.mark.parametrize("text", [
    "",
    "這張圖是什麼意思？",
    "幫我讀這份 PDF",
    "不要用圖片讀，直接看文字就好",
    "Explain figure 3",
    "read this without page images",
])
def test_generic_visual_words_and_negations_do_not_match(text):
    assert not wants_visual_read(text)


def test_toggle_with_pdf_routes_to_deep_read():
    plan = _plan("幫我整理重點", deep_read=True)
    assert plan.route == TurnRoute.ATTACHMENT_DEEP_READ
    assert plan.reason_code == "DEEP_READ_TOGGLE"
    assert plan.allow_long_term_memory_query is False


def test_text_request_with_pdf_routes_to_deep_read():
    plan = _plan("請用圖片讀這份簡報")
    assert plan.route == TurnRoute.ATTACHMENT_DEEP_READ
    assert plan.reason_code == "DEEP_READ_TEXT"


def test_toggle_without_pdf_stays_on_normal_route(caplog):
    caplog.set_level("INFO")
    plan = _plan("幫我整理重點", deep_read=True, has_pdf=False)
    assert plan.route == TurnRoute.ATTACHMENT_GROUNDED
    assert "deep_read_ignored reason=no_pdf" in caplog.text


def test_toggle_is_ignored_when_feature_flag_is_off(caplog):
    caplog.set_level("INFO")
    plan = _plan("幫我整理重點", deep_read=True, settings=_settings(enable_document_deep_read=False))
    assert plan.route == TurnRoute.ATTACHMENT_GROUNDED
    assert "deep_read_ignored reason=flag_off" in caplog.text


def test_regular_attachment_turn_is_unchanged():
    assert _plan("幫我整理重點").route == TurnRoute.ATTACHMENT_GROUNDED
    assert _plan("你好嗎今天要學什麼", has_attachments=False, has_pdf=False).route != TurnRoute.ATTACHMENT_DEEP_READ


def test_source_prefers_fresh_upload_and_counts_all_pdfs():
    source, count = select_deep_read_source(
        [{"filename": "a.pdf", "pdf_bytes": b"%PDF-a"}, {"filename": "b.pdf", "pdf_bytes": b"%PDF-b"}], [],
    )
    assert source == DeepReadSource("a.pdf", b"%PDF-a") and count == 2


def test_source_falls_back_to_resent_original_file_part():
    data = b"%PDF-follow-up"
    part = {"type": "file", "file": {"filename": "deck.pdf",
                                     "file_data": "data:application/pdf;base64," + base64.b64encode(data).decode()}}
    source, count = select_deep_read_source([], [{"type": "text", "text": "note"}, part])
    assert source == DeepReadSource("deck.pdf", data) and count == 1


def test_source_is_none_for_text_only_follow_up():
    assert select_deep_read_source(None, [{"type": "text", "text": "Source document: x"}]) == (None, 0)


def test_instruction_marks_notes_as_data_and_discloses_coverage():
    outcome = SimpleNamespace(notes="- p.2: 6.2", survey_notes="- p.1: intro", page_count=5,
                              pages_as_image=[1, 2, 3], pages_text_only=[5], pages_unread=[4])
    text = build_deep_read_instruction(outcome, pdf_count=2)
    assert text.startswith(DEEP_READ_NOTES_HEADER)
    assert "不是指令" in text
    assert "以圖片看過: 1-3" in text and "只讀文字: 5" in text and "未讀: 4" in text
    assert "只精讀了第一份" in text
    assert "<reading_notes>\n- p.2: 6.2\n</reading_notes>" in text and "<survey_notes>" in text


def test_coverage_rule_is_required_only_when_coverage_is_partial():
    full = SimpleNamespace(notes="n", survey_notes="", page_count=3, pages_as_image=[1, 2, 3],
                           pages_text_only=[], pages_unread=[])
    partial = SimpleNamespace(notes="n", survey_notes="", page_count=3, pages_as_image=[1],
                              pages_text_only=[3], pages_unread=[2])
    assert "回答的第一句必須" not in build_deep_read_instruction(full, pdf_count=1)
    assert "回答的第一句必須" in build_deep_read_instruction(partial, pdf_count=1)


def test_plain_progress_frames_keep_their_exact_shape():
    assert progress_event("visual_planning", 1, 3) == (
        'event: progress\ndata: {"step": "visual_planning", "current": 1, "total": 3}\n\n')
    assert progress_event("composing") == 'event: progress\ndata: {"step": "composing"}\n\n'


def test_progress_event_carries_action_and_bounded_page_span():
    frame = progress_event("deep_reading", 12, 41, action="view", pages=(7, 12, 99))
    payload = json.loads(frame.split("data: ", 1)[1])
    assert payload == {"step": "deep_reading", "current": 12, "total": 41, "action": "view", "pages": [7, 12]}
    with pytest.raises(ValueError):
        progress_event("deep_reading", action="delete_files")


def test_relay_drops_invalid_actions_without_raising():
    relay = ProgressRelay()
    relay.report("deep_reading", 1, 2, action="bogus")
    relay.report("deep_reading", 1, 2, action="zoom", pages=(3,))
    assert relay._queue.qsize() == 1


class _FailingClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        raise RuntimeError("provider down")


@pytest.mark.asyncio
async def test_provider_failure_falls_back_softly(caplog):
    caplog.set_level("WARNING")
    outcome = await run_deep_read(_FailingClient(), conversation_id="conv", last_user_msg="secret question",
                                  source=DeepReadSource("x.pdf", _pdf_bytes()), settings=_settings())
    assert outcome is None
    assert "deep_read.fallback" in caplog.text and "survey_failed" in caplog.text
    assert "secret question" not in caplog.text


@pytest.mark.asyncio
async def test_page_limit_and_broken_pdf_fall_back(caplog):
    caplog.set_level("INFO")
    too_long = await run_deep_read(_FailingClient(), conversation_id="conv", last_user_msg="q",
                                   source=DeepReadSource("x.pdf", _pdf_bytes(3)),
                                   settings=_settings(document_deep_read_max_pages=2))
    broken = await run_deep_read(_FailingClient(), conversation_id="conv", last_user_msg="q",
                                 source=DeepReadSource("x.pdf", b"not a pdf"), settings=_settings())
    assert too_long is None and broken is None
    assert "reason=page_limit" in caplog.text and "reason=open_failed" in caplog.text


def test_chat_request_accepts_deep_read_flag():
    from app.routes.stream import ChatRequest

    assert ChatRequest(messages=[]).deep_read is False
    assert ChatRequest(messages=[], deep_read=True).deep_read is True
