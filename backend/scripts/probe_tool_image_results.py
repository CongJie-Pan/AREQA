"""Probe whether OpenRouter models can read page images returned during a tool loop.

The PDF圖文精讀 harness gives the model a ``view_page`` tool and returns the
rendered page as an image. Chat Completions providers differ in whether a
``tool`` message may carry image parts, so this probe compares two patterns:

* ``tool_image``: the image is placed inside the ``tool`` message content.
* ``user_followup_image``: the ``tool`` message carries a short text receipt and
  the image follows in a ``user`` message. This is the fallback for providers
  that only accept text tool results.

Run from the backend directory with ``OPENROUTER_API_KEY`` in the root ``.env``:
    python -m scripts.probe_tool_image_results --pdf ../temp/test_pdf.pdf

Only a safe summary (model, pattern, pass/fail, pages viewed, latency, tokens)
is printed. Page text and model output are never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any

PATTERNS = ("tool_image", "user_followup_image")
DEFAULT_MODELS = ("google/gemini-3.8-flash",)
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
VIEW_PAGE_TOOL = {
    "type": "function",
    "function": {
        "name": "view_page",
        "description": "Render one page of the attached PDF and return it as an image.",
        "parameters": {
            "type": "object",
            "properties": {"page": {"type": "integer", "minimum": 1, "description": "One-based page number."}},
            "required": ["page"],
        },
    },
}
# Slide 29 of the test deck: the IB -> ER edge value exists only in the figure
# image, not in the page text layer, so a correct answer proves image reading.
DEFAULT_QUESTION = (
    "In the attached slide deck, slide 29 has a behaviour-sequence network figure for the "
    "Control group. What is the transition value on the arrow from IB to ER? "
    "Answer with the number only."
)
DEFAULT_EXPECTED = "6.2"


@dataclass(slots=True)
class ProbeResult:
    """Safe probe outcome for one model and image-return pattern."""

    model: str
    pattern: str
    passed: bool
    pages_viewed: list[int] = field(default_factory=list)
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str = ""


def render_page_png(pdf_path: str | Path, page: int, dpi: int = 110) -> bytes:
    """Render one PDF page to PNG bytes.

    Args:
        pdf_path: Path to a local PDF.
        page: One-based page number.
        dpi: Render resolution.

    Returns:
        PNG bytes for the page.

    Raises:
        ValueError: If the page is outside the document.
    """
    import pymupdf

    with pymupdf.open(str(pdf_path)) as document:
        if page < 1 or page > document.page_count:
            raise ValueError(f"page {page} outside 1..{document.page_count}")
        return document[page - 1].get_pixmap(dpi=dpi).tobytes("png")


def png_data_uri(png: bytes) -> str:
    """Encode PNG bytes as a data URI accepted by OpenRouter image parts."""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def build_tool_result_messages(pattern: str, tool_call_id: str, page: int, png: bytes) -> list[dict[str, Any]]:
    """Build the messages that return a rendered page to the model.

    Args:
        pattern: ``tool_image`` or ``user_followup_image``.
        tool_call_id: The id of the tool call being answered.
        page: One-based page number that was rendered.
        png: Rendered page bytes.

    Returns:
        Chat Completions messages to append after the assistant tool call.

    Raises:
        ValueError: If the pattern is unknown.
    """
    image_part = {"type": "image_url", "image_url": {"url": png_data_uri(png)}}
    if pattern == "tool_image":
        return [{
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": [{"type": "text", "text": f"Page {page} rendered."}, image_part],
        }]
    if pattern == "user_followup_image":
        return [
            {"role": "tool", "tool_call_id": tool_call_id, "content": f"Page {page} rendered; the image follows."},
            {"role": "user", "content": [{"type": "text", "text": f"[view_page result] Page {page}:"}, image_part]},
        ]
    raise ValueError(f"unknown pattern: {pattern}")


async def run_probe(
    client: Any,
    model: str,
    pattern: str,
    pdf_path: str | Path,
    *,
    question: str = DEFAULT_QUESTION,
    expected: str = DEFAULT_EXPECTED,
    max_steps: int = 3,
) -> ProbeResult:
    """Run one bounded ``view_page`` loop and check the answer.

    Args:
        client: OpenAI-compatible async client pointed at OpenRouter.
        model: OpenRouter model id.
        pattern: Image-return pattern under test.
        pdf_path: Local PDF to render.
        question: Figure-only question.
        expected: Substring a correct answer must contain.
        max_steps: Maximum model calls, including the final answer.

    Returns:
        A safe ``ProbeResult``; the model's answer text is not retained.
    """
    import pymupdf

    with pymupdf.open(str(pdf_path)) as document:
        page_count = document.page_count
    result = ProbeResult(model=model, pattern=pattern, passed=False)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": (
            f"You can inspect a {page_count}-page PDF only through the view_page tool. "
            "Look at the relevant page before answering."
        )},
        {"role": "user", "content": question},
    ]
    started = perf_counter()
    answer = ""
    try:
        for step in range(max_steps):
            final = step == max_steps - 1
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                tools=[VIEW_PAGE_TOOL],
                tool_choice="none" if final else "auto",
                max_tokens=600,
            )
            usage = getattr(response, "usage", None)
            if usage:
                result.prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                result.completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
            message = response.choices[0].message
            calls = list(message.tool_calls or [])
            if not calls:
                answer = message.content or ""
                break
            messages.append({
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in calls
                ],
            })
            for call in calls:
                page = int(json.loads(call.function.arguments or "{}").get("page", 0))
                try:
                    png = render_page_png(pdf_path, page)
                except ValueError:
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": "error: page out of range"})
                    continue
                result.pages_viewed.append(page)
                messages.extend(build_tool_result_messages(pattern, call.id, page, png))
    except Exception as exc:  # Provider errors are part of the probe outcome.
        result.error = type(exc).__name__
    result.latency_ms = int((perf_counter() - started) * 1000)
    result.passed = expected in answer
    return result


def _api_key() -> str:
    from dotenv import dotenv_values

    root_env = Path(__file__).resolve().parents[2] / ".env"
    key = dotenv_values(root_env).get("OPENROUTER_API_KEY") or ""
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is missing from the root .env")
    return key


async def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS))
    parser.add_argument("--patterns", nargs="+", default=list(PATTERNS), choices=PATTERNS)
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--expected", default=DEFAULT_EXPECTED)
    args = parser.parse_args()

    from openai import AsyncOpenAI

    async with AsyncOpenAI(api_key=_api_key(), base_url=OPENROUTER_BASE_URL, max_retries=0) as client:
        for model in args.models:
            for pattern in args.patterns:
                outcome = await run_probe(
                    client, model, pattern, args.pdf, question=args.question, expected=args.expected,
                )
                print(json.dumps(asdict(outcome), ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(_main())
