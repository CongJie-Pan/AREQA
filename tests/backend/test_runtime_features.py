from fastapi.testclient import TestClient
from unittest.mock import patch

from backend.main import app

app.router.on_startup.clear()
app.router.on_shutdown.clear()

client = TestClient(app)


def test_runtime_features_default_shape():
    response = client.get("/api/v1/features")

    assert response.status_code == 200
    assert response.json() == {"conversationHistoryDebugLogs": True, "nextStepSuggestion": True}


def test_runtime_features_follow_backend_settings():
    with patch("config.settings.enable_conversation_history_debug_logs", False), \
            patch("config.settings.enable_next_step_suggestion", False):
        response = client.get("/api/v1/features")

    assert response.status_code == 200
    assert response.json() == {"conversationHistoryDebugLogs": False, "nextStepSuggestion": False}


def test_runtime_features_expose_next_step_flag():
    with patch("config.settings.enable_next_step_suggestion", True):
        response = client.get("/api/v1/features")

    assert response.status_code == 200
    assert response.json()["nextStepSuggestion"] is True
