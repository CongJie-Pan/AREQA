"""Offline tests for the tool-result image probe (no network)."""

from __future__ import annotations

import pytest

from scripts.probe_tool_image_results import (
    build_tool_result_messages,
    render_page_png,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.fixture()
def two_page_pdf(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for label in ("first", "second"):
        page = document.new_page(width=400, height=300)
        page.insert_text((40, 60), label)
    path = tmp_path / "fixture.pdf"
    document.save(str(path))
    document.close()
    return path


def test_render_page_png_returns_bounded_png(two_page_pdf):
    png = render_page_png(two_page_pdf, 2, dpi=72)

    assert png.startswith(PNG_SIGNATURE)
    assert 100 < len(png) < 200_000


def test_render_page_png_rejects_out_of_range_page(two_page_pdf):
    with pytest.raises(ValueError):
        render_page_png(two_page_pdf, 3)


def test_tool_image_pattern_puts_image_inside_tool_message():
    messages = build_tool_result_messages("tool_image", "call_1", 29, PNG_SIGNATURE)

    assert len(messages) == 1
    assert messages[0]["role"] == "tool"
    assert messages[0]["tool_call_id"] == "call_1"
    kinds = [part["type"] for part in messages[0]["content"]]
    assert kinds == ["text", "image_url"]
    assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_user_followup_pattern_sends_text_receipt_then_user_image():
    messages = build_tool_result_messages("user_followup_image", "call_1", 29, PNG_SIGNATURE)

    assert [m["role"] for m in messages] == ["tool", "user"]
    assert isinstance(messages[0]["content"], str)
    assert messages[1]["content"][1]["type"] == "image_url"


def test_unknown_pattern_is_rejected():
    with pytest.raises(ValueError):
        build_tool_result_messages("inline", "call_1", 1, PNG_SIGNATURE)
