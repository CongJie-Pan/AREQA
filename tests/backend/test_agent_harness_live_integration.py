"""Opt-in live integration tests for the agent harness.

These call OpenRouter with paid models and are skipped unless
``RUN_AGENT_HARNESS_INTEGRATION=1``. They print nothing beyond pytest's own
pass/fail output; prompts and model output are never logged.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest
import pytest_asyncio

from services.agent_harness import HarnessBudget, ToolRegistry, ToolResult, ToolSpec, run_harness

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_AGENT_HARNESS_INTEGRATION") != "1",
    reason="set RUN_AGENT_HARNESS_INTEGRATION=1 to call live OpenRouter models",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[2]
DECK = ROOT / "temp" / "test_pdf.pdf"
LIVE_MODEL = os.environ.get("AGENT_HARNESS_LIVE_MODEL", "google/gemini-3.8-flash")


@pytest_asyncio.fixture()
async def live_client():
    from dotenv import dotenv_values
    from openai import AsyncOpenAI

    key = dotenv_values(ROOT / ".env").get("OPENROUTER_API_KEY")
    if not key:
        pytest.skip("OPENROUTER_API_KEY missing")
    async with AsyncOpenAI(api_key=key, base_url="https://openrouter.ai/api/v1", max_retries=1) as client:
        yield client


@pytest.mark.asyncio
async def test_live_tool_round_trip_completes(live_client):
    seen: list[int] = []

    async def echo_number(args):
        seen.append(int(args["n"]))
        return ToolResult(text=str(int(args["n"]) * 3))

    registry = ToolRegistry([ToolSpec(
        name="triple", description="Return n multiplied by 3.",
        parameters={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]},
        tag="compute", executor=echo_number,
    )])
    result = await run_harness(
        live_client, LIVE_MODEL,
        [{"role": "user", "content": "Use the triple tool on 14, then reply with the result only."}],
        registry, HarnessBudget(max_steps=3, deadline_seconds=60, final_reserve_seconds=15),
        conversation_id="live-test",
    )

    assert seen == [14]
    assert "42" in result.text
    assert result.stop_reason == "completed"


@pytest.mark.asyncio
async def test_live_visual_read_of_deck_finds_figure_only_value(live_client):
    if not DECK.exists():
        pytest.skip("temp/test_pdf.pdf not present")
    from services.agent_harness.skills.visual_pdf_read import run_visual_pdf_read
    from services.agent_harness.tools.document import DocumentSession

    session = DocumentSession(DECK.read_bytes(), "deck.pdf")
    try:
        outcome = await run_visual_pdf_read(
            live_client, LIVE_MODEL, session,
            "請用圖片讀這份簡報。第 29 頁 Control 組的網路圖中 IB 到 ER 是多少？",
            conversation_id="live-test", deadline_seconds=120, extra_body={"reasoning": {"max_tokens": 512}},
        )
    finally:
        session.close()

    assert outcome.pages_as_image == list(range(1, 42))
    assert "6.2" in outcome.notes
    assert len(outcome.steps) <= 4
    print(f"\nlive deck: stop={outcome.stop_reason} steps={[s.action for s in outcome.steps]} "
          f"elapsed_ms={outcome.elapsed_ms} tokens={outcome.prompt_tokens}/{outcome.completion_tokens}")


@pytest.mark.asyncio
async def test_live_deep_read_stage_builds_cited_instruction(live_client):
    """Phase 4 smoke: the orchestration stage reads the deck and cites the figure-only value."""
    if not DECK.exists():
        pytest.skip("temp/test_pdf.pdf not present")
    from types import SimpleNamespace

    from services.orchestration.deep_read import DeepReadSource, build_deep_read_instruction, run_deep_read

    frames = []
    settings = SimpleNamespace(document_deep_read_model=LIVE_MODEL, document_deep_read_budget_seconds=120.0,
                               document_deep_read_max_steps=4, document_deep_read_max_images=6,
                               document_deep_read_max_pages=80)
    from services.agent_harness.cache import DeepReadCache

    cache = DeepReadCache()
    run = await run_deep_read(
        live_client, conversation_id="live-test", settings=settings, cache=cache,
        last_user_msg="請用圖片讀這份簡報。第 29 頁 Control 組的網路圖中 IB 到 ER 是多少？",
        source=DeepReadSource("deck.pdf", DECK.read_bytes()),
        progress=lambda step, current, total, **detail: frames.append(detail.get("action")),
    )

    assert run is not None and not run.cache_hit
    instruction = build_deep_read_instruction(run.outcome, pdf_count=1)
    assert "6.2" in instruction and "以圖片看過: 1-41" in instruction
    assert frames[0] == "outline" and "view" in frames

    frames.clear()
    follow_up = await run_deep_read(
        live_client, conversation_id="live-test", settings=settings, cache=cache,
        last_user_msg="那第 29 頁 IB 到 SA 呢？",
        source=DeepReadSource("deck.pdf", DECK.read_bytes()),
        progress=lambda step, current, total, **detail: frames.append(detail.get("action")),
    )
    assert follow_up is not None and follow_up.cache_hit
    assert "view" not in frames[1:2] or len(frames) <= 4
    assert follow_up.outcome.elapsed_ms < run.outcome.elapsed_ms
    assert "14.0" in follow_up.outcome.notes
    print(f"\nlive stage: first_ms={run.outcome.elapsed_ms} follow_up_ms={follow_up.outcome.elapsed_ms} "
          f"follow_up_frames={frames} crops={len(run.candidates)}")
