"""Offline integration: real loop + real document tools over a fixture PDF."""

from __future__ import annotations

import pytest

from services.agent_harness import HarnessBudget, ToolRegistry, run_harness
from services.agent_harness.skills.visual_pdf_read import build_reading_notes_request
from services.agent_harness.tools.document import DocumentSession, build_document_tools
from tests.backend.agent_harness_fakes import ScriptedClient, reply, tool_call


@pytest.fixture()
def session():
    pymupdf = pytest.importorskip("pymupdf")
    document = pymupdf.open()
    for text in ("Intro", "Figure 1", "Method", "References"):
        document.new_page(width=600, height=400).insert_text((40, 60), text)
    data = document.tobytes()
    document.close()
    opened = DocumentSession(data, "deck.pdf")
    yield opened
    opened.close()


@pytest.mark.asyncio
async def test_scripted_visual_read_sees_every_content_page_within_budget(session):
    client = ScriptedClient([
        reply(calls=[tool_call("c1", "doc_outline")]),
        reply(calls=[tool_call("c2", "view_pages", pages=[1, 2, 3])]),
        reply(calls=[tool_call("c3", "zoom", page=2, bbox=[0.0, 0.0, 0.5, 0.5]),
                     tool_call("c4", "read_text", start=4, end=4)]),
        reply("## Reading notes\n- p.2: Figure 1\n## Coverage\n- seen as images: 1-3"),
    ])
    registry = ToolRegistry(build_document_tools(session, "conv")).for_tags({"document"})
    result = await run_harness(
        client, "m", build_reading_notes_request("用圖片讀", page_count=session.page_count), registry,
        HarnessBudget(max_steps=6, max_images=10), conversation_id="conv",
    )

    assert result.stop_reason == "completed"
    assert session.pages_as_image == {1, 2, 3}
    assert session.pages_text_only == {4}
    assert session.pages_unread == []
    assert result.images_used == 4
    assert [s.action for s in result.steps] == ["outline", "view", "zoom", "text"]
    assert "p.2" in result.text


@pytest.mark.asyncio
async def test_image_budget_leaves_pages_unread_and_forces_notes(session):
    client = ScriptedClient([
        reply(calls=[tool_call("c1", "view_pages", pages=[1, 2, 3, 4])]),
        reply("partial notes"),
    ])
    registry = ToolRegistry(build_document_tools(session, "conv"))
    result = await run_harness(
        client, "m", build_reading_notes_request("q", page_count=4), registry,
        HarnessBudget(max_images=2), conversation_id="conv",
    )

    assert result.images_used == 2
    assert result.stop_reason == "max_images"
    assert client.requests[-1]["tool_choice"] == "none"


class SurveyAwareClient:
    """Answer survey calls (no tools) by echoing their page labels; script the loop calls."""

    def __init__(self, loop_script, fail_survey_pages=()):
        self.loop = ScriptedClient(loop_script)
        self.survey_requests = 0
        self.fail_survey_pages = set(fail_survey_pages)
        self.chat = type("Chat", (), {})()
        self.chat.completions = type("Completions", (), {})()
        self.chat.completions.create = self._create

    async def _create(self, **kwargs):
        if "tools" in kwargs:
            return await self.loop._create(**kwargs)
        self.survey_requests += 1
        labels = [p["text"] for p in kwargs["messages"][1]["content"] if p["type"] == "text"]
        pages = [int(label.split()[1].rstrip(":")) for label in labels]
        if self.fail_survey_pages & set(pages):
            raise RuntimeError("batch failed")
        return reply("\n".join(f"- p.{p}: survey" for p in pages))


@pytest.mark.asyncio
async def test_survey_reads_every_page_in_batches_and_keeps_page_order(session):
    from services.agent_harness.skills.visual_pdf_read import survey_document

    client = SurveyAwareClient([])
    batches = []
    notes, prompt_tokens, _ = await survey_document(
        client, "m", session, conversation_id="conv", deadline_seconds=10, batch_size=3,
        on_batch=lambda pages, done, total: batches.append((pages, total)),
    )

    assert client.survey_requests == 2
    assert notes.splitlines() == [f"- p.{p}: survey" for p in range(1, 5)]
    assert session.pages_as_image == {1, 2, 3, 4}
    assert sorted(batches) == [((1, 3), 4), ((4, 4), 4)]
    assert prompt_tokens == 20


@pytest.mark.asyncio
async def test_failed_survey_batch_leaves_pages_unread(session):
    from services.agent_harness.skills.visual_pdf_read import survey_document

    notes, _, _ = await survey_document(SurveyAwareClient([], fail_survey_pages={4}), "m", session,
                                        conversation_id="conv", deadline_seconds=10, batch_size=3)

    assert "p.4" not in notes
    assert session.pages_unread == [4]


@pytest.mark.asyncio
async def test_run_visual_pdf_read_surveys_then_only_zooms(session):
    from services.agent_harness.skills.visual_pdf_read import run_visual_pdf_read

    client = SurveyAwareClient([
        reply(calls=[tool_call("c1", "zoom", page=2, bbox=[0, 0, 0.5, 0.5])]),
        reply("## Reading notes\n- p.2: value 6.2"),
    ])
    events = []
    outcome = await run_visual_pdf_read(
        client, "m", session, "用圖片讀", conversation_id="conv", deadline_seconds=30,
        on_progress=lambda action, pages, done, total: events.append((action, pages)),
    )

    loop_tools = [t["function"]["name"] for t in client.loop.requests[0]["tools"]]
    assert loop_tools == ["zoom", "read_text"]
    assert "<survey_notes>" in client.loop.requests[0]["messages"][0]["content"]
    assert outcome.pages_as_image == [1, 2, 3, 4] and outcome.pages_unread == []
    assert outcome.notes.endswith("6.2")
    assert ("zoom", (2,)) in events and events[0][0] == "view"


@pytest.mark.asyncio
async def test_follow_up_with_prior_notes_skips_survey(session):
    from services.agent_harness.skills.visual_pdf_read import run_visual_pdf_read

    client = SurveyAwareClient([reply("updated notes")])
    outcome = await run_visual_pdf_read(client, "m", session, "第 2 頁呢？", conversation_id="conv",
                                        deadline_seconds=30, prior_notes="- p.2: old")

    assert client.survey_requests == 0
    assert [t["function"]["name"] for t in client.loop.requests[0]["tools"]] == ["view_pages", "zoom", "read_text"]
    assert outcome.survey_notes == "" and outcome.notes == "updated notes"
