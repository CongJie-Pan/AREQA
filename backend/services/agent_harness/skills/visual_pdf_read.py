"""Skill: read a PDF visually (PDF圖文精讀) and produce page-cited reading notes.

The skill runs in two stages:

1. ``survey_document`` (fixed workflow, no agent decisions): every page is
   rendered and read in parallel batches. Each model call sees only its own
   batch, so context never grows with the deck. A pure tool loop re-sends every
   earlier image on each round; on a 41-page deck that took 78 s and 111k
   prompt tokens for 30 pages and then returned empty notes.
2. The agent loop (``run_harness``) starts from the survey notes and only
   re-inspects or zooms where detail is needed.

Follow-up turns with cached notes skip the survey.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from services.agent_harness.loop import HarnessError, png_data_uri

logger = logging.getLogger(__name__)

SURVEY_BATCH_SIZE = 6
SURVEY_CONCURRENCY = 4
SURVEY_MAX_TOKENS = 2000
SURVEY_INSTRUCTIONS = """\
You are reading a batch of pages from a PDF the learner attached. Each image is preceded by its page number.
For every page write one bullet: "- p.<page>: <what the page shows>". Include headings, key claims, and for
figures, tables and charts the exact labels and values you can read. If small numbers or labels are not
legible, write "(dense: zoom needed)" for that page instead of guessing. If a page is only references or a
bibliography, write "- p.<page>: references". Write in the learner's language. Output only the bullets.
"""

VISUAL_PDF_READ_INSTRUCTIONS = """\
You are the reading step of a tutoring system. The learner asked you to read an attached PDF visually:
look at the pages as images, not just their text. You cannot see the PDF except through the tools.

How to work (use only the tools you are given):
1. If survey or earlier notes are provided below, start from them. Otherwise call doc_outline first to see
   every page, which pages have figures, and their opening words.
2. Without survey notes, look at every content page as an image with view_pages, up to 6 pages per call.
3. For references, bibliographies and long appendices, use read_text instead of images.
4. When a figure, table or chart has small numbers or labels you cannot read reliably, call zoom on that
   region (bbox as fractions of the page). Never guess a number you could zoom into.
5. Stop calling tools when you have what the learner's request needs, then write the notes.

Write reading notes in the learner's language, using exactly this structure:
## Reading notes
- p.<page>: <what the page shows, including figure/table contents and exact values you saw>
(one bullet per page or page range; cite every claim with p.<page>)
## Figures and values
- p.<page> <figure/table name>: <exact labels and values, e.g. "IB → ER = 6.2">
## Coverage
- seen as images: <page ranges>
- read as text only: <page ranges or "none">
- not read: <page ranges or "none">

