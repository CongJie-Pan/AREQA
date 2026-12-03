"""In-process cache for PDF圖文精讀 follow-ups: rendered pages and reading notes.

Keys are ``<conversation_id>:<pdf sha256>`` prefixes, so two conversations (or
two files in one conversation) never share entries. Entries expire after a TTL
and the least recently used ones are evicted once the byte cap is reached.

The cache is best-effort. With several backend workers a follow-up may land on
a worker that never saw the file; it then re-renders and re-reads, which is
slower but still correct. A miss is never an error.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from typing import Any

_NOTES_PREFIX = "notes:"


def deep_read_cache_key(conversation_id: str, pdf_bytes: bytes) -> str:
    """Return the cache key prefix for one file in one conversation."""
    return f"{conversation_id or 'anon'}:{hashlib.sha256(pdf_bytes).hexdigest()}"


class DeepReadCache:
    """LRU + TTL + byte-capped store for page PNGs and reading notes.

    Args:
        ttl_seconds: Lifetime of each entry.
        max_bytes: Total size cap across all entries.
        clock: Monotonic clock (injectable for tests).
    """

    def __init__(self, ttl_seconds: float = 1800.0, max_bytes: int = 64 * 1024 * 1024,
                 clock: Any = time.monotonic) -> None:
        self.ttl_seconds = float(ttl_seconds)
        self.max_bytes = int(max_bytes)
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._size = 0
        # Renders run in worker threads, so every access is serialized.
        self._lock = threading.Lock()

    @property
    def size_bytes(self) -> int:
        """Current total size of cached values."""
        return self._size

    def _get(self, key: str) -> bytes | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= self._clock():
                self._drop(key)
                return None
            self._entries.move_to_end(key)
            return value

    def _put(self, key: str, value: bytes) -> None:
        if len(value) > self.max_bytes:
            return
        with self._lock:
            if key in self._entries:
                self._drop(key)
            self._entries[key] = (self._clock() + self.ttl_seconds, value)
            self._size += len(value)
            # Evict least recently used entries until the byte cap holds again.
            while self._size > self.max_bytes and self._entries:
                self._drop(next(iter(self._entries)))

    def _drop(self, key: str) -> None:
        _, value = self._entries.pop(key)
        self._size -= len(value)

    def get_page(self, name: str) -> bytes | None:
        """Return a cached render or None."""
        return self._get(name)

    def put_page(self, name: str, png: bytes) -> None:
        """Store a render; oversized values are skipped."""
        self._put(name, png)

    def get_notes(self, key: str) -> str | None:
        """Return the last reading notes for ``key`` or None."""
        value = self._get(_NOTES_PREFIX + key)
        return value.decode("utf-8") if value is not None else None

    def put_notes(self, key: str, notes: str) -> None:
        """Store reading notes for ``key``."""
        self._put(_NOTES_PREFIX + key, notes.encode("utf-8"))


_shared: DeepReadCache | None = None


def shared_deep_read_cache(settings: Any) -> DeepReadCache:
    """Return the process-wide cache, created from settings on first use."""
    global _shared
    if _shared is None:
        _shared = DeepReadCache(
            ttl_seconds=float(getattr(settings, "document_deep_read_cache_ttl_seconds", 1800.0)),
            max_bytes=int(float(getattr(settings, "document_deep_read_cache_max_mb", 64)) * 1024 * 1024),
        )
    return _shared
