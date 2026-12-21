"""Per-conversation next-step action state: staging, expiry, staleness, cleanup."""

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
            patch.object(next_step, "find_topic", AsyncMock(return_value=("", "no_client"))):
        yield fake


async def _turn(state, conversation="c1"):
    await next_step.on_learner_state("u1", conversation, state)


async def _read(conversation="c1", **kwargs):
    return await next_step.get_suggestion("u1", conversation, **kwargs)


@pytest.mark.asyncio
async def test_staged_action_is_handed_out_once(redis):
    await _turn("TINKERING")
    action = await _read()
    assert action["category"] == "TRY_YOURSELF"
    assert action["state"] == "TINKERING"
    assert await _read() is None


@pytest.mark.asyncio
async def test_same_state_gives_a_different_action_every_turn(redis):
    texts = []
    for state in ("TINKERING", "CHITCHAT", "TINKERING", "TINKERING"):
        await _turn(state)
        action = await _read()
        if action:
            texts.append(action["text"])
    assert len(texts) == len(set(texts)) == 3


@pytest.mark.asyncio
async def test_new_conversation_continues_the_rotation(redis):
    """2026-12-17: every conversation started over with the same practice sentence."""
    texts = []
    for conversation in ("c1", "c2", "c3"):
        await _turn("TINKERING", conversation)
        texts.append((await _read(conversation))["text"])
    assert len(set(texts)) == 3


@pytest.mark.asyncio
async def test_conversation_from_before_the_rotation_skips_the_sentence_it_already_showed(redis):
    await _turn("TINKERING", "new")
    first = (await _read("new"))["text"]
    redis.data.clear()
    redis.data[next_step.state_key("u1", "c1")] = json.dumps({"turn_seq": 5})
    await _turn("TINKERING")
    assert (await _read())["text"] != first


@pytest.mark.asyncio
async def test_recent_topics_are_passed_on_so_another_concept_is_preferred(redis):
    find = AsyncMock(side_effect=[(topic, "") for topic in "ABCDE"])
    with patch.object(next_step, "find_topic", find):
        for _ in range(5):
            await _turn("TINKERING")
    assert [call.args[3] for call in find.await_args_list] == [
        [], ["A"], ["A", "B"], ["A", "B", "C"], ["B", "C", "D"],
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["RUN_REPEAT", "GIVING_UP"])
async def test_stuck_learner_keeps_the_concept_they_are_stuck_on(redis, state):
    find = AsyncMock(return_value=("退化假說", ""))
    with patch.object(next_step, "find_topic", find):
        await _turn("TINKERING")
        await _turn(state)
        await _turn("MASTERY")
    assert [call.args[3] for call in find.await_args_list] == [[], [], ["退化假說"]]
    assert [call.kwargs["stuck"] for call in find.await_args_list] == [False, True, False]


@pytest.mark.asyncio
async def test_served_is_logged_once_per_handed_out_action_without_text(redis, caplog):
    with patch.object(next_step, "find_topic", AsyncMock(return_value=("先驗機率", ""))), \
            caplog.at_level(logging.INFO, logger=next_step.__name__):
        await _turn("RUN_REPEAT")
        action = await _read()
        assert await _read() is None  # already handed out
        await _turn("RUN_REPEAT")
        with patch.object(next_step.time, "time", return_value=time.time() + 25):
            assert await _read(max_age_seconds=5) is None  # discarded, not served
    served = [r.getMessage() for r in caplog.records if r.getMessage().startswith("next_step.served")]
    assert served == [
        "next_step.served conversation_id=c1 category=SWITCH_APPROACH state=RUN_REPEAT variant=0 phrased=llm"
    ]
    assert set(action) == {"category", "text", "message", "state"}
    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert not any(text in logs for text in ("先驗機率", action["text"], action["message"]))


@pytest.mark.asyncio
async def test_after_choosing_practice_the_next_action_is_a_hint(redis):
    await _turn("TINKERING")
    chosen = (await _read())["message"]
    await next_step.on_learner_state(
        "u1", "c1", "TINKERING", recent_messages=[{"role": "user", "content": chosen}]
    )
    assert "提示" in (await _read())["text"]


@pytest.mark.asyncio
async def test_topic_reaches_the_action(redis):
    with patch.object(next_step, "find_topic", AsyncMock(return_value=("退化假說", ""))):
        await _turn("MASTERY")
    action = await _read()
    assert "退化假說" in action["text"] and "退化假說" in action["message"]


@pytest.mark.asyncio
async def test_expired_action_is_discarded(redis):
    await _turn("GIVING_UP")
    with patch.object(next_step.time, "time", return_value=time.time() + next_step.PENDING_TTL_SECONDS + 1):
        assert await _read() is None
    assert next_step.pending_key("u1", "c1") not in redis.data


