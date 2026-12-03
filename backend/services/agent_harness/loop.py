"""The bounded tool loop.

Invariants:
* The loop executes only tools present in the registry it was given.
* Every stop caused by a budget ends with one text-only call
  (``tool_choice="none"``), so the caller always gets evidence text.
* Tool exceptions become error tool results and never escape.
* Provider errors and a deadline that leaves no room for the final call raise
  ``HarnessError`` so the caller can fall back to its non-agent path.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from typing import Any, Awaitable, Callable

from services.agent_harness.registry import ToolRegistry
from services.agent_harness.types import HarnessBudget, HarnessResult, HarnessStep, ToolResult

logger = logging.getLogger(__name__)

IMAGE_PATTERNS = ("tool_image", "user_followup_image")
FINAL_CALL_INSTRUCTION = (
    "The tool budget for this task is used up. Do not call tools. Using only what you have "
    "already seen, write your final result now."
)

ProgressCallback = Callable[[HarnessStep, int], Any]


class HarnessError(RuntimeError):
    """Raised when the run cannot produce a result; ``reason`` is a safe code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def png_data_uri(png: bytes) -> str:
    """Encode PNG bytes as a data URI for image parts."""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def append_tool_result(
    messages: list[dict[str, Any]], pattern: str, call_id: str, result: ToolResult,
) -> None:
    """Append one tool result to ``messages`` using the chosen image pattern.

    Args:
        messages: Conversation being built for the next model call.
        pattern: ``tool_image`` puts images inside the tool message;
            ``user_followup_image`` sends a text receipt and then the images in
            a user message, for providers that reject image tool content.
        call_id: Tool call id being answered.
        result: Tool output.
    """
    if not result.images:
        messages.append({"role": "tool", "tool_call_id": call_id, "content": result.text})
        return
    image_parts = [{"type": "image_url", "image_url": {"url": png_data_uri(png)}} for png in result.images]
    if pattern == "user_followup_image":
        messages.append({"role": "tool", "tool_call_id": call_id, "content": result.text + " (images follow)"})
        messages.append({"role": "user", "content": [{"type": "text", "text": "[tool result images]"}, *image_parts]})
        return
    messages.append({
        "role": "tool",
        "tool_call_id": call_id,
        "content": [{"type": "text", "text": result.text}, *image_parts],
    })


async def _call_model(client: Any, timeout: float, **kwargs: Any) -> Any:
    try:
        return await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise HarnessError("deadline") from exc
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # Any provider failure ends the run; the caller falls back.
        raise HarnessError("provider_error") from exc


def _add_usage(result: HarnessResult, response: Any) -> None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    result.prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
    result.completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)


