"""Unit tests for the bounded harness loop (scripted fake model, no network)."""

from __future__ import annotations

import logging

import pytest

from services.agent_harness import (
    HarnessBudget,
    HarnessError,
    ToolRegistry,
    ToolResult,
    ToolSpec,
    run_harness,
)
from tests.backend.agent_harness_fakes import ScriptedClient, reply, tool_call

SECRET_TEXT = "SECRET-PAGE-TEXT"


def _tool(name: str, tag: str = "document", calls: list | None = None, fail: bool = False) -> ToolSpec:
    async def executor(args):
        if calls is not None:
            calls.append(args)
        if fail:
            raise RuntimeError("boom")
        return ToolResult(text=SECRET_TEXT, pages=(1,))

    return ToolSpec(name=name, description=name, parameters={"type": "object"}, tag=tag,
                    executor=executor, progress_action="view")


def _messages():
    return [{"role": "user", "content": "question"}]


@pytest.mark.asyncio
async def test_completes_when_model_stops_calling_tools():
    client = ScriptedClient([reply(calls=[tool_call("c1", "view")]), reply("notes")])
    result = await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]), HarnessBudget(),
                               conversation_id="conv")

    assert result.text == "notes"
    assert result.stop_reason == "completed"
    assert [s.tool for s in result.steps] == ["view"]
    assert result.prompt_tokens == 20 and result.completion_tokens == 10
    assert client.requests[0]["tool_choice"] == "auto"


@pytest.mark.asyncio
async def test_step_budget_forces_text_only_final_call():
    # Second request is the forced text-only call; the model would keep looping otherwise.
    client = ScriptedClient([reply(calls=[tool_call("c0", "view")]), reply("forced")])
    result = await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]),
                               HarnessBudget(max_steps=2), conversation_id="conv")

    assert result.stop_reason == "max_steps"
    assert result.text == "forced"
    assert len(client.requests) == 2
    assert client.requests[-1]["tool_choice"] == "none"
    assert client.requests[-1]["messages"][-1]["role"] == "user"


@pytest.mark.asyncio
async def test_deadline_stops_tool_rounds_but_keeps_final_answer():
    client = ScriptedClient([reply(calls=[tool_call("c1", "view")]), reply("late")], delay=0.3)
    budget = HarnessBudget(deadline_seconds=0.6, final_reserve_seconds=0.5)
    result = await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]), budget,
                               conversation_id="conv")

    assert result.stop_reason == "deadline"
    assert client.requests[-1]["tool_choice"] == "none"


@pytest.mark.asyncio
async def test_provider_error_raises_harness_error():
    client = ScriptedClient([RuntimeError("upstream down")])
    with pytest.raises(HarnessError) as error:
        await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]), HarnessBudget(),
                          conversation_id="conv")
    assert error.value.reason == "provider_error"


@pytest.mark.asyncio
async def test_tool_outside_granted_tags_is_never_executed():
    web_calls: list = []
    full = ToolRegistry([_tool("view"), _tool("search", tag="web", calls=web_calls)])
    client = ScriptedClient([reply(calls=[tool_call("c1", "search", q="x")]), reply("done")])
    result = await run_harness(client, "m", _messages(), full.for_tags({"document"}), HarnessBudget(),
                               conversation_id="conv")

    assert web_calls == []
    tool_message = client.requests[1]["messages"][-1]
    assert tool_message["role"] == "tool" and "not available" in tool_message["content"]
    assert result.steps[0].ok is False


@pytest.mark.asyncio
async def test_tool_exception_becomes_error_result_and_is_logged_safely(caplog):
    client = ScriptedClient([reply(calls=[tool_call("c1", "view")]), reply("done")])
    caplog.set_level(logging.INFO, logger="services.agent_harness.loop")
    result = await run_harness(client, "m", _messages(), ToolRegistry([_tool("view", fail=True)]),
                               HarnessBudget(), conversation_id="conv")

    assert result.text == "done"
    assert client.requests[1]["messages"][-1]["content"] == "error: the tool failed"
    events = [r.getMessage() for r in caplog.records]
    assert any(e.startswith("agent_harness.tool_failed") and "reason=RuntimeError" in e for e in events)
    assert any(e.startswith("agent_harness.completed") for e in events)


@pytest.mark.asyncio
async def test_logs_never_contain_tool_output_or_model_text(caplog):
    client = ScriptedClient([reply(calls=[tool_call("c1", "view")]), reply(SECRET_TEXT)])
    caplog.set_level(logging.DEBUG)
    await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]), HarnessBudget(),
                      conversation_id="conv")

    assert all(SECRET_TEXT not in r.getMessage() for r in caplog.records)
    step_events = [r.getMessage() for r in caplog.records if "agent_harness.step_completed" in r.getMessage()]
    assert step_events and "conversation_id=conv" in step_events[0] and "tool=view" in step_events[0]


@pytest.mark.asyncio
async def test_image_budget_truncates_images_and_stops():
    async def two_images(args):
        return ToolResult(text="pages", images=(b"a", b"b"))

    spec = ToolSpec(name="view", description="v", parameters={"type": "object"}, tag="document",
                    executor=two_images)
    client = ScriptedClient([reply(calls=[tool_call("c1", "view")]), reply(calls=[tool_call("c2", "view")])])
    result = await run_harness(client, "m", _messages(), ToolRegistry([spec]),
                               HarnessBudget(max_images=1), conversation_id="conv")

    assert result.images_used == 1
    assert result.stop_reason == "max_images"


@pytest.mark.asyncio
async def test_progress_callback_receives_each_step_and_failures_are_ignored():
    seen = []

    def callback(step, images_used):
        seen.append((step.index, step.action, step.pages))
        raise ValueError("ui gone")

    client = ScriptedClient([reply(calls=[tool_call("c1", "view"), tool_call("c2", "view")]), reply("ok")])
    result = await run_harness(client, "m", _messages(), ToolRegistry([_tool("view")]), HarnessBudget(),
                               conversation_id="conv", on_progress=callback)

    assert result.text == "ok"
    assert seen == [(1, "view", (1,)), (2, "view", (1,))]


@pytest.mark.asyncio
async def test_without_tools_makes_one_plain_call():
    client = ScriptedClient([reply("plain")])
    result = await run_harness(client, "m", _messages(), ToolRegistry(), HarnessBudget(), conversation_id="c")

    assert result.text == "plain"
    assert "tools" not in client.requests[0]
