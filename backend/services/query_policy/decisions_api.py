"""Call OpenRouter's Decisions API with the configured decision model.

The teaching decision and the PDF paper-intent decision share this helper so
the model and endpoint are configured in one place (``MODEL_DECISION``).
Callers own their structured logs; state may hold learner text and must never
be logged.
"""

from __future__ import annotations

from typing import Any

from config import settings

DECISIONS_ENDPOINT = "https://openrouter.ai/api/v1/decisions"


async def decide(client: Any, state: dict[str, Any], questions: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Return one allowlisted choice per question.

    Raises:
        ValueError: When an answer is missing or not one of the offered choices.
    """

    response = await client.with_options(max_retries=0).post(
        DECISIONS_ENDPOINT,
        cast_to=object,
        body={"model": settings.model_decision, "state": state, "questions": questions},
    )
    answers = response.get("answers") if isinstance(response, dict) else None
    if not isinstance(answers, dict):
        raise ValueError("Decision response has no answers")
    choices: dict[str, str] = {}
    for name, question in questions.items():
        answer = answers.get(name)
        choice = answer.get("choice") if isinstance(answer, dict) else None
        if not isinstance(choice, str) or choice not in question["criteria"]:
            raise ValueError("Unexpected decision")
        choices[name] = choice
    return choices