async def _execute(registry: ToolRegistry, name: str, raw_args: str, conversation_id: str) -> ToolResult:
    tool = registry.get(name)
    if tool is None:
        # Not offered on this route: never executed, reported back as an error.
        return ToolResult(text=f"error: tool '{name}' is not available", is_error=True)
    try:
        args = json.loads(raw_args or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
    except ValueError:
        return ToolResult(text="error: arguments must be a JSON object", is_error=True)
    try:
        return await tool.executor(args)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(
            "agent_harness.tool_failed conversation_id=%s tool=%s reason=%s",
            conversation_id, name, type(exc).__name__,
        )
        return ToolResult(text="error: the tool failed", is_error=True)


async def run_harness(
    client: Any,
    model: str,
    messages: list[dict[str, Any]],
    registry: ToolRegistry,
    budget: HarnessBudget,
    *,
    conversation_id: str,
    on_progress: ProgressCallback | None = None,
    image_pattern: str = "tool_image",
    extra_body: dict[str, Any] | None = None,
    before_final: Callable[[], Awaitable[Any]] | None = None,
) -> HarnessResult:
    """Run the model with ``registry`` tools until it answers or a budget ends.

    Args:
        client: OpenAI-compatible async client (OpenRouter Chat Completions).
        model: Model id.
        messages: Initial messages; the list is copied, not mutated.
        registry: Tools the route granted. Nothing else can execute.
        budget: Hard limits for this run.
        conversation_id: Correlation id for safe logs.
        on_progress: Optional ``(step, images_used)`` callback after each tool
            call. It may be sync or async; its failures are ignored.
        image_pattern: How images are returned (see ``append_tool_result``).
        extra_body: Optional provider fields (e.g. a reasoning cap).
        before_final: Optional async hook awaited right before the forced
            text-only call (used to show a "writing notes" progress step).

    Returns:
        ``HarnessResult`` with final text, stop reason and a safe step trace.

    Raises:
        HarnessError: ``provider_error`` or ``deadline`` when no final text
            could be produced.
    """
    if image_pattern not in IMAGE_PATTERNS:
        raise ValueError(f"unknown image pattern: {image_pattern}")
    started = time.monotonic()
    deadline = started + budget.deadline_seconds
    conversation = list(messages)
    tools = registry.schemas()
    result = HarnessResult(text="", stop_reason="completed")
    stop_reason: str | None = None
    base_kwargs: dict[str, Any] = {"model": model, "max_tokens": budget.max_tokens_per_call}
    if extra_body:
        base_kwargs["extra_body"] = extra_body

    if not tools:
        response = await _call_model(client, budget.deadline_seconds, messages=conversation, **base_kwargs)
        _add_usage(result, response)
        result.text = response.choices[0].message.content or ""
        return _finish(result, "completed", started, conversation_id)

    for call_index in range(budget.max_steps):
        remaining = deadline - time.monotonic()
        if stop_reason is None:
            if call_index == budget.max_steps - 1:
                stop_reason = "max_steps"
            elif result.images_used >= budget.max_images:
                stop_reason = "max_images"
            elif remaining <= budget.final_reserve_seconds:
                stop_reason = "deadline"
        if stop_reason is not None:
            break
        try:
            response = await _call_model(
                client, max(0.1, remaining - budget.final_reserve_seconds),
                messages=conversation, tools=tools, tool_choice="auto", **base_kwargs,
            )
        except HarnessError as exc:
            if exc.reason != "deadline":
                raise
            # A slow tool round still leaves the reserved time for the final answer.
            stop_reason = "deadline"
            break
        _add_usage(result, response)
        message = response.choices[0].message
        calls = list(getattr(message, "tool_calls", None) or [])
        if not calls:
            result.text = message.content or ""
            if result.text.strip():
                return _finish(result, "completed", started, conversation_id)
            # Some providers end a tool loop with an empty message; ask once more for the text.
            stop_reason = "empty_answer"
            break
        conversation.append({
            "role": "assistant",
            "content": message.content or "",
            "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in calls
            ],
        })
        for call in calls:
            tool_started = time.monotonic()
            tool_timeout = max(0.1, deadline - time.monotonic() - budget.final_reserve_seconds)
            try:
                tool_result = await asyncio.wait_for(
                    _execute(registry, call.function.name, call.function.arguments, conversation_id),
                    timeout=tool_timeout,
                )
            except asyncio.TimeoutError:
                tool_result = ToolResult(text="error: the tool timed out", is_error=True)
            room = max(0, budget.max_images - result.images_used)
            if len(tool_result.images) > room:
                tool_result = ToolResult(
                    text=tool_result.text + f" (image budget reached; {room} of {len(tool_result.images)} shown)",
                    images=tool_result.images[:room],
                    is_error=tool_result.is_error,
                    pages=tool_result.pages,
                )
            result.images_used += len(tool_result.images)
            append_tool_result(conversation, image_pattern, call.id, tool_result)
            spec = registry.get(call.function.name)
            step = HarnessStep(
                index=len(result.steps) + 1,
                tool=call.function.name if spec else "unavailable",
                ok=not tool_result.is_error,
                duration_ms=int((time.monotonic() - tool_started) * 1000),
                image_count=len(tool_result.images),
                action=spec.progress_action if spec else None,
                pages=tool_result.pages,
            )
            result.steps.append(step)
            logger.info(
                "agent_harness.step_completed conversation_id=%s step=%s tool=%s ok=%s duration_ms=%s images=%s",
                conversation_id, step.index, step.tool, step.ok, step.duration_ms, step.image_count,
            )
            await _notify(on_progress, step, result.images_used)

    stop_reason = stop_reason or "max_steps"
    logger.info(
        "agent_harness.budget_exhausted conversation_id=%s reason=%s steps=%s images=%s",
        conversation_id, stop_reason, len(result.steps), result.images_used,
    )
    if before_final is not None:
        try:
            await before_final()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("agent_harness.progress_callback_failed")
    conversation.append({"role": "user", "content": FINAL_CALL_INSTRUCTION})
    remaining = deadline - time.monotonic()
    # Tools stay declared so providers accept the earlier tool messages, but none may run.
    response = await _call_model(
        client, max(0.1, remaining), messages=conversation, tools=tools, tool_choice="none", **base_kwargs,
    )
    _add_usage(result, response)
    result.text = response.choices[0].message.content or ""
    return _finish(result, stop_reason, started, conversation_id)


async def _notify(callback: ProgressCallback | None, step: HarnessStep, images_used: int) -> None:
    if callback is None:
        return
    try:
        outcome = callback(step, images_used)
        if asyncio.iscoroutine(outcome):
            await outcome
    except asyncio.CancelledError:
        raise
    except Exception:  # Progress is cosmetic; it must never break the run.
        logger.debug("agent_harness.progress_callback_failed")


def _finish(result: HarnessResult, stop_reason: str, started: float, conversation_id: str) -> HarnessResult:
    result.stop_reason = stop_reason
    result.elapsed_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "agent_harness.completed conversation_id=%s stop_reason=%s steps=%s images=%s "
        "prompt_tokens=%s completion_tokens=%s elapsed_ms=%s",
        conversation_id, stop_reason, len(result.steps), result.images_used,
        result.prompt_tokens, result.completion_tokens, result.elapsed_ms,
    )
    return result
