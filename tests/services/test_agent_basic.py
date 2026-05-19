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
    # system is now sent as a list of TextBlock dicts so cache_control can
    # be attached. The text still contains "TheKIE".
    assert isinstance(kwargs["system"], list)
    assert kwargs["system"][0]["type"] == "text"
    assert "TheKIE" in kwargs["system"][0]["text"]
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert isinstance(kwargs["tools"], list)
    # Same tools as NOTION_TOOLS in the same order; the last carries a
    # cache_control breakpoint covering all tools before it.
    assert len(kwargs["tools"]) == len(NOTION_TOOLS)
    for sent, expected in zip(kwargs["tools"][:-1], NOTION_TOOLS[:-1]):
        assert sent == expected
    last_sent = kwargs["tools"][-1]
    assert last_sent["cache_control"] == {"type": "ephemeral"}
    assert {k: v for k, v in last_sent.items() if k != "cache_control"} == NOTION_TOOLS[-1]
    assert kwargs["messages"][-1] == {"role": "user", "content": "안녕"}


@patch("services.agent._client")
def test_run_persists_history_keyed_by_thread_ts(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("응답")

    run(user_text="첫 질문", thread_ts="T-abc")

    assert STORE.get_history("T-abc") != []
    assert STORE.get_history("T-abc")[0]["content"] == "첫 질문"
