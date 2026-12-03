"""Data contracts for the bounded agent harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

# Permission tags. A route grants tags; the model can only call tools whose tag
# was granted, so e.g. ``web`` tools never reach the model unless the learner
# chose search.
TOOL_TAGS = frozenset({"document", "compute", "web"})


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What one tool call returns to the model.

    Attributes:
        text: Short text for the model. Never logged.
        images: PNG bytes to show the model as image parts.
        is_error: Whether the call failed; the model sees ``text`` as the error.
        pages: Safe page metadata for progress frames, e.g. ``(7, 12)`` or ``(29,)``.
    """

    text: str
    images: tuple[bytes, ...] = ()
    is_error: bool = False
    pages: tuple[int, ...] = ()


ToolExecutor = Callable[[dict[str, Any]], Awaitable[ToolResult]]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One tool the harness may offer to the model.

    Attributes:
        name: Function name exposed to the model.
        description: Model-facing description.
        parameters: JSON schema of the arguments.
        tag: Permission tag from ``TOOL_TAGS``.
        executor: Async function that runs the tool. Exceptions become error
            tool results; they never escape the loop.
        progress_action: Stable action code for learner progress frames, or
            ``None`` for tools that should not appear in progress.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    tag: str
    executor: ToolExecutor
    progress_action: str | None = None

    def __post_init__(self) -> None:
        if self.tag not in TOOL_TAGS:
            raise ValueError(f"unknown tool tag: {self.tag}")

    def schema(self) -> dict[str, Any]:
        """Return the Chat Completions function schema for this tool."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass(frozen=True, slots=True)
class HarnessBudget:
    """Hard limits for one harness run.

    Attributes:
        max_steps: Maximum model calls, including the forced final answer.
        max_images: Maximum images returned to the model across the run.
        deadline_seconds: Wall-clock budget for the whole run.
        final_reserve_seconds: Time kept back for the forced text-only call.
        max_tokens_per_call: Output cap for each model call.
    """

    max_steps: int = 8
    max_images: int = 48
    deadline_seconds: float = 90.0
    final_reserve_seconds: float = 20.0
    max_tokens_per_call: int = 4000


@dataclass(frozen=True, slots=True)
class HarnessStep:
    """Safe record of one executed tool call (no arguments text, no output)."""

    index: int
    tool: str
    ok: bool
    duration_ms: int
    image_count: int
    action: str | None = None
    pages: tuple[int, ...] = ()


@dataclass(slots=True)
class HarnessResult:
    """Outcome of one harness run.

    Attributes:
        text: Final model text (evidence for the answer pipeline). Never logged.
        stop_reason: ``completed``, ``max_steps``, ``max_images``, ``deadline``
            or ``empty_answer`` (the model stopped without text; a final call recovered it).
        steps: Executed tool calls in order.
        images_used: Images returned to the model.
        prompt_tokens: Summed prompt tokens reported by the provider.
        completion_tokens: Summed completion tokens reported by the provider.
        elapsed_ms: Wall-clock duration.
    """

    text: str
    stop_reason: str
    steps: list[HarnessStep] = field(default_factory=list)
    images_used: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    elapsed_ms: int = 0
