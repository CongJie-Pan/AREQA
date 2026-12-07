"""Log process and container memory checkpoints without reading request content."""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)
_PROC = Path("/proc/self")
_CGROUP = Path("/sys/fs/cgroup")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return ""


def _number(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def _cgroup_dir() -> Path | None:
    # A container can mount its own cgroup as the root of the visible hierarchy.
    candidates = []
    for line in _read(_PROC / "cgroup").splitlines():
        if line.startswith("0::/"):
            relative = line[4:]
            if relative and ".." not in Path(relative).parts:
                candidates.append(_CGROUP / relative)
            break
    candidates.append(_CGROUP)
    for directory in candidates:
        if _number(_read(directory / "memory.current")) is not None:
            return directory
    return None


def _memory_stat(directory: Path) -> dict[str, int]:
    stat: dict[str, int] = {}
    for line in _read(directory / "memory.stat").splitlines():
        fields = line.split()
        if len(fields) == 2 and (value := _number(fields[1])) is not None:
            stat[fields[0]] = value
    return stat


# memory.stat fields that split memory.current into the process heap (anon), file
# cache the kernel can reclaim before an OOM kill (file, mostly inactive_file),
# and charges it cannot (shmem, a tmpfs/shared part of file; kernel). A container
# can start with ~100 MB charged outside the process, so RSS alone misses it.
_STAT_FIELDS = ("anon", "file", "active_file", "inactive_file", "shmem", "kernel")


def _cgroup_memory() -> tuple[int | None, int | None, int | None, int | None, int | None, dict[str, int]]:
    directory = _cgroup_dir()
    if directory is not None:
        current = _number(_read(directory / "memory.current"))
        peak = _number(_read(directory / "memory.peak"))
        limit = _number(_read(directory / "memory.max"))
        events = {}
        for line in _read(directory / "memory.events").splitlines():
            fields = line.split()
            if len(fields) == 2:
                events[fields[0]] = fields[1]
        oom, oom_kill = _number(events.get("oom", "")), _number(events.get("oom_kill", ""))
        return current, peak, limit, oom, oom_kill, _memory_stat(directory)
    return None, None, None, None, None, {}


def memory_headroom_bytes() -> int | None:
    """Return bytes left before the container memory limit, or None when unknown.

    Inactive file cache is reclaimed before the limit is enforced, so it does
    not count as used (the same working-set figure container platforms use).
    Hosts without a cgroup v2 memory limit (local development) return None.
    """
    directory = _cgroup_dir()
    if directory is None:
        return None
    current = _number(_read(directory / "memory.current"))
    limit = _number(_read(directory / "memory.max"))  # "max" (no limit) parses to None
    if current is None or limit is None:
        return None
    inactive_file = _memory_stat(directory).get("inactive_file", 0)
    return limit - max(0, current - inactive_file)


def release_memory() -> None:
    """Collect garbage and return freed heap pages to the OS; never raises.

    After large transient buffers (rendered pages, base64 payloads) are freed,
    glibc keeps the pages in its arenas, so RSS stays high until trimmed.
    """
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass  # Not glibc (macOS, musl): the trim is only an optimization.


def warm_pdf_runtime() -> bool:
    """Import PyMuPDF once at startup and return its import-time heap; never raises.

    The first ``import pymupdf`` keeps ~40 MB resident. When its 2.6 MB generated
    ``mupdf.py`` has no usable bytecode it also compiles it, which costs ~90 MB
    more for about a second. Paid inside the first PDF turn, that stacked on top
    of deep read (production 2026-12-07: +140 MB in 2.0 s while extracting text).
    Paid here, before requests arrive, the transient part is returned at once.

    Returns:
        False when PyMuPDF is unavailable; PDF features then fail soft as before.
    """
    started = time.monotonic()
    try:
        import pymupdf  # noqa: F401
    except Exception as exc:
        logger.warning("startup.pdf_runtime_warm_failed reason=%s", type(exc).__name__)
        return False
    release_memory()
    logger.info("startup.pdf_runtime_warmed elapsed_ms=%d", int((time.monotonic() - started) * 1000))
    return True


def log_memory_snapshot(
    stage: str,
    *,
    conversation_id: str = "",
    request_id: str = "",
    attachment_bytes: int | None = None,
    worker_returncode: int | None = None,
) -> None:
    """Record Linux RSS and cgroup v2 counters where the host exposes them."""
    if not logger.isEnabledFor(logging.INFO):
        return
    rss = peak = None
    for line in _read(_PROC / "status").splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            fields = line.split()
            kb = _number(fields[1]) if len(fields) == 3 and fields[2] == "kB" else None
            value = kb * 1024 if kb is not None else None
            if fields[0] == "VmRSS:":
                rss = value
            else:
                peak = value
    current, cgroup_peak, limit, oom, oom_kill, stat = _cgroup_memory()
    safe_conversation = conversation_id if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", conversation_id or "") else "none"
    safe_request = request_id if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id or "") else "none"
    logger.info(
        "memory.snapshot stage=%s pid=%d conversation_id=%s request_id=%s "
        "rss_bytes=%s rss_peak_bytes=%s cgroup_memory_bytes=%s cgroup_peak_bytes=%s cgroup_limit_bytes=%s "
        "cgroup_oom_total=%s cgroup_oom_kill_total=%s attachment_bytes=%s worker_returncode=%s %s",
        stage, os.getpid(), safe_conversation, safe_request, rss, peak, current, cgroup_peak, limit,
        oom, oom_kill, attachment_bytes, worker_returncode,
        " ".join(f"cgroup_{name}_bytes={stat.get(name)}" for name in _STAT_FIELDS),
    )
