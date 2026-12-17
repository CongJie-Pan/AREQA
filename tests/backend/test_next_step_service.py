"""Per-conversation next-step panel state: staging, expiry, staleness, cleanup."""

import fnmatch
import json
import logging
import time
from unittest.mock import AsyncMock, patch

import pytest

import services.memory.store.service as mem_store_module
from services.next_step import service as next_step


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)

    async def scan_iter(self, match="*", count=None):
        for key in list(self.data):
            if fnmatch.fnmatchcase(key, match):
                yield key


class BrokenRedis(FakeRedis):
    async def get(self, key):
        raise ConnectionError("down")

    async def set(self, key, value, ex=None):
        raise ConnectionError("down")


@pytest.fixture
def redis():
    fake = FakeRedis()
    with patch.object(next_step, "_redis", return_value=fake), \
            patch("config.settings.enable_next_step_suggestion", True), \
            patch("config.settings.next_step_cooldown_turns", 3), \
            patch.object(next_step, "find_topic", AsyncMock(return_value=("", "no_client"))):
        yield fake


async def _turn(state, conversation="c1"):
    await next_step.on_learner_state("u1", conversation, state)


async def _read(conversation="c1", **kwargs):
    return await next_step.get_suggestion("u1", conversation, **kwargs)


@pytest.mark.asyncio
async def test_staged_panel_is_handed_out_once(redis):
    await _turn("TINKERING")
    panel = await _read()
    assert panel["recommended"] == "TRY_YOURSELF"
    assert panel["state"] == "TINKERING"
    assert len(panel["options"]) == 3
    assert await _read() is None


@pytest.mark.asyncio
async def test_panel_returns_every_turn_even_when_the_state_stays_the_same(redis):
    for _ in range(3):
        await _turn("TINKERING")
        assert await _read()


@pytest.mark.asyncio
async def test_dismissal_hides_three_turns_in_that_conversation_only(redis):
    await _turn("TINKERING")
    assert await _read()
    await next_step.record_feedback("u1", "c1", "TRY_YOURSELF", "TINKERING", "dismissed")
    shown = []
    for _ in range(4):
        await _turn("MASTERY")
        shown.append(await _read() is not None)
    assert shown == [False, False, False, True]
    await _turn("MASTERY", conversation="c2")
    assert await _read("c2")


@pytest.mark.asyncio
async def test_adopting_does_not_start_the_cooldown(redis):
    await _turn("TINKERING")
    await next_step.record_feedback("u1", "c1", "MOVE_FORWARD", "TINKERING", "adopted")
    await _turn("TINKERING")
    assert await _read()


@pytest.mark.asyncio
async def test_topic_reaches_every_option(redis):
    with patch.object(next_step, "find_topic", AsyncMock(return_value=("退化假說", ""))):
        await _turn("MASTERY")
    assert all("退化假說" in option["prefill"] for option in (await _read())["options"])


@pytest.mark.asyncio
async def test_expired_panel_is_discarded(redis):
    await _turn("GIVING_UP")
    with patch.object(next_step.time, "time", return_value=time.time() + 61):
        assert await _read() is None
    assert next_step.pending_key("u1", "c1") not in redis.data


@pytest.mark.asyncio
async def test_panel_staged_before_the_current_answer_finished_is_discarded(redis):
    """The learner sent a new message before the previous turn's panel was read."""
    await _turn("GIVING_UP")
    with patch.object(next_step.time, "time", return_value=time.time() + 25):
        assert await _read(max_age_seconds=5) is None


@pytest.mark.asyncio
async def test_panel_from_an_older_turn_is_discarded(redis):
    await _turn("GIVING_UP")
    redis.data[next_step.state_key("u1", "c1")] = json.dumps({"turn_seq": 2})
    assert await _read() is None


@pytest.mark.asyncio
async def test_newer_turn_without_panel_clears_the_staged_one(redis):
    await _turn("GIVING_UP")
    await _turn("CHITCHAT")
    assert await _read() is None


@pytest.mark.asyncio
async def test_flag_off_does_nothing(redis):
    with patch("config.settings.enable_next_step_suggestion", False):
        await _turn("TINKERING")
        assert await _read() is None
        await next_step.record_feedback("u1", "c1", "TRY_YOURSELF", "TINKERING", "dismissed")
    assert redis.data == {}


@pytest.mark.asyncio
async def test_redis_failures_never_raise():
    with patch.object(next_step, "_redis", return_value=BrokenRedis()), \
            patch("config.settings.enable_next_step_suggestion", True):
        await _turn("TINKERING")
        assert await _read() is None
        await next_step.record_feedback("u1", "c1", "TRY_YOURSELF", "TINKERING", "dismissed")
        await next_step.clear_conversation("u1", "c1")


@pytest.mark.asyncio
async def test_logs_carry_labels_but_no_text(redis, caplog):
    with patch.object(next_step, "find_topic", AsyncMock(return_value=("先驗機率", ""))), \
            caplog.at_level(logging.INFO, logger=next_step.__name__):
        await next_step.on_learner_state(
            "u1", "c1", "RUN_REPEAT", recent_messages=[{"role": "user", "content": "先驗機率好難"}]
        )
        panel = await _read()
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "phrased=llm" in logs and "phrased_llm_total=" in logs and "phrased_fallback_total=" in logs
    assert "先驗機率" not in logs
    assert all(option["prefill"] not in logs for option in panel["options"])


@pytest.mark.asyncio
async def test_clear_user_and_conversation_only_touch_their_keys(redis):
    redis.data.update({
        "areqa:next_step:u1:c1": "{}",
        "areqa:next_step:u1:c2": "{}",
        "areqa:next_step:u1:c2:pending": "{}",
        "areqa:next_step:u2:c1": "{}",
        "areqa:hot_memory:u1": "{}",
    })
    await next_step.clear_conversation("u1", "c2")
    assert not [key for key in redis.data if ":c2" in key]
    assert await next_step.clear_user("u1") == 1
    assert set(redis.data) == {"areqa:next_step:u2:c1", "areqa:hot_memory:u1"}


@pytest.mark.asyncio
async def test_clear_all_memory_removes_next_step_keys():
    fake = FakeRedis()
    fake.data.update({"areqa:next_step:u1:c1": "{}", "areqa:next_step:u2:c1": "{}"})
    with patch("services.memory.store.service.get_redis", return_value=fake):
        store = mem_store_module.MemoryStore()
        await store.clear_all_memory("u1")
    assert "areqa:next_step:u1:c1" not in fake.data
    assert "areqa:next_step:u2:c1" in fake.data