@pytest.mark.asyncio
async def test_action_staged_before_the_current_turn_started_is_discarded(redis):
    """The learner sent a new message before the previous turn's action was read."""
    await _turn("GIVING_UP")
    with patch.object(next_step.time, "time", return_value=time.time() + 25):
        assert await _read(max_age_seconds=5) is None


@pytest.mark.asyncio
async def test_action_from_an_older_turn_is_discarded(redis):
    await _turn("GIVING_UP")
    redis.data[next_step.state_key("u1", "c1")] = json.dumps({"turn_seq": 2})
    assert await _read() is None


@pytest.mark.asyncio
async def test_newer_turn_without_action_clears_the_staged_one(redis):
    await _turn("GIVING_UP")
    await _turn("CHITCHAT")
    assert await _read() is None


@pytest.mark.asyncio
async def test_flag_off_does_nothing(redis):
    with patch("config.settings.enable_next_step_suggestion", False):
        await _turn("TINKERING")
        assert await _read() is None
    assert redis.data == {}


@pytest.mark.asyncio
async def test_redis_failures_never_raise():
    with patch.object(next_step, "_redis", return_value=BrokenRedis()), \
            patch("config.settings.enable_next_step_suggestion", True):
        await _turn("TINKERING")
        assert await _read() is None
        await next_step.clear_conversation("u1", "c1")


@pytest.mark.asyncio
async def test_logs_carry_labels_but_no_text(redis, caplog):
    with patch.object(next_step, "find_topic", AsyncMock(return_value=("先驗機率", ""))), \
            caplog.at_level(logging.INFO, logger=next_step.__name__):
        await next_step.on_learner_state(
            "u1", "c1", "RUN_REPEAT", recent_messages=[{"role": "user", "content": "先驗機率好難"}]
        )
        action = await _read()
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "phrased=llm" in logs and "phrased_llm_total=" in logs and "phrased_fallback_total=" in logs
    assert "先驗機率" not in logs
    assert action["message"] not in logs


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


@pytest.mark.asyncio
async def test_first_mastery_of_a_conversation_offers_the_self_summary_first(redis, caplog):
    with caplog.at_level(logging.INFO, logger=next_step.__name__):
        await _turn("MASTERY")
        first = await _read()
        await _turn("MASTERY")
        second = await _read()
        await _turn("MASTERY", conversation="c2")
        other_conversation = await _read("c2")
    assert first["category"] == "MOVE_FORWARD"
    assert first["text"].startswith("用自己的話總結")
    assert not second["text"].startswith("用自己的話總結")
    assert other_conversation["text"].startswith("用自己的話總結")
    # The summary did not use up a slot of the learner's rotation: only the second turn advanced it.
    assert second["text"].startswith("找出關於")
    assert json.loads(redis.data[next_step.rotation_key("u1")])["MOVE_FORWARD"] == 2
    proposed = [r.getMessage() for r in caplog.records if r.getMessage().startswith("next_step.proposed")]
    assert "variant=summary_first" in proposed[0]


@pytest.mark.asyncio
async def test_after_choosing_the_summary_no_action_interrupts_it(redis, caplog):
    await _turn("MASTERY")
    chosen = (await _read())["message"]
    with caplog.at_level(logging.INFO, logger=next_step.__name__):
        for state in ("MASTERY", "TINKERING"):
            await next_step.on_learner_state(
                "u1", "c1", state, recent_messages=[{"role": "user", "content": chosen}]
            )
            assert await _read() is None
    skipped = [r.getMessage() for r in caplog.records if r.getMessage().startswith("next_step.skipped")]
    assert skipped == [
        "next_step.skipped conversation_id=c1 state=MASTERY reason=awaiting_summary",
        "next_step.skipped conversation_id=c1 state=TINKERING reason=awaiting_summary",
    ]
    # Once the learner has sent the summary itself, actions resume normally.
    await next_step.on_learner_state(
        "u1", "c1", "MASTERY", recent_messages=[{"role": "user", "content": "我覺得甲午戰爭輸在……"}]
    )
    assert (await _read())["category"] == "MOVE_FORWARD"


@pytest.mark.asyncio
async def test_check_question_after_mastery_still_offers_a_hint(redis):
    await _turn("MASTERY")
    await _read()  # summary first
    await _turn("MASTERY")
    check = (await _read())["message"]
    await next_step.on_learner_state("u1", "c1", "MASTERY", recent_messages=[{"role": "user", "content": check}])
    assert "提示" in (await _read())["text"]
