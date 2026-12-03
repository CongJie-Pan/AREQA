"""Scripted fake OpenAI-compatible client for agent harness tests."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any


def tool_call(call_id: str, name: str, **args: Any) -> SimpleNamespace:
    """Build one fake tool call."""
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def reply(content: str = "", calls: list[SimpleNamespace] | None = None) -> SimpleNamespace:
    """Build one fake chat completion with optional tool calls and usage."""
    message = SimpleNamespace(content=content, tool_calls=calls or None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


class ScriptedClient:
    """Return scripted replies in order and record every request.

    ``delay`` makes each call sleep, to exercise deadlines. An ``Exception``
    in the script is raised instead of returned.
    """

    def __init__(self, script: list[Any], delay: float = 0.0) -> None:
        self._script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.delay = delay
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        if self.delay:
            await asyncio.sleep(self.delay)
        if not self._script:
            return reply("final notes")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
