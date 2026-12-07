"""PDF圖文精讀 regressions reported from production use.

Each test reproduces one bug a learner hit, so it stays fixed:

1. Turning the toggle on did nothing: the shipped config had the feature off
   (``turn_plan.deep_read_ignored reason=flag_off``).
2. A 14-page image-heavy slide deck restarted the 512 MB instance mid-survey:
   MuPDF's global image store grew about 25 MB per rendered page, and the turn
   ended with "這次沒有產生回答內容".
3. After the store fix the same deck still died right after the survey: a
   full-page zoom rendered 4400x2475 px at 220 DPI before downscaling, which
   added about 180 MB at peak.
4. Near the memory limit the read must stop early, not restart the instance.
5. Heap freed by upload handling was returned only after the survey had
   rendered every page, and the low-memory check counted it as used.

The regenerate bug ("Read 0 pages as images" on a cached follow-up) is covered
by ``test_deep_read_integration.test_follow_up_reuses_cached_notes_and_coverage``
and the frontend ``messageActivity`` / ``TurnProgress`` tests.
"""

from __future__ import annotations

import io
import os

import pytest

from config import Settings
from core import SearchMode
from policies import SearchPolicy
from services.agent_harness.skills.visual_pdf_read import survey_document
from services.agent_harness.tools.document import DocumentSession
from services.orchestration.turn_plan import TurnPlanService, TurnRoute
from tests.backend.test_agent_harness_document_integration import SurveyAwareClient


def test_toggle_runs_deep_read_with_shipped_defaults():
    """Bug 1: the learner's toggle must work without any server env override."""
    defaults = Settings.model_construct()  # field defaults only, no .env / environment
    assert defaults.enable_document_deep_read is True

    plan = TurnPlanService().plan(
        user_message="1. 什麼是拔靴法？",
        search_decision=SearchPolicy().evaluate("1. 什麼是拔靴法？", SearchMode.NEVER),
        settings=defaults, use_rag=False, has_attachments=True, has_pdf=True, deep_read=True,
    )
    assert plan.route == TurnRoute.ATTACHMENT_DEEP_READ
    assert plan.reason_code == "DEEP_READ_TOGGLE"


def _rss_mb() -> int:
    with open("/proc/self/status", encoding="ascii") as status:
        return int(status.read().split("VmRSS:")[1].split()[0]) // 1024


def _image_heavy_deck(pages: int = 8) -> bytes:
    """Slides whose full-page photos decode to about 27 MB each (4000x2250 RGB)."""
    pymupdf = pytest.importorskip("pymupdf")
    from PIL import Image

    document = pymupdf.open()
    for index in range(pages):
        photo = io.BytesIO()
        # A distinct colour per page keeps MuPDF from sharing one decoded image.
        Image.new("RGB", (4000, 2250), (30 * index, 100, 200 - 20 * index)).save(photo, format="JPEG")
        document.new_page(width=1440, height=810).insert_image(pymupdf.Rect(0, 0, 1440, 810),
                                                               stream=photo.getvalue())
    data = document.tobytes()
    document.close()
    return data


@pytest.mark.skipif(not os.path.exists("/proc/self/status"), reason="needs Linux /proc for RSS")
@pytest.mark.asyncio
async def test_survey_of_image_heavy_deck_keeps_memory_flat():
    """Bug 2: surveying every page must not keep decoded slide images in memory.

    Locally this deck grows RSS about 13 MB with the fix and about 193 MB
    without it, so the 80 MB bound separates the two with a wide margin.
    """
    session = DocumentSession(_image_heavy_deck(), "調節中介_ppt.pdf")
    baseline = _rss_mb()
    try:
        notes, _, _ = await survey_document(SurveyAwareClient([]), "m", session,
                                            conversation_id="conv", deadline_seconds=30)
        growth = _rss_mb() - baseline
    finally:
        session.close()

    assert session.pages_as_image == set(range(1, 9))
    assert len(notes.splitlines()) == 8
    assert growth < 80, f"RSS grew {growth} MB while surveying 8 slides"


def test_zoom_and_view_render_at_final_size_not_full_dpi(monkeypatch):
    """Bug 3: MuPDF must never rasterize a slide far beyond the size we keep."""
    pymupdf = pytest.importorskip("pymupdf")
    from services.agent_harness.tools.document import MAX_VIEW_EDGE, MAX_ZOOM_EDGE, VIEW_DPI, ZOOM_DPI

    rendered = []
    original = pymupdf.Page.get_pixmap

    def spy(self, *args, **kwargs):
        pixmap = original(self, *args, **kwargs)
        rendered.append(max(pixmap.width, pixmap.height))
        return pixmap

    monkeypatch.setattr(pymupdf.Page, "get_pixmap", spy)
    session = DocumentSession(_image_heavy_deck(pages=1), "調節中介_ppt.pdf")
    try:
        session.render(1, dpi=VIEW_DPI)                           # 2000 px at full DPI
        session.render(1, dpi=ZOOM_DPI, clip=(0, 0, 1, 1))        # 4400 px at full DPI
        session.render(1, dpi=ZOOM_DPI, clip=(0.1, 0.1, 0.3, 0.3))  # small: keeps 220 DPI
    finally:
        session.close()

    assert rendered[0] <= MAX_VIEW_EDGE
    assert rendered[1] <= MAX_ZOOM_EDGE
    assert abs(rendered[2] - 1440 * 0.2 * ZOOM_DPI / 72) <= 2  # 880 px, full detail


