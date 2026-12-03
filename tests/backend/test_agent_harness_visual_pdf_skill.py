"""Unit tests for the PDF圖文精讀 skill prompt contract."""

from __future__ import annotations

from services.agent_harness.skills.visual_pdf_read import (
    FOLLOW_UP_INSTRUCTION,
    build_reading_notes_request,
)


def test_first_pass_request_orders_outline_view_text_and_zoom():
    messages = build_reading_notes_request("幫我整理重點", page_count=41)
    system = messages[0]["content"]

    assert messages[0]["role"] == "system" and messages[1]["role"] == "user"
    assert system.index("doc_outline") < system.index("view_pages") < system.index("read_text") < system.index("zoom")
    assert "41 pages" in messages[1]["content"] and "幫我整理重點" in messages[1]["content"]
    assert FOLLOW_UP_INSTRUCTION not in system


def test_notes_contract_requires_page_citations_and_coverage():
    system = build_reading_notes_request("q", page_count=3)[0]["content"]

    for heading in ("## Reading notes", "## Figures and values", "## Coverage"):
        assert heading in system
    assert "p.<page>" in system
    assert "not read" in system and "read as text only" in system


def test_follow_up_request_embeds_prior_notes():
    messages = build_reading_notes_request("那 IB 到 ER 呢？", page_count=41, prior_notes="- p.29: IB → SA = 14.0")
    system = messages[0]["content"]

    assert FOLLOW_UP_INSTRUCTION in system
    assert "<earlier_notes>\n- p.29: IB → SA = 14.0\n</earlier_notes>" in system
