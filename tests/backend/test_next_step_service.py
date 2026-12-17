"""Per-conversation next-step card state: staging, expiry, staleness, cleanup."""

import fnmatch
import logging
from unittest.mock import AsyncMock, patch

import pytest

import services.memory.store.service as mem_store_module
from services.next_step import service as next_step
from services.next_step.rules import FALLBACK_COPY, NextStepCategory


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
            patch.object(next_step, "phrase_suggestion",
                         AsyncMock(side_effect=lambda c, m, cat, msgs: (FALLBACK_COPY[cat]["text"], "fallback", "no_client"))):
        yield fake


async def _turn(state, conversation="c1"):
    await next_step.on_learner_state("u1", conversation, state)


@pytest.mark.asyncio
async def test_pending_card_is_handed_out_once(redis):
    await _turn("TINKERING")
    card = await next_step.get_suggestion("u1", "c1")
    assert card["category"] == NextStepCategory.TRY_YOURSELF.value
    assert card["prefill"] == FALLBACK_COPY[NextStepCategory.TRY_YOURSELF]["prefill"]
    assert await next_step.get_suggestion("u1", "c1") is None


@pytest.mark.asyncio
async def test_cooldown_and_state_change_per_conversation(redis):
    await _turn("TINKERING")           # turn 1: shown
    assert await next_step.get_suggestion("u1", "c1")
    await _turn("MASTERY")             # turn 2: cooldown
    assert await next_step.get_suggestion("u1", "c1") is None
    await _turn("TINKERING")           # turn 3: same as last shown
    assert await next_step.get_suggestion("u1", "c1") is None
    await _turn("MASTERY")             # turn 4: 3 turns later, changed
    assert (await next_step.get_suggestion("u1", "c1"))["category"] == "MOVE_FORWARD"
    # Another conversation has its own counter.
    await _turn("MASTERY", conversation="c2")
    assert await next_step.get_suggestion("u1", "c2")


@pytest.mark.asyncio
async def test_expired_pending_card_is_discarded(redis):
    await _turn("GIVING_UP")
    with patch.object(next_step.time, "time", return_value=next_step.time.time() + 61):
        assert await next_step.get_suggestion("u1", "c1") is None
    assert "pending" not in redis.data[next_step.state_key("u1", "c1")]


@pytest.mark.asyncio
async def test_pending_card_from_an_older_turn_is_discarded(redis):
    await _turn("GIVING_UP")
    key = next_step.state_key("u1", "c1")
    import json
    data = json.loads(redis.data[key])
    data["turn_seq"] += 1  # a newer turn ran without replacing the card
    redis.data[key] = json.dumps(data)
    assert await next_step.get_suggestion("u1", "c1") is None


@pytest.mark.asyncio
async def test_newer_turn_without_card_clears_pending(redis):
    await _turn("GIVING_UP")
    await _turn("CHITCHAT")
    assert await next_step.get_suggestion("u1", "c1") is None


@pytest.mark.asyncio
async def test_flag_off_does_nothing(redis):
    with patch("config.settings.enable_next_step_suggestion", False):
        await _turn("TINKERING")
        assert await next_step.get_suggestion("u1", "c1") is None
    assert redis.data == {}


@pytest.mark.asyncio
async def test_manual_uses_user_learner_state_and_fixed_copy(redis):
    store = AsyncMock()
    store.get_learner_state.return_value = "RUN_REPEAT"
    with patch("services.memory.store.service.get_global_store", return_value=store):
        card = await next_step.get_suggestion("u1", "c1", manual=True)
    assert card["category"] == "SWITCH_APPROACH"
    assert card["text"] == FALLBACK_COPY[NextStepCategory.SWITCH_APPROACH]["text"]
    store.get_learner_state.return_value = "STARTING"
    with patch("services.memory.store.service.get_global_store", return_value=store):
        assert await next_step.get_suggestion("u1", "c1", manual=True) is None


@pytest.mark.asyncio
async def test_redis_failures_never_raise():
    with patch.object(next_step, "_redis", return_value=BrokenRedis()), \
            patch("config.settings.enable_next_step_suggestion", True):
        await next_step.on_learner_state("u1", "c1", "TINKERING")
        assert await next_step.get_suggestion("u1", "c1") is None
        await next_step.clear_conversation("u1", "c1")


@pytest.mark.asyncio
async def test_logs_carry_labels_but_no_text(caplog):
    fake = FakeRedis()
    llm_text = "要不要回到先驗機率重新看一次？"
    with patch.object(next_step, "_redis", return_value=fake), \
            patch("config.settings.enable_next_step_suggestion", True), \
            patch.object(next_step, "phrase_suggestion", AsyncMock(return_value=(llm_text, "llm", ""))), \
            caplog.at_level(logging.INFO, logger=next_step.__name__):
        await next_step.on_learner_state(
            "u1", "c1", "RUN_REPEAT", recent_messages=[{"role": "user", "content": "先驗機率好難"}]
        )
        card = await next_step.get_suggestion("u1", "c1")
    assert card["text"] == llm_text
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "phrased=llm" in logs and "phrased_llm_total=" in logs and "phrased_fallback_total=" in logs
    assert "先驗機率" not in logs
    assert FALLBACK_COPY[NextStepCategory.SWITCH_APPROACH]["prefill"] not in logs


@pytest.mark.asyncio
async def test_clear_user_and_conversation_only_touch_their_keys(redis):
    redis.data.update({
        "areqa:next_step:u1:c1": "{}",
        "areqa:next_step:u1:c2": "{}",
        "areqa:next_step:u2:c1": "{}",
        "areqa:hot_memory:u1": "{}",
    })
    await next_step.clear_conversation("u1", "c2")
    assert "areqa:next_step:u1:c2" not in redis.data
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