def _text_deck(pages: int) -> bytes:
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for index in range(pages):
        document.new_page(width=600, height=400).insert_text((40, 60), f"Page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


def _headroom_after(monkeypatch, ok_calls: int) -> None:
    """Report plenty of container memory for ``ok_calls`` checks, then 10 MB."""
    from services import memory_diagnostics

    calls = {"n": 0}

    def headroom():
        calls["n"] += 1
        return 1024 * 1024 * 1024 if calls["n"] <= ok_calls else 10 * 1024 * 1024

    monkeypatch.setattr(memory_diagnostics, "memory_headroom_bytes", headroom)


@pytest.mark.asyncio
async def test_low_memory_mid_read_still_answers_from_pages_read(monkeypatch):
    """Bug 4: near the memory limit the read stops early instead of the instance restarting.

    The second survey batch and the zoom are refused, and the answer is still
    written from the first batch with the unread pages disclosed.
    """
    from services.agent_harness.skills.visual_pdf_read import run_visual_pdf_read
    from tests.backend.agent_harness_fakes import reply, tool_call

    _headroom_after(monkeypatch, ok_calls=6)  # exactly the first survey batch of 6 pages
    session = DocumentSession(_text_deck(8), "deck.pdf", min_headroom_bytes=128 * 1024 * 1024)
    client = SurveyAwareClient([
        reply(calls=[tool_call("c1", "zoom", page=2, bbox=[0, 0, 0.5, 0.5])]),
        reply("## Reading notes\n- p.2: from the survey"),
    ])
    try:
        outcome = await run_visual_pdf_read(client, "m", session, "q", conversation_id="conv",
                                            deadline_seconds=30)
    finally:
        session.close()

    assert outcome.pages_as_image == [1, 2, 3, 4, 5, 6]
    assert outcome.pages_unread == [7, 8]
    assert outcome.notes.endswith("from the survey")
    tool_message = client.loop.requests[1]["messages"][-1]
    assert tool_message["role"] == "tool" and "error" in str(tool_message["content"])


@pytest.mark.asyncio
async def test_low_memory_before_deep_read_falls_back_to_normal_path(monkeypatch, caplog):
    from types import SimpleNamespace

    from services.orchestration.deep_read import DeepReadSource, run_deep_read

    _headroom_after(monkeypatch, ok_calls=0)
    caplog.set_level("INFO")
    settings = SimpleNamespace(document_deep_read_min_headroom_mb=128.0, document_deep_read_max_pages=80,
                               document_deep_read_model="m", document_deep_read_budget_seconds=30.0,
                               document_deep_read_max_steps=3, document_deep_read_max_images=4)
    client = SurveyAwareClient([])

    run = await run_deep_read(client, conversation_id="conv", last_user_msg="q",
                              source=DeepReadSource("x.pdf", _text_deck(2)), settings=settings)

    assert run is None and client.survey_requests == 0
    assert "reason=low_memory" in caplog.text and "stage=deep_read_started" in caplog.text


@pytest.mark.asyncio
async def test_freed_heap_is_handed_back_before_the_survey_renders(monkeypatch, caplog):
    """Bug 5: freed heap must be returned before the headroom check and the survey.

    Production (2026-12-07 09:02) started deep read at 358 MB RSS and the survey
    then *lowered* RSS to 297 MB: heap that upload handling had already freed but
    glibc had not returned. It was counted as used, so the low-memory check passed
    with about 6 MB to spare, and the first release ran only after every survey
    page had been rendered.
    """
    from types import SimpleNamespace

    from services import memory_diagnostics
    from services.orchestration.deep_read import DeepReadSource, run_deep_read
    from tests.backend.agent_harness_fakes import reply

    events: list[str] = []
    monkeypatch.setattr(memory_diagnostics, "release_memory", lambda: events.append("release"))
    monkeypatch.setattr(memory_diagnostics, "memory_headroom_bytes",
                        lambda: events.append("headroom check") or 1024 * 1024 * 1024)
    original_render = DocumentSession.render

    def render(self, *args, **kwargs):
        events.append("render")
        return original_render(self, *args, **kwargs)

    monkeypatch.setattr(DocumentSession, "render", render)
    caplog.set_level("INFO")
    settings = SimpleNamespace(document_deep_read_min_headroom_mb=128.0, document_deep_read_max_pages=80,
                               document_deep_read_model="m", document_deep_read_budget_seconds=30.0,
                               document_deep_read_max_steps=3, document_deep_read_max_images=4)
    client = SurveyAwareClient([reply("## Reading notes\n- p.1: from the survey")])

    run = await run_deep_read(client, conversation_id="conv", last_user_msg="q",
                              source=DeepReadSource("x.pdf", _text_deck(2)), settings=settings)

    assert run is not None and client.survey_requests == 1
    assert events[:2] == ["release", "headroom check"], events
    assert events.index("release") < events.index("render")
    assert "stage=deep_read_memory_released" in caplog.text
