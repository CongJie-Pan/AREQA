"""Unit tests for the harness tool registry."""

from __future__ import annotations

import pytest

from services.agent_harness import ToolRegistry, ToolResult, ToolSpec


async def _noop(args):
    return ToolResult(text="ok")


def _spec(name: str, tag: str = "document") -> ToolSpec:
    return ToolSpec(name=name, description=name, parameters={"type": "object"}, tag=tag, executor=_noop)


def test_for_tags_keeps_only_granted_tools_in_order():
    registry = ToolRegistry([_spec("a"), _spec("web", tag="web"), _spec("b")])
    narrowed = registry.for_tags({"document"})

    assert [s["function"]["name"] for s in narrowed.schemas()] == ["a", "b"]
    assert narrowed.get("web") is None
    assert len(registry) == 3


def test_duplicate_names_are_rejected():
    registry = ToolRegistry([_spec("a")])
    with pytest.raises(ValueError):
        registry.register(_spec("a"))


def test_unknown_tag_is_rejected():
    with pytest.raises(ValueError):
        _spec("x", tag="filesystem")


def test_schema_shape_matches_chat_completions_function_tool():
    schema = _spec("view").schema()

    assert schema == {
        "type": "function",
        "function": {"name": "view", "description": "view", "parameters": {"type": "object"}},
    }
