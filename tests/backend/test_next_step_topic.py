"""The next-step topic is always copied from the conversation."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.next_step.topic import find_topic

MESSAGES = [
    {"role": "user", "content": "病毒是從哪裡來的？"},
    {"role": "assistant", "content": "常見的有退化假說與 Virus-first hypothesis。"},
    {"role": "user", "content": "退化假說有什麼證據支持？"},
]


def _client(content=None, exc=None):
    create = AsyncMock(side_effect=exc, return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    ))
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("退化假說", ("退化假說", "")),
        ("「退化假說」。", ("退化假說", "")),
        ("virus-first  hypothesis", ("virus-first  hypothesis", "")),
        ("內共生學說", ("", "not_in_conversation")),
        ("NONE", ("", "no_topic")),
        ("", ("", "invalid")),
        (None, ("", "invalid")),
        ("退化假說\n病毒", ("", "invalid")),
        ("退" * 31, ("", "invalid")),
    ],
)
async def test_only_phrases_from_the_conversation_are_accepted(output, expected):
    assert await find_topic(_client(output), "m", MESSAGES) == expected


@pytest.mark.asyncio
async def test_failures_fall_back():
    assert await find_topic(_client(exc=RuntimeError("boom")), "m", MESSAGES) == ("", "llm_error")
    assert await find_topic(None, "m", MESSAGES) == ("", "no_client")
    assert await find_topic(_client("x"), "m", []) == ("", "no_context")


@pytest.mark.asyncio
async def test_recent_topics_reach_the_prompt_only_when_there_are_any():
    client = _client("退化假說")
    await find_topic(client, "m", MESSAGES)
    await find_topic(client, "m", MESSAGES, ["病毒"])
    first, second = (call.kwargs["messages"][0]["content"] for call in client.chat.completions.create.await_args_list)
    assert "最近已經推薦過" not in first
    assert "最近已經推薦過：病毒。" in second


@pytest.mark.asyncio
async def test_stuck_prompt_asks_for_the_concept_the_learner_is_stuck_on():
    client = _client("退化假說")
    await find_topic(client, "m", MESSAGES, stuck=True)
    await find_topic(client, "m", MESSAGES)
    stuck, normal = (call.kwargs["messages"][0]["content"] for call in client.chat.completions.create.await_args_list)
    assert "「最近一則訊息」正在卡住的概念" in stuck
    assert "卡住" not in normal
