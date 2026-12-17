"""Next-step suggestion API: flag handling, auto/manual reads, feedback, cleanup."""

import logging
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.main import app, get_current_user
from services.next_step import service as next_step

CARD = {"category": "TRY_YOURSELF", "text": "t", "prefill": "p", "state": "TINKERING"}


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: "u1"
    yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_flag_off_returns_null(client):
    with patch("config.settings.enable_next_step_suggestion", False):
        async with client as c:
            response = await c.get("/api/v1/next-step", params={"conversation_id": "c1"})
    assert response.status_code == 200
    assert response.json() == {"suggestion": None}


@pytest.mark.asyncio
async def test_auto_and_manual_reads_pass_through(client):
    get = AsyncMock(return_value=CARD)
    with patch.object(next_step, "get_suggestion", get):
        async with client as c:
            auto = await c.get("/api/v1/next-step", params={"conversation_id": "c1"})
            manual = await c.get("/api/v1/next-step", params={"conversation_id": "c1", "manual": "true"})
    assert auto.json() == {"suggestion": CARD}
    assert manual.json() == {"suggestion": CARD}
    assert get.await_args_list[0].kwargs == {"manual": False}
    assert get.await_args_list[1].kwargs == {"manual": True}
    assert get.await_args_list[0].args == ("u1", "c1")


@pytest.mark.asyncio
async def test_invalid_conversation_id_is_rejected(client):
    async with client as c:
        response = await c.get("/api/v1/next-step", params={"conversation_id": "a b/../c"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_feedback_logs_labels_only(client, caplog):
    with caplog.at_level(logging.INFO, logger=next_step.__name__):
        async with client as c:
            ok = await c.post("/api/v1/next-step/feedback", json={
                "conversation_id": "c1", "category": "MOVE_FORWARD", "state": "MASTERY", "action": "adopted",
            })
            bad_action = await c.post("/api/v1/next-step/feedback", json={
                "conversation_id": "c1", "category": "MOVE_FORWARD", "state": "MASTERY", "action": "sent",
            })
            bad_category = await c.post("/api/v1/next-step/feedback", json={
                "conversation_id": "c1", "category": "OTHER", "action": "dismissed",
            })
    assert ok.status_code == 200
    assert bad_action.status_code == 422
    assert bad_category.status_code == 422
    assert any(
        "next_step.feedback" in r.getMessage() and "action=adopted" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.asyncio
async def test_delete_clears_conversation_state(client):
    clear = AsyncMock()
    with patch.object(next_step, "clear_conversation", clear):
        async with client as c:
            response = await c.delete("/api/v1/next-step", params={"conversation_id": "c1"})
    assert response.status_code == 200
    clear.assert_awaited_once_with("u1", "c1")
