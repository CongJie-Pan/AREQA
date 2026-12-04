"""Unit tests for PDF圖文精讀 document tools (fixture PDF, no network)."""

from __future__ import annotations

import io
import logging

import pytest

from services.agent_harness.tools.document import MAX_VIEW_BATCH, DocumentSession, build_document_tools

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PAGE_TEXT = ["Intro page", "Figure 1 results chart", "References list"]


@pytest.fixture()
def pdf_bytes():
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for text in PAGE_TEXT:
        page = document.new_page(width=600, height=400)
        page.insert_text((40, 60), text)
        if "Figure" in text:
            for i in range(10):
                page.draw_rect(pymupdf.Rect(300 + i * 5, 100, 320 + i * 5, 300))
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture()
def tools(pdf_bytes):
    session = DocumentSession(pdf_bytes, "deck.pdf")
    yield session, {spec.name: spec for spec in build_document_tools(session, "conv")}
    session.close()


@pytest.mark.asyncio
async def test_outline_lists_every_page_and_flags_figures(tools):
    session, specs = tools
    result = await specs["doc_outline"].executor({})

    lines = result.text.splitlines()
    assert lines[0].startswith("deck.pdf: 3 pages")
    assert lines[2].startswith("2 | figure | Figure 1")
    assert lines[1].startswith("1 | - |")


@pytest.mark.asyncio
async def test_view_pages_returns_one_valid_png_per_page_and_tracks_coverage(tools):
    session, specs = tools
    result = await specs["view_pages"].executor({"pages": [2, 1]})

    assert not result.is_error
    assert len(result.images) == 2 and all(img.startswith(PNG_SIGNATURE) for img in result.images)
    assert result.pages == (1, 2)
    assert session.pages_as_image == {1, 2}
    assert session.pages_unread == [3]


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [{"pages": [99]}, {"pages": []}, {"pages": "1"},
                                  {"pages": list(range(1, MAX_VIEW_BATCH + 2))}])
async def test_view_pages_rejects_bad_arguments_without_raising(tools, args):
    _, specs = tools
    result = await specs["view_pages"].executor(args)

    assert result.is_error and not result.images


@pytest.mark.asyncio
async def test_zoom_crop_matches_bbox_aspect_ratio(tools):
    from PIL import Image

    _, specs = tools
    result = await specs["zoom"].executor({"page": 2, "bbox": [0.5, 0.2, 0.8, 0.6]})

    assert not result.is_error and result.pages == (2,)
    width, height = Image.open(io.BytesIO(result.images[0])).size
    expected = (0.3 * 600) / (0.4 * 400)
    assert abs(width / height - expected) < 0.05


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"page": 9, "bbox": [0, 0, 1, 1]},
    {"page": 1, "bbox": [0.5, 0.5, 0.4, 0.9]},
    {"page": 1, "bbox": [0.1, 0.1, 0.12, 0.12]},
    {"page": 1, "bbox": "all"},
])
async def test_zoom_rejects_bad_arguments_without_raising(tools, args):
    _, specs = tools
    result = await specs["zoom"].executor(args)

    assert result.is_error and not result.images


@pytest.mark.asyncio
async def test_read_text_marks_text_only_pages_but_not_already_viewed_ones(tools):
    session, specs = tools
    await specs["view_pages"].executor({"pages": [2]})
    result = await specs["read_text"].executor({"start": 2, "end": 3})

    assert "--- page 3 ---" in result.text and "References list" in result.text
    assert session.pages_text_only == {3}
    assert session.pages_as_image == {2}


@pytest.mark.asyncio
async def test_page_cache_skips_re_rendering(pdf_bytes):
    class Cache:
        def __init__(self):
            self.store, self.hits = {}, 0

        def get_page(self, key):
            if key in self.store:
                self.hits += 1
            return self.store.get(key)

        def put_page(self, key, png):
            self.store[key] = png

    cache = Cache()
    session = DocumentSession(pdf_bytes, cache=cache, cache_key="conv:hash")
    view = {s.name: s for s in build_document_tools(session)}["view_pages"]
    first = await view.executor({"pages": [1]})
    second = await view.executor({"pages": [1]})
    session.close()

    assert cache.hits == 1 and first.images == second.images


@pytest.mark.asyncio
async def test_logs_carry_counts_not_page_text(tools, caplog):
    _, specs = tools
    caplog.set_level(logging.INFO, logger="services.agent_harness.tools.document")
    await specs["read_text"].executor({"start": 1, "end": 3})

    messages = [r.getMessage() for r in caplog.records]
    assert any("agent_harness.document_tool_completed" in m and "tool=read_text pages=3" in m for m in messages)
    assert all(text not in m for m in messages for text in PAGE_TEXT)



def test_every_render_empties_mupdf_image_store(pdf_bytes, monkeypatch):
    """Decoded slide images must not pile up in MuPDF's global store.

    On an image-heavy 14-page deck the store grew about 25 MB per page and the
    512 MB instance restarted mid-survey. PyMuPDF does not report the store size,
    so the test checks the store is emptied after each render.
    """
    pymupdf = pytest.importorskip("pymupdf")
    calls = []
    monkeypatch.setattr(pymupdf.TOOLS, "store_shrink", lambda percent: calls.append(percent))
    session = DocumentSession(pdf_bytes, "slides.pdf")
    session.render(1, dpi=100)
    session.render(2, dpi=220, clip=(0.1, 0.1, 0.5, 0.5))
    session.close()
    assert calls == [100, 100]
