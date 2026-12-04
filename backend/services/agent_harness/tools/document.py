"""Document tools for PDF圖文精讀: outline, page images, zoom crops and text.

All tools are ``document``-tagged and read only the PDF the learner attached to
this turn. Invalid arguments return error tool results; they never raise.
Logs carry tool names, page counts and size buckets, never page text.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from services.agent_harness.types import ToolResult, ToolSpec
from services.pdf_visual.rendering import PdfVisualRenderingMixin

logger = logging.getLogger(__name__)

MAX_VIEW_BATCH = 6
MAX_TEXT_PAGES = 10
MAX_TEXT_CHARS = 8000
OUTLINE_SNIPPET_CHARS = 90
VIEW_DPI = 100
ZOOM_DPI = 220
MAX_ZOOM_EDGE = 1600
# Full pages end up at most this many pixels on the long edge (same as _downscale_png).
MAX_VIEW_EDGE = 1400
MIN_ZOOM_AREA = 0.01
_FIGURE_WORDS = re.compile(r"\b(fig(?:ure)?|graph|chart|plot|diagram|table)\b|圖|表", re.IGNORECASE)


def _size_bucket(num_bytes: int) -> str:
    for limit, label in ((100_000, "lt100k"), (500_000, "lt500k"), (2_000_000, "lt2m")):
        if num_bytes < limit:
            return label
    return "ge2m"


class MemoryBudgetError(RuntimeError):
    """Raised instead of rendering when the container is close to its memory limit."""


class DocumentSession:
    """One opened PDF plus coverage tracking for a single harness run.

    Coverage sets record how each page was read so the answer can disclose
    gaps: ``pages_as_image`` were seen as images, ``pages_text_only`` were read
    only as text. Pages in neither set were not read.

    Args:
        pdf_bytes: Validated PDF bytes from the request.
        filename: Sanitized display filename (model-facing only, never logged).
        cache: Optional page-image cache with ``get_page``/``put_page``.
        cache_key: Key prefix for ``cache`` (conversation + file hash).
        min_headroom_bytes: Refuse new renders (``MemoryBudgetError``) once
            less than this much container memory is left; 0 disables the guard.
    """

    def __init__(self, pdf_bytes: bytes, filename: str = "document.pdf", *, cache: Any = None,
                 cache_key: str = "", min_headroom_bytes: int = 0) -> None:
        import pymupdf

        self._document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.filename = filename
        self.page_count = self._document.page_count
        self.pages_as_image: set[int] = set()
        self.pages_text_only: set[int] = set()
        # Regions the model zoomed into, in order; they become answer images.
        self.zooms: list[tuple[int, tuple[float, float, float, float]]] = []
        self._cache = cache
        self._cache_key = cache_key
        self._min_headroom_bytes = max(0, int(min_headroom_bytes))
        self._lock = asyncio.Lock()

    @property
    def pages_unread(self) -> list[int]:
        """Pages neither viewed nor read as text, ascending."""
        seen = self.pages_as_image | self.pages_text_only
        return [p for p in range(1, self.page_count + 1) if p not in seen]

    def close(self) -> None:
        """Release the PyMuPDF document and hand freed render buffers back to the OS."""
        from services.memory_diagnostics import release_memory

        self._document.close()
        release_memory()

    def _check_memory(self) -> None:
        if not self._min_headroom_bytes:
            return
        from services.memory_diagnostics import memory_headroom_bytes

        headroom = memory_headroom_bytes()
        # The platform restarts the whole instance at its memory limit, losing the
        # answer. Stopping here keeps the turn alive: a survey batch is left unread
        # and a tool call fails, and the answer is written from what was read.
        if headroom is not None and headroom < self._min_headroom_bytes:
            raise MemoryBudgetError("memory headroom below the deep-read floor")

    def outline(self) -> str:
        """Return a compact per-page outline: number, figure flag, first words."""
        lines = [f"{self.filename}: {self.page_count} pages. Format: page | figure? | opening text"]
        for index in range(self.page_count):
            page = self._document.load_page(index)
            text = re.sub(r"\s+", " ", page.get_text("text") or "").strip()
            has_figure = bool(page.get_images(full=True)) or len(page.get_drawings()) >= 8 or bool(
                _FIGURE_WORDS.search(text[:2000]))
            snippet = text[:OUTLINE_SNIPPET_CHARS] or "(no text layer)"
            lines.append(f"{index + 1} | {'figure' if has_figure else '-'} | {snippet}")
        return "\n".join(lines)

    def render(self, page: int, *, dpi: int, clip: tuple[float, float, float, float] | None = None) -> bytes:
        """Render a page (or a normalized clip of it) to a bounded PNG."""
        cache_name = f"{self._cache_key}:{page}:{dpi}:{clip}"
        if self._cache is not None:
            cached = self._cache.get_page(cache_name)
            if cached is not None:
                return cached
        import pymupdf

        self._check_memory()
        pdf_page = self._document.load_page(page - 1)
        rect = pdf_page.rect
        clip_rect = None
        if clip is not None:
            x0, y0, x1, y1 = clip
            clip_rect = pymupdf.Rect(rect.x0 + x0 * rect.width, rect.y0 + y0 * rect.height,
                                     rect.x0 + x1 * rect.width, rect.y0 + y1 * rect.height)
        # Render at the final size instead of rendering big and downscaling: a
        # full-page zoom of a 1440x810 pt slide at 220 DPI is 4400x2475 px, and
        # it plus its PNG and resize copies added about 180 MB at peak.
        region = clip_rect or rect
        edge = MAX_ZOOM_EDGE if clip is not None else MAX_VIEW_EDGE
        dpi = min(dpi, max(36, int(edge * 72 / max(region.width, region.height, 1))))
        png = pdf_page.get_pixmap(dpi=dpi, clip=clip_rect).tobytes("png")
        # MuPDF keeps decoded page images in a global store (up to 256 MB) after a
        # render. On image-heavy slide decks that grew about 25 MB per page and
        # pushed a 512 MB instance into an OOM restart mid-survey, so empty it.
        pymupdf.TOOLS.store_shrink(100)
        # Safety net only; the DPI above already keeps pages within these edges.
        limit = MAX_ZOOM_EDGE if clip is not None else MAX_VIEW_EDGE
        if max(PdfVisualRenderingMixin._png_dimensions(png)) > limit:
            png = PdfVisualRenderingMixin._downscale_png(png)
        if not PdfVisualRenderingMixin._is_valid_png(png):
            raise ValueError("rendered image failed validation")
        if self._cache is not None:
            self._cache.put_page(cache_name, png)
        return png

    async def render_many(self, pages: list[int], *, dpi: int = VIEW_DPI) -> list[bytes]:
        """Render pages off the event loop, one at a time.

        PyMuPDF documents are not thread-safe, so every render of this session
        goes through ``_lock`` even when survey batches run concurrently.
        """
        from services.memory_diagnostics import release_memory

        async with self._lock:
            images = [await asyncio.to_thread(self.render, page, dpi=dpi) for page in pages]
        # Each page's pixmap and PNG encoder buffers are freed by now; trim them
        # so concurrent survey batches do not stack retained heap.
        release_memory()
        return images

    def text(self, start: int, end: int) -> str:
        """Return bounded text for pages ``start..end`` with page markers."""
        parts = []
        for page in range(start, end + 1):
            body = (self._document.load_page(page - 1).get_text("text") or "").strip()
            parts.append(f"--- page {page} ---\n{body}")
        return "\n".join(parts)[:MAX_TEXT_CHARS]


def _valid_page(session: DocumentSession, value: Any) -> int | None:
    try:
        page = int(value)
    except (TypeError, ValueError):
        return None
    return page if 1 <= page <= session.page_count else None


def build_document_tools(session: DocumentSession, conversation_id: str = "") -> list[ToolSpec]:
    """Create the four document tools bound to ``session``.

    Args:
        session: Opened document for this run.
        conversation_id: Correlation id for safe logs.

    Returns:
        Tool specs in the order the skill expects them to be used.
    """

    def log(tool: str, pages: int, image_bytes: int = 0) -> None:
        logger.info(
            "agent_harness.document_tool_completed conversation_id=%s tool=%s pages=%s image_size=%s",
            conversation_id, tool, pages, _size_bucket(image_bytes),
        )

    async def doc_outline(args: dict[str, Any]) -> ToolResult:
        async with session._lock:
            text = await asyncio.to_thread(session.outline)
        log("doc_outline", session.page_count)
        return ToolResult(text=text)

    async def view_pages(args: dict[str, Any]) -> ToolResult:
        raw = args.get("pages")
        if not isinstance(raw, list) or not raw:
            return ToolResult(text="error: pages must be a non-empty list of page numbers", is_error=True)
        if len(raw) > MAX_VIEW_BATCH:
            return ToolResult(text=f"error: at most {MAX_VIEW_BATCH} pages per call", is_error=True)
        pages = sorted({p for p in (_valid_page(session, v) for v in raw) if p is not None})
        if len(pages) != len(set(raw)):
            return ToolResult(text=f"error: pages must be between 1 and {session.page_count}", is_error=True)
        images = await session.render_many(pages)
        session.pages_as_image.update(pages)
        session.pages_text_only.difference_update(pages)
        log("view_pages", len(pages), sum(map(len, images)))
        return ToolResult(text=f"Pages {', '.join(map(str, pages))} rendered in order.", images=tuple(images),
                          pages=(pages[0], pages[-1]))

    async def zoom(args: dict[str, Any]) -> ToolResult:
        page = _valid_page(session, args.get("page"))
        if page is None:
            return ToolResult(text=f"error: page must be between 1 and {session.page_count}", is_error=True)
        bbox = args.get("bbox")
        try:
            x0, y0, x1, y1 = (float(v) for v in bbox)  # type: ignore[union-attr]
        except (TypeError, ValueError):
            return ToolResult(text="error: bbox must be [x0, y0, x1, y1] in 0..1", is_error=True)
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or (x1 - x0) * (y1 - y0) < MIN_ZOOM_AREA:
            return ToolResult(text="error: bbox must be inside 0..1, ordered, and not tiny", is_error=True)
        async with session._lock:
            png = await asyncio.to_thread(session.render, page, dpi=ZOOM_DPI, clip=(x0, y0, x1, y1))
        session.pages_as_image.add(page)
        session.pages_text_only.discard(page)
        session.zooms.append((page, (x0, y0, x1, y1)))
        log("zoom", 1, len(png))
        return ToolResult(text=f"Zoomed region of page {page}.", images=(png,), pages=(page,))

    async def read_text(args: dict[str, Any]) -> ToolResult:
        start = _valid_page(session, args.get("start"))
        end = _valid_page(session, args.get("end", args.get("start")))
        if start is None or end is None or end < start:
            return ToolResult(text=f"error: start/end must be ordered pages in 1..{session.page_count}",
                              is_error=True)
        if end - start + 1 > MAX_TEXT_PAGES:
            return ToolResult(text=f"error: at most {MAX_TEXT_PAGES} pages per call", is_error=True)
        async with session._lock:
            text = await asyncio.to_thread(session.text, start, end)
        session.pages_text_only.update(p for p in range(start, end + 1) if p not in session.pages_as_image)
        log("read_text", end - start + 1)
        return ToolResult(text=text, pages=(start, end))

    return [
        ToolSpec(
            name="doc_outline",
            description="List every page with a figure flag and its opening words. Call this first.",
            parameters={"type": "object", "properties": {}},
            tag="document", executor=doc_outline, progress_action="outline",
        ),
        ToolSpec(
            name="view_pages",
            description=f"See up to {MAX_VIEW_BATCH} pages as images (text, figures, layout).",
            parameters={
                "type": "object",
                "properties": {"pages": {"type": "array", "items": {"type": "integer", "minimum": 1},
                                         "maxItems": MAX_VIEW_BATCH}},
                "required": ["pages"],
            },
            tag="document", executor=view_pages, progress_action="view",
        ),
        ToolSpec(
            name="zoom",
            description=("See one region of a page at high resolution. bbox is [x0, y0, x1, y1] as fractions "
                         "of page width/height (0..1). Use it for small numbers, labels and dense figures."),
            parameters={
                "type": "object",
                "properties": {
                    "page": {"type": "integer", "minimum": 1},
                    "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                },
                "required": ["page", "bbox"],
            },
            tag="document", executor=zoom, progress_action="zoom",
        ),
        ToolSpec(
            name="read_text",
            description=f"Read the text layer of pages start..end (up to {MAX_TEXT_PAGES} pages). "
                        "Use for text-only pages such as references and appendices.",
            parameters={
                "type": "object",
                "properties": {"start": {"type": "integer", "minimum": 1}, "end": {"type": "integer", "minimum": 1}},
                "required": ["start", "end"],
            },
            tag="document", executor=read_text, progress_action="text",
        ),
    ]
