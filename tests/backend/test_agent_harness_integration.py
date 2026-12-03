"""Offline integration: real loop + real registry + real async tools, scripted model."""

from __future__ import annotations

import asyncio

import pytest

from services.agent_harness import HarnessBudget, ToolRegistry, ToolResult, ToolSpec, run_harness
from tests.backend.agent_harness_fakes import ScriptedClient, reply, tool_call

PNG = b"\x89PNG\r\n\x1a\nfake"


async def _text_tool(args):
    await asyncio.sleep(0)
    return ToolResult(text=f"outline for {args.get('doc', 'doc')}")


async def _image_tool(args):
    await asyncio.sleep(0)
    return ToolResult(text=f"page {args['page']}", images=(PNG,), pages=(args["page"],))


def _registry() -> ToolRegistry:
    return ToolRegistry([
        ToolSpec(name="outline", description="o", parameters={"type": "object"}, tag="document",
                 executor=_text_tool, progress_action="outline"),
        ToolSpec(name="view", description="v", parameters={"type": "object"}, tag="document",
                 executor=_image_tool, progress_action="view"),
    ])


@pytest.mark.asyncio
@pytest.mark.parametrize("pattern", ["tool_image", "user_followup_image"])
async def test_transcript_carries_text_and_image_results(pattern):
    client = ScriptedClient([
        reply(calls=[tool_call("c1", "outline")]),
        reply(calls=[tool_call("c2", "view", page=29)]),
        reply("notes: p29 IB->ER 6.2"),
    ])
    result = await run_harness(client, "m", [{"role": "user", "content": "q"}], _registry(), HarnessBudget(),
                               conversation_id="conv", image_pattern=pattern)

    assert result.text.startswith("notes")
    assert [(s.action, s.pages) for s in result.steps] == [("outline", ()), ("view", (29,))]
    final_messages = client.requests[-1]["messages"]
    assert final_messages[2] == {"role": "tool", "tool_call_id": "c1", "content": "outline for doc"}
    if pattern == "tool_image":
        image_message = final_messages[-1]
        assert image_message["role"] == "tool"
        assert image_message["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    else:
        assert final_messages[-2]["role"] == "tool"
        assert final_messages[-1]["role"] == "user"
        assert final_messages[-1]["content"][1]["type"] == "image_url"
    assert result.images_used == 1


@pytest.mark.asyncio
async def test_input_messages_are_not_mutated():
    original = [{"role": "user", "content": "q"}]
    client = ScriptedClient([reply(calls=[tool_call("c1", "outline")]), reply("done")])
    await run_harness(client, "m", original, _registry(), HarnessBudget(), conversation_id="conv")

    assert original == [{"role": "user", "content": "q"}]
