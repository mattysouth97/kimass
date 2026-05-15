"""Tests for services.agent — the no-tool, single-call case first."""

import pytest
from unittest.mock import patch, MagicMock

from prompts.tools import NOTION_TOOLS
from services.agent import run
from services.thread_state import STORE, InMemoryThreadStateStore


def _fake_end_turn_response(text: str):
    msg = MagicMock()
    msg.stop_reason = "end_turn"
    block = MagicMock()
    block.type = "text"
    block.text = text
    msg.content = [block]
    return msg


@pytest.fixture(autouse=True)
def _reset_store_between_tests():
    if isinstance(STORE, InMemoryThreadStateStore):
        STORE._history.clear()
        STORE._files.clear()
    yield


@patch("services.agent._client")
def test_run_returns_final_text_on_end_turn(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("안녕하세요!")

    result = run(user_text="안녕", thread_ts="T1")

    assert result == "안녕하세요!"


@patch("services.agent._client")
def test_run_calls_anthropic_with_system_prompt_and_tools(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("ok")

    run(user_text="안녕", thread_ts="T1")

    kwargs = mock_client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-sonnet-4-5"
    # Assert against the module constant rather than a hard-coded number so a
    # future MAX_TOKENS change doesn't require a test edit.
    from services.agent import MAX_TOKENS
    assert kwargs["max_tokens"] == MAX_TOKENS
    assert "TheKIE" in kwargs["system"]
    assert isinstance(kwargs["tools"], list)
    assert kwargs["tools"] == NOTION_TOOLS    # exact reference, not count
    assert kwargs["messages"][-1] == {"role": "user", "content": "안녕"}


@patch("services.agent._client")
def test_run_persists_history_keyed_by_thread_ts(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("응답")

    run(user_text="첫 질문", thread_ts="T-abc")

    assert STORE.get_history("T-abc") != []
    assert STORE.get_history("T-abc")[0]["content"] == "첫 질문"
