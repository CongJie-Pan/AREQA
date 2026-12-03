"""Tool registry with permission-tag filtering."""

from __future__ import annotations

from typing import Any, Iterable

from services.agent_harness.types import ToolSpec


class ToolRegistry:
    """Ordered set of tools; routes narrow it by permission tag.

    Invariant: a registry returned by ``for_tags`` contains only tools whose tag
    was granted, and the loop executes nothing outside its registry.
    """

    def __init__(self, tools: Iterable[ToolSpec] = ()) -> None:
        """Create a registry, registering ``tools`` in order."""
        self._tools: dict[str, ToolSpec] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: ToolSpec) -> None:
        """Add a tool.

        Raises:
            ValueError: If a tool with the same name is already registered.
        """
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    def for_tags(self, tags: Iterable[str]) -> "ToolRegistry":
        """Return a new registry holding only tools with a granted tag."""
        granted = frozenset(tags)
        return ToolRegistry(tool for tool in self._tools.values() if tool.tag in granted)

    def get(self, name: str) -> ToolSpec | None:
        """Return the tool named ``name`` or ``None``."""
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        """Return function schemas in registration order."""
        return [tool.schema() for tool in self._tools.values()]

    def __len__(self) -> int:
        return len(self._tools)
