"""PDF圖文精讀 regressions reported from production use.

Each test reproduces one bug a learner hit, so it stays fixed:

1. Turning the toggle on did nothing: the shipped config had the feature off
   (``turn_plan.deep_read_ignored reason=flag_off``).
2. A 14-page image-heavy slide deck restarted the 512 MB instance mid-survey:
   MuPDF's global image store grew about 25 MB per rendered page, and the turn
   ended with "這次沒有產生回答內容".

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
