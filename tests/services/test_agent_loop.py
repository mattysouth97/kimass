"""Tests for the agentic loop: tool calls feed back into the conversation."""

from unittest.mock import patch, MagicMock

from services.agent import run, THREAD_HISTORY, MAX_ITERATIONS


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


def setup_function(_fn):
    THREAD_HISTORY.clear()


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
