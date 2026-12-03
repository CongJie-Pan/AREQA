"""DeepReadCache invariants: hits, TTL, byte cap, key isolation."""

from __future__ import annotations

from services.agent_harness.cache import DeepReadCache, deep_read_cache_key


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_hit_and_miss():
    cache = DeepReadCache()
    assert cache.get_page("k:1") is None
    cache.put_page("k:1", b"png")
    assert cache.get_page("k:1") == b"png"
    cache.put_notes("k", "- p.1: 筆記")
    assert cache.get_notes("k") == "- p.1: 筆記"


def test_entries_expire_after_ttl():
    clock = _Clock()
    cache = DeepReadCache(ttl_seconds=10, clock=clock)
    cache.put_notes("k", "notes")
    clock.now = 9.9
    assert cache.get_notes("k") == "notes"
    clock.now = 10.0
    assert cache.get_notes("k") is None
    assert cache.size_bytes == 0


def test_byte_cap_evicts_least_recently_used():
    cache = DeepReadCache(max_bytes=10)
    cache.put_page("a", b"1234")
    cache.put_page("b", b"1234")
    assert cache.get_page("a") == b"1234"  # "a" is now most recently used
    cache.put_page("c", b"1234")
    assert cache.get_page("b") is None
    assert cache.get_page("a") == b"1234" and cache.get_page("c") == b"1234"
    assert cache.size_bytes == 8


def test_oversized_values_are_skipped_and_replacing_keeps_size_exact():
    cache = DeepReadCache(max_bytes=5)
    cache.put_page("big", b"123456")
    assert cache.get_page("big") is None and cache.size_bytes == 0
    cache.put_page("x", b"12")
    cache.put_page("x", b"123")
    assert cache.size_bytes == 3


def test_keys_isolate_conversations_and_files():
    one = deep_read_cache_key("conv-a", b"%PDF-1")
    assert one == deep_read_cache_key("conv-a", b"%PDF-1")
    assert one != deep_read_cache_key("conv-b", b"%PDF-1")
    assert one != deep_read_cache_key("conv-a", b"%PDF-2")
    assert "PDF" not in one
