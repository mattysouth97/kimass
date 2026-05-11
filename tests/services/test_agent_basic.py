"""Tests for services.agent — the no-tool, single-call case first."""

from unittest.mock import patch, MagicMock

from prompts.tools import NOTION_TOOLS
from services.agent import run, THREAD_HISTORY


def _fake_end_turn_response(text: str):
    msg = MagicMock()
    msg.stop_reason = "end_turn"
    block = MagicMock()
    block.type = "text"
    block.text = text
    msg.content = [block]
    return msg


def setup_function(_fn):
    THREAD_HISTORY.clear()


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
    assert kwargs["max_tokens"] == 2048
    assert "TheKIE" in kwargs["system"]
    assert isinstance(kwargs["tools"], list)
    assert kwargs["tools"] == NOTION_TOOLS    # exact reference, not count
    assert kwargs["messages"][-1] == {"role": "user", "content": "안녕"}


@patch("services.agent._client")
def test_run_persists_history_keyed_by_thread_ts(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("응답")

    run(user_text="첫 질문", thread_ts="T-abc")

    assert "T-abc" in THREAD_HISTORY
    assert THREAD_HISTORY["T-abc"][0]["content"] == "첫 질문"
