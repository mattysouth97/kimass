"""Tests for services.manus.delegate_task — HTTP wrapper for Manus delegation."""

import pytest
from unittest.mock import patch, MagicMock

from services import manus


@patch("services.manus.requests")
def test_delegate_task_happy_path(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "test-key-abc")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "id": "manus_task_123",
        "status_url": "https://manus.im/tasks/manus_task_123",
        "estimated_completion": "2026-05-13T18:00:00Z",
    }
    mock_resp.raise_for_status.return_value = None
    mock_requests.post.return_value = mock_resp

    result = manus.delegate_task(
        task_type="competitor_research",
        prompt="EMS 시장 경쟁사 5곳 조사",
    )

    assert result["manus_task_id"] == "manus_task_123"
    assert result["status_url"] == "https://manus.im/tasks/manus_task_123"

    # Verify request shape
    call_kwargs = mock_requests.post.call_args
    assert call_kwargs[0][0] == "https://api.manus.im/v1/tasks"
    assert call_kwargs[1]["json"]["task_type"] == "competitor_research"
    assert call_kwargs[1]["headers"]["Authorization"] == "Bearer test-key-abc"


def test_delegate_task_raises_when_env_missing(monkeypatch):
    monkeypatch.delenv("MANUS_API_URL", raising=False)
    monkeypatch.delenv("MANUS_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="MANUS_API_URL"):
        manus.delegate_task(task_type="general", prompt="test")


@patch("services.manus.requests")
def test_delegate_task_sanitizes_token_in_errors(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "secret-token-xyz")

    # requests.post raises an exception containing the URL AND the token
    import requests as real_requests
    mock_requests.exceptions.RequestException = real_requests.exceptions.RequestException
    mock_requests.post.side_effect = real_requests.exceptions.RequestException(
        "Connection failed: GET https://api.manus.im/v1/tasks with token secret-token-xyz"
    )

    with pytest.raises(RuntimeError) as exc_info:
        manus.delegate_task(task_type="general", prompt="test")

    err_msg = str(exc_info.value)
    assert "secret-token-xyz" not in err_msg
    assert "https://api.manus.im/v1/tasks" not in err_msg


@patch("services.manus.requests")
def test_delegate_task_passes_optional_notion_db(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "k")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"id": "t1", "status_url": "u", "estimated_completion": ""}
    mock_resp.raise_for_status.return_value = None
    mock_requests.post.return_value = mock_resp

    manus.delegate_task(
        task_type="competitor_research",
        prompt="조사",
        notion_target_db="abc-def-123",
    )

    body = mock_requests.post.call_args[1]["json"]
    assert body["notion_target_db"] == "abc-def-123"