These notes are evidence for a separate teaching answer. Do not write the final answer to the learner here.
"""

SURVEY_NOTES_INSTRUCTION = """\
Survey notes below were written by reading every page of this PDF as an image. Start from them. Use zoom on
pages marked "(dense: zoom needed)" or whose exact values the learner's request depends on, and view_pages
only for pages you need to check. Do not re-read the whole document. Then write the reading notes.
"""

FOLLOW_UP_INSTRUCTION = """\
Reading notes from an earlier pass over this same PDF are below. Start from them. Only inspect pages the new
request needs (view_pages or zoom); do not re-read the whole document. Return updated notes in the same
structure, keeping earlier notes that are still relevant.
"""


def build_reading_notes_request(
    learner_request: str,
    *,
    page_count: int,
    prior_notes: str | None = None,
    survey_notes: str | None = None,
) -> list[dict[str, Any]]:
    """Build the harness messages for one PDF圖文精讀 run.

    Args:
        learner_request: The learner's latest message (sent to the model only).
        page_count: Number of pages in the attached PDF.
        prior_notes: Cached notes from an earlier run on the same file, if any.
        survey_notes: Notes from ``survey_document`` for this run, if any.

    Returns:
        System and user messages for ``run_harness``.
    """
    system = VISUAL_PDF_READ_INSTRUCTIONS
    if survey_notes:
        system += "\n" + SURVEY_NOTES_INSTRUCTION + "\n<survey_notes>\n" + survey_notes + "\n</survey_notes>\n"
    if prior_notes:
        system += "\n" + FOLLOW_UP_INSTRUCTION + "\n<earlier_notes>\n" + prior_notes + "\n</earlier_notes>\n"
    user = f"The attached PDF has {page_count} pages.\nLearner request:\n{learner_request}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


BatchCallback = Callable[[tuple[int, int], int, int], Any]


async def survey_document(
    client: Any,
    model: str,
    session: Any,
    *,
    conversation_id: str,
    deadline_seconds: float,
    batch_size: int = SURVEY_BATCH_SIZE,
    concurrency: int = SURVEY_CONCURRENCY,
    extra_body: dict[str, Any] | None = None,
    on_batch: BatchCallback | None = None,
) -> tuple[str, int, int]:
    """Read every page as an image in parallel batches and return survey notes.

    Args:
        client: OpenAI-compatible async client.
        model: Model id.
        session: ``DocumentSession`` for the attached PDF; viewed pages are
            added to its ``pages_as_image``.
        conversation_id: Correlation id for safe logs.
        deadline_seconds: Wall-clock budget; unfinished batches stay unread.
        batch_size: Pages per model call.
        concurrency: Parallel model calls.
        extra_body: Optional provider fields (e.g. a reasoning cap).
        on_batch: Optional ``((first, last), pages_done, page_count)`` callback
            after each finished batch; failures are ignored.

    Returns:
        ``(notes, prompt_tokens, completion_tokens)``; notes are in page order.

    Raises:
        HarnessError: ``survey_failed`` when no batch succeeded.
    """
    started = time.monotonic()
    deadline = started + deadline_seconds
    pages = list(range(1, session.page_count + 1))
    batches = [pages[i:i + batch_size] for i in range(0, len(pages), batch_size)]
    semaphore = asyncio.Semaphore(max(1, concurrency))
    results: dict[int, str] = {}
    usage = {"prompt": 0, "completion": 0, "done": 0, "failed": 0}

    async def read_batch(index: int, batch: list[int]) -> None:
        async with semaphore:
            remaining = deadline - time.monotonic()
            if remaining <= 1:
                usage["failed"] += 1
                return
            try:
                images = await session.render_many(batch)
                content: list[dict[str, Any]] = []
                for page, png in zip(batch, images):
                    content.append({"type": "text", "text": f"Page {page}:"})
                    content.append({"type": "image_url", "image_url": {"url": png_data_uri(png)}})
                kwargs: dict[str, Any] = {"model": model, "max_tokens": SURVEY_MAX_TOKENS, "messages": [
                    {"role": "system", "content": SURVEY_INSTRUCTIONS},
                    {"role": "user", "content": content},
                ]}
                if extra_body:
                    kwargs["extra_body"] = extra_body
                response = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=remaining)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # A failed batch leaves its pages unread; the answer discloses it.
                usage["failed"] += 1
                logger.warning(
                    "agent_harness.survey_batch_failed conversation_id=%s batch=%s reason=%s",
                    conversation_id, index, type(exc).__name__,
                )
                return
            text = (response.choices[0].message.content or "").strip()
            token_usage = getattr(response, "usage", None)
            usage["prompt"] += int(getattr(token_usage, "prompt_tokens", 0) or 0)
            usage["completion"] += int(getattr(token_usage, "completion_tokens", 0) or 0)
            if not text:
                usage["failed"] += 1
                return
            results[index] = text
            session.pages_as_image.update(batch)
            usage["done"] += len(batch)
            if on_batch is not None:
                try:
                    outcome = on_batch((batch[0], batch[-1]), usage["done"], session.page_count)
                    if asyncio.iscoroutine(outcome):
                        await outcome
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.debug("agent_harness.progress_callback_failed")

    await asyncio.gather(*(read_batch(i, b) for i, b in enumerate(batches)))
    from services.memory_diagnostics import log_memory_snapshot

    log_memory_snapshot("deep_read_survey_completed", conversation_id=conversation_id)
    logger.info(
        "agent_harness.survey_completed conversation_id=%s pages=%s pages_read=%s batches=%s failed_batches=%s "
        "prompt_tokens=%s completion_tokens=%s elapsed_ms=%s",
        conversation_id, session.page_count, usage["done"], len(batches), usage["failed"],
        usage["prompt"], usage["completion"], int((time.monotonic() - started) * 1000),
    )
    if not results:
        raise HarnessError("survey_failed")
    notes = "\n".join(results[i] for i in sorted(results))
    return notes, usage["prompt"], usage["completion"]


POST_SURVEY_TOOLS = ("zoom", "read_text")
FOLLOW_UP_TOOLS = ("view_pages", "zoom", "read_text")
ProgressFn = Callable[[str, tuple[int, ...], int, int], Any]


@dataclass(slots=True)
class VisualReadOutcome:
    """Evidence from one PDF圖文精讀 run (content fields are never logged).

    Attributes:
        notes: Final page-cited reading notes from the agent loop.
        survey_notes: Per-page survey notes (empty on cached follow-ups).
        page_count: Pages in the PDF.
        pages_as_image: Pages seen as images, ascending.
        pages_text_only: Pages read only as text, ascending.
        pages_unread: Pages not read, ascending.
        stop_reason: Loop stop reason.
        steps: Loop tool steps (safe metadata).
        prompt_tokens: Survey plus loop prompt tokens.
        completion_tokens: Survey plus loop completion tokens.
        elapsed_ms: Wall-clock duration.
    """

    notes: str
    survey_notes: str
    page_count: int
    pages_as_image: list[int]
    pages_text_only: list[int]
    pages_unread: list[int]
    stop_reason: str
    steps: list[Any] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    elapsed_ms: int = 0


async def run_visual_pdf_read(
    client: Any,
    model: str,
    session: Any,
    learner_request: str,
    *,
    conversation_id: str,
    deadline_seconds: float = 90.0,
    prior_notes: str | None = None,
    extra_body: dict[str, Any] | None = None,
    on_progress: ProgressFn | None = None,
    max_loop_steps: int = 4,
    max_loop_images: int = 6,
) -> VisualReadOutcome:
    """Run PDF圖文精讀: survey every page, then zoom where detail is needed.

    On a follow-up (``prior_notes`` given) the survey is skipped and the loop
    may view, zoom or read only the pages the new request needs.

    Args:
        client: OpenAI-compatible async client.
        model: Model id.
        session: ``DocumentSession`` for the attached PDF.
        learner_request: Latest learner message (model-facing only).
        conversation_id: Correlation id for safe logs.
        deadline_seconds: Total budget; the survey gets at most 55% of it.
        prior_notes: Cached notes from an earlier run on the same file.
        extra_body: Optional provider fields (e.g. a reasoning cap).
        on_progress: Optional ``(action, pages, done, total)`` callback, where
            action is ``view``, ``zoom``, ``text`` or ``notes``.
        max_loop_steps: Loop model-call cap.
        max_loop_images: Loop image cap.

    Returns:
        ``VisualReadOutcome`` with notes and coverage.

    Raises:
        HarnessError: When neither the survey nor the loop produced evidence.
    """
    from services.agent_harness.loop import run_harness
    from services.agent_harness.registry import ToolRegistry
    from services.agent_harness.tools.document import build_document_tools
    from services.agent_harness.types import HarnessBudget

    started = time.monotonic()
    survey_notes = ""
    prompt_tokens = completion_tokens = 0

    async def emit(action: str, pages: tuple[int, ...], done: int, total: int) -> None:
        if on_progress is None:
            return
        try:
            outcome = on_progress(action, pages, done, total)
            if asyncio.iscoroutine(outcome):
                await outcome
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("agent_harness.progress_callback_failed")

    if not prior_notes:
        survey_notes, prompt_tokens, completion_tokens = await survey_document(
            client, model, session, conversation_id=conversation_id,
            deadline_seconds=deadline_seconds * 0.55, extra_body=extra_body,
            on_batch=lambda pages, done, total: emit("view", pages, done, total),
        )
    allowed = FOLLOW_UP_TOOLS if prior_notes else POST_SURVEY_TOOLS
    registry = ToolRegistry(t for t in build_document_tools(session, conversation_id) if t.name in allowed)
    remaining = max(10.0, deadline_seconds - (time.monotonic() - started))

    async def on_step(step: Any, images_used: int) -> None:
        if step.ok and step.action:
            await emit(step.action, step.pages, len(session.pages_as_image), session.page_count)

    async def before_final() -> None:
        await emit("notes", (), len(session.pages_as_image), session.page_count)

    result = await run_harness(
        client, model,
        build_reading_notes_request(learner_request, page_count=session.page_count,
                                    prior_notes=prior_notes, survey_notes=survey_notes or None),
        registry,
        HarnessBudget(max_steps=max_loop_steps, max_images=max_loop_images, deadline_seconds=remaining,
                      final_reserve_seconds=min(40.0, remaining * 0.5)),
        conversation_id=conversation_id, on_progress=on_step, extra_body=extra_body,
        before_final=before_final,
    )
    return VisualReadOutcome(
        notes=result.text,
        survey_notes=survey_notes,
        page_count=session.page_count,
        pages_as_image=sorted(session.pages_as_image),
        pages_text_only=sorted(session.pages_text_only),
        pages_unread=session.pages_unread,
        stop_reason=result.stop_reason,
        steps=result.steps,
        prompt_tokens=prompt_tokens + result.prompt_tokens,
        completion_tokens=completion_tokens + result.completion_tokens,
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
