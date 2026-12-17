"""Model wording for next-step cards stays within the conversation's concepts."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.next_step.phrasing import phrase_suggestion, unknown_terms
from services.next_step.rules import FALLBACK_COPY, NextStepCategory

MESSAGES = [
    {"role": "user", "content": "我還是不懂貝氏定理裡的先驗機率是什麼"},
    {"role": "assistant", "content": "先驗機率是看到資料之前的信念……"},
    {"role": "user", "content": "那後驗機率呢？我一直搞混"},
]


def _client(content=None, exc=None):
    create = AsyncMock()
    if exc:
        create.side_effect = exc
    else:
        create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.mark.asyncio
async def test_rewording_with_conversation_concepts_is_used():
    text, phrased, reason = await phrase_suggestion(
        _client("要不要先回到先驗機率，用更基礎的例子重新看一次？"),
        "m",
        NextStepCategory.SWITCH_APPROACH,
        MESSAGES,
    )
    assert (phrased, reason) == ("llm", "")
    assert "先驗機率" in text


@pytest.mark.asyncio
async def test_new_concept_falls_back_to_fixed_copy():
    text, phrased, reason = await phrase_suggestion(
        _client("要不要先複習條件期望值，再回來看先驗機率？"),
        "m",
        NextStepCategory.SWITCH_APPROACH,
        MESSAGES,
    )
    assert (phrased, reason) == ("fallback", "unknown_terms")
    assert text == FALLBACK_COPY[NextStepCategory.SWITCH_APPROACH]["text"]


@pytest.mark.asyncio
async def test_generic_copy_words_are_whitelisted():
    text, phrased, _ = await phrase_suggestion(
        _client("要不要自己試一題練習，確認理解？"),
        "m",
        NextStepCategory.TRY_YOURSELF,
        MESSAGES,
    )
    assert phrased == "llm"


@pytest.mark.asyncio
async def test_llm_error_falls_back():
    text, phrased, reason = await phrase_suggestion(
        _client(exc=RuntimeError("boom")), "m", NextStepCategory.MOVE_FORWARD, MESSAGES
    )
    assert (text, phrased, reason) == (
        FALLBACK_COPY[NextStepCategory.MOVE_FORWARD]["text"], "fallback", "llm_error"
    )


@pytest.mark.asyncio
async def test_missing_client_or_context_falls_back():
    assert (await phrase_suggestion(None, "m", NextStepCategory.MOVE_FORWARD, MESSAGES))[2] == "no_client"
    assert (await phrase_suggestion(_client("x"), "m", NextStepCategory.MOVE_FORWARD, []))[2] == "no_context"


@pytest.mark.asyncio
async def test_multiline_or_long_output_is_invalid():
    _, phrased, reason = await phrase_suggestion(
        _client("第一行\n第二行"), "m", NextStepCategory.MOVE_FORWARD, MESSAGES
    )
    assert (phrased, reason) == ("fallback", "invalid")


def test_unknown_terms_flags_latin_words_not_in_conversation():
    assert unknown_terms("試試 Bayesian network", "我們在講 Bayesian") == ["network"]
