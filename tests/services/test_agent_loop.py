"""Tests for the agentic loop: tool calls feed back into the conversation."""

import pytest
from unittest.mock import patch, MagicMock

from services.agent import run, MAX_ITERATIONS
from services.thread_state import STORE, InMemoryThreadStateStore


def _text_block(text: str):
    b = MagicMock()
    b.type = "text"
    b.text = text
    return b


def _tool_block(name: str, input_: dict, id_: str = "tu"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = input_
    b.id = id_
    return b


def _response(stop_reason: str, blocks):
    r = MagicMock()
    r.stop_reason = stop_reason
    r.content = blocks
    return r


@pytest.fixture(autouse=True)
def _reset_store_between_tests():
    if isinstance(STORE, InMemoryThreadStateStore):
        STORE._history.clear()
        STORE._files.clear()
    yield


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_executes_one_tool_then_returns_text(mock_client, mock_notion):
    mock_notion.search.return_value = [{"id": "a", "title": "T", "url": "u", "last_edited_time": ""}]
    mock_client.messages.create.side_effect = [
        _response("tool_use", [_tool_block("notion_search", {"query": "EMS"}, id_="tu1")]),
        _response("end_turn", [_text_block("찾은 결과를 요약했습니다.")]),
    ]

    result = run(user_text="EMS 관련 페이지 찾아줘", thread_ts="T1")

    assert result == "찾은 결과를 요약했습니다."
    assert mock_client.messages.create.call_count == 2
    mock_notion.search.assert_called_once_with(query="EMS")


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_executes_two_tools_in_one_iteration(mock_client, mock_notion):
    mock_notion.search.return_value = []
    mock_notion.read_page.return_value = {"title": "x", "url": "u", "markdown": "m"}
    mock_client.messages.create.side_effect = [
        _response("tool_use", [
            _tool_block("notion_search", {"query": "x"}, id_="t1"),
            _tool_block("notion_read_page", {"page_id": "p"}, id_="t2"),
        ]),
        _response("end_turn", [_text_block("done")]),
    ]

    result = run(user_text="복합 요청", thread_ts="T1")

    assert result == "done"
    # Verify the second API call received both tool_results
    second_call_messages = mock_client.messages.create.call_args_list[1].kwargs["messages"]
    last_user_msg = [m for m in second_call_messages if m["role"] == "user"][-1]
    assert len(last_user_msg["content"]) == 2  # two tool_results
    assert {r["tool_use_id"] for r in last_user_msg["content"]} == {"t1", "t2"}


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_caps_at_max_iterations_and_drops_tools_on_final_call(mock_client, mock_notion):
    mock_notion.search.return_value = []
    # Always return tool_use except on the final call (where tools is omitted)
    tool_resp = _response("tool_use", [_tool_block("notion_search", {"query": "x"}, id_="tu")])
    final_text = _response("end_turn", [_text_block("죄송합니다, 더 도구를 사용할 수 없습니다.")])
    mock_client.messages.create.side_effect = [tool_resp] * (MAX_ITERATIONS - 1) + [final_text]

    result = run(user_text="무한 도구 요청", thread_ts="T1")

    assert result == "죄송합니다, 더 도구를 사용할 수 없습니다."
    assert mock_client.messages.create.call_count == MAX_ITERATIONS
    # Final call must not include `tools`
    final_kwargs = mock_client.messages.create.call_args_list[-1].kwargs
    assert "tools" not in final_kwargs


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_short_circuits_on_ask_user_question(mock_client, mock_notion):
    mock_client.messages.create.side_effect = [
        _response("tool_use", [
            _tool_block(
                "ask_user_question",
                {"question": "어느 페이지를 말씀하시나요?"},
                id_="ask1",
            ),
        ]),
    ]

    result = run(user_text="회의록에 추가해줘", thread_ts="T1")

    # The question text is returned directly; no second API call.
    assert result == "어느 페이지를 말씀하시나요?"
    assert mock_client.messages.create.call_count == 1
    # No Notion tool ran.
    mock_notion.search.assert_not_called()
    mock_notion.read_page.assert_not_called()
    mock_notion.create_page.assert_not_called()
    mock_notion.append_blocks.assert_not_called()
    # History must include a synthetic tool_result so the next turn isn't orphaned.
    persisted = STORE.get_history("T1")
    last_user_msg = [m for m in persisted if m["role"] == "user"][-1]
    assert isinstance(last_user_msg["content"], list)
    assert last_user_msg["content"][0]["tool_use_id"] == "ask1"
    assert last_user_msg["content"][0]["type"] == "tool_result"


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_ask_user_question_emits_placeholders_for_sibling_tools(mock_client, mock_notion):
    # If Claude (mistakenly) emits ask_user_question alongside other tool calls in
    # the same iteration, ALL of them must get synthetic tool_results — otherwise
    # the next turn's API call 400s on an orphan tool_use.
    mock_client.messages.create.side_effect = [
        _response("tool_use", [
            _tool_block("notion_search", {"query": "x"}, id_="search1"),
            _tool_block(
                "ask_user_question",
                {"question": "어느 결과를 선택하시겠어요?"},
                id_="ask1",
            ),
        ]),
    ]

    result = run(user_text="모호한 요청", thread_ts="T1")

    assert result == "어느 결과를 선택하시겠어요?"
    # notion.search was NOT executed (short-circuited).
    mock_notion.search.assert_not_called()
    # But both tool_use ids must have paired tool_results in history.
    persisted = STORE.get_history("T1")
    last_user_msg = [m for m in persisted if m["role"] == "user"][-1]
    ids_in_history = {r["tool_use_id"] for r in last_user_msg["content"]}
    assert ids_in_history == {"search1", "ask1"}
