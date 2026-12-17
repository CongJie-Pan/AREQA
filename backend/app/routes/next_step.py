"""Next-step suggestion panel API.

The panel is a dismissible hint: reading it never changes chat behavior.
Feedback is logged as labels only (no text); a dismissal also hides the panel
for the next few turns of that conversation.
Disabled flag or any failure returns ``{"suggestion": null}``.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import get_current_user
from services.next_step import service as next_step_service
from services.next_step.rules import NextStepCategory

router = APIRouter()
logger = logging.getLogger(__name__)

_CONVERSATION_ID = re.compile(r"^[A-Za-z0-9_\-]{1,128}$")
_LEARNER_STATES = Literal[
    "NOT_STARTED", "STARTING", "TINKERING", "RUN_REPEAT", "GIVING_UP", "MASTERY", "CHITCHAT", ""
]


def _validate_conversation_id(conversation_id: str) -> str:
    if not _CONVERSATION_ID.match(conversation_id or ""):
        raise HTTPException(status_code=400, detail="Invalid conversation_id")
    return conversation_id


class NextStepFeedbackRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    category: NextStepCategory
    state: _LEARNER_STATES = ""
    action: Literal["adopted", "dismissed"]


@router.get("/api/v1/next-step")
async def get_next_step(
    conversation_id: str = Query(...),
    max_age: float = Query(60, ge=0, le=60, description="Seconds since the answer finished"),
    current_user_id: str = Depends(get_current_user),
):
    _validate_conversation_id(conversation_id)
    suggestion = await next_step_service.get_suggestion(
        current_user_id, conversation_id, max_age_seconds=max_age
    )
    return {"suggestion": suggestion}


@router.post("/api/v1/next-step/feedback")
async def next_step_feedback(
    payload: NextStepFeedbackRequest,
    current_user_id: str = Depends(get_current_user),
):
    _validate_conversation_id(payload.conversation_id)
    await next_step_service.record_feedback(
        current_user_id, payload.conversation_id, payload.category.value, payload.state, payload.action
    )
    return {"status": "ok"}


@router.delete("/api/v1/next-step")
async def clear_next_step(
    conversation_id: str = Query(...),
    current_user_id: str = Depends(get_current_user),
):
    """Called after a conversation is deleted so its panel state goes with it."""
    _validate_conversation_id(conversation_id)
    await next_step_service.clear_conversation(current_user_id, conversation_id)
    return {"status": "ok"}
