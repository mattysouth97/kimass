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


@patch("prompts.capabilities.notion.notion")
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


@patch("prompts.capabilities.notion.notion")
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


@patch("prompts.capabilities.notion.notion")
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


@patch("prompts.capabilities.notion.notion")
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


@patch("prompts.capabilities.notion.notion")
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


# ---------------------------------------------------------------------------
# Regression: max_tokens truncation mid-tool-call must not poison history.
#
# Root cause of the recurring "처리 중 오류가 발생했습니다" / API 400
# "tool_use ids found without tool_result blocks": a turn that stopped on
# `max_tokens` while a tool_use block was in `content` used to break the loop
# WITHOUT executing the tool or appending a tool_result — persisting an orphan
# tool_use that bricked the thread on every subsequent turn.
# ---------------------------------------------------------------------------


@patch("prompts.capabilities.notion.notion")
@patch("services.agent._client")
def test_max_tokens_with_tool_use_does_not_poison_history(mock_client, mock_notion):
    """stop_reason='max_tokens' WITH a tool_use block must still execute + pair it."""
    mock_notion.search.return_value = []
    mock_client.messages.create.side_effect = [
        # iter 0: truncated mid-tool-call — stop_reason is max_tokens, not tool_use,
        # but content still carries a tool_use block.
        _response("max_tokens", [_tool_block("notion_search", {"query": "x"}, id_="tu_trunc")]),
        # iter 1: clean finish once the tool result is fed back.
        _response("end_turn", [_text_block("완료")]),
    ]

    result = run(user_text="검색해줘", thread_ts="T_mt")

    # The loop must have executed the tool despite stop_reason != "tool_use".
    assert result == "완료"
    mock_notion.search.assert_called_once_with(query="x")

    # Persisted history must pair the tool_use with a tool_result — no orphan.
    persisted = STORE.get_history("T_mt")
    for idx, m in enumerate(persisted):
        if m["role"] != "assistant":
            continue
        tu_ids = {
            getattr(b, "id", None) for b in m["content"]
            if getattr(b, "type", None) == "tool_use"
        }
        if "tu_trunc" in tu_ids:
            nxt = persisted[idx + 1]
            assert nxt["role"] == "user"
            assert isinstance(nxt["content"], list)
            assert {r["tool_use_id"] for r in nxt["content"]} >= {"tu_trunc"}
            break
    else:
        pytest.fail("assistant tool_use message not found in persisted history")


def test_sanitize_loaded_history_pairs_orphan_tool_use():
    """A persisted history ending in an orphan tool_use self-heals on load."""
    from services.agent import _sanitize_loaded_history

    poisoned = [
        {"role": "user", "content": "안녕"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_orphan", "name": "notion_search", "input": {}}
        ]},
    ]
    repaired = _sanitize_loaded_history(poisoned)

    assert len(repaired) == 3
    assert repaired[2]["role"] == "user"
    assert repaired[2]["content"][0]["type"] == "tool_result"
    assert {r["tool_use_id"] for r in repaired[2]["content"]} == {"toolu_orphan"}


def test_sanitize_loaded_history_leaves_valid_history_untouched():
    from services.agent import _sanitize_loaded_history

    valid = [
        {"role": "user", "content": "안녕"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "x", "input": {}}
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
        ]},
        {"role": "assistant", "content": [{"type": "text", "text": "완료"}]},
    ]
    assert _sanitize_loaded_history(valid) == valid


def test_sanitize_loaded_history_handles_sdk_block_objects():
    """Content blocks can be SDK objects — the in-memory store keeps them as-is."""
    from services.agent import _sanitize_loaded_history

    tu = _tool_block("notion_search", {}, id_="toolu_obj")
    poisoned = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [tu]},
    ]
    repaired = _sanitize_loaded_history(poisoned)

    assert len(repaired) == 3
    assert repaired[2]["content"][0]["tool_use_id"] == "toolu_obj"


def test_sanitize_loaded_history_empty_is_noop():
    from services.agent import _sanitize_loaded_history

    assert _sanitize_loaded_history([]) == []


# ---------------------------------------------------------------------------
# Token-budget trim: history is bounded by token estimate, not just count,
# so a long conversation never produces a `prompt is too long` 400.
# ---------------------------------------------------------------------------


def test_estimate_tokens_rough():
    from services.agent import _estimate_tokens
    # 300 chars / _CHARS_PER_TOKEN(3) = 100
    assert _estimate_tokens([{"role": "user", "content": "x" * 300}]) == 100


def test_trim_to_token_budget_noop_when_under():
    from services.agent import _trim_to_token_budget
    msgs = [{"role": "user", "content": "small"}]
    assert _trim_to_token_budget(msgs) is msgs  # untouched, same reference


def test_trim_to_token_budget_drops_oldest(monkeypatch):
    from services.agent import _trim_to_token_budget
    monkeypatch.setattr("services.agent._TOKEN_BUDGET", 50)
    msgs = [
        {"role": "user", "content": "x" * 300},       # oldest — dropped
        {"role": "assistant", "content": "y" * 300},
        {"role": "user", "content": "recent"},        # final — always kept
    ]
    result = _trim_to_token_budget(msgs)
    assert result[-1] == {"role": "user", "content": "recent"}
    assert len(result) < 3


def test_trim_to_token_budget_keeps_final_message_even_if_huge(monkeypatch):
    from services.agent import _trim_to_token_budget
    monkeypatch.setattr("services.agent._TOKEN_BUDGET", 10)
    msgs = [
        {"role": "user", "content": "x" * 3000},
        {"role": "user", "content": "y" * 3000},  # final — kept even though over budget
    ]
    result = _trim_to_token_budget(msgs)
    assert len(result) == 1
    assert result[0]["content"] == "y" * 3000


def test_trim_to_token_budget_drops_orphan_tool_result_at_front(monkeypatch):
    """Dropping a tool_use-bearing assistant message must also drop the
    tool_result user message that followed it — otherwise the trimmed history
    starts with an orphan tool_result, which the API also rejects."""
    from services.agent import _trim_to_token_budget
    monkeypatch.setattr("services.agent._TOKEN_BUDGET", 50)
    orphan_pair_assistant = {
        "role": "assistant",
        "content": [{"type": "tool_use", "id": "t1", "name": "x", "input": {}}],
    }
    orphan_pair_user = {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "z" * 600}],
    }
    msgs = [
        orphan_pair_assistant,
        orphan_pair_user,
        {"role": "assistant", "content": "small reply"},
        {"role": "user", "content": "recent question"},
    ]
    result = _trim_to_token_budget(msgs)
    assert orphan_pair_assistant not in result
    assert orphan_pair_user not in result  # orphan tool_result dropped with its tool_use
    assert result[-1] == {"role": "user", "content": "recent question"}


# ---------------------------------------------------------------------------
# Terminal-state feedback: run() must never return a silent empty string.
# ---------------------------------------------------------------------------


@patch("prompts.capabilities.notion.notion")
@patch("services.agent._client")
def test_iteration_cap_with_empty_final_response_explains_why(mock_client, mock_notion):
    """Exhausting MAX_ITERATIONS with no final text returns an explicit Korean
    message, never a silent empty string."""
    mock_notion.search.return_value = []
    tool_resp = _response("tool_use", [_tool_block("notion_search", {"query": "x"}, id_="tu")])
    empty_final = _response("end_turn", [])  # last iteration: tools dropped, content empty
    mock_client.messages.create.side_effect = [tool_resp] * (MAX_ITERATIONS - 1) + [empty_final]

    result = run(user_text="끝없는 요청", thread_ts="T_cap")

    assert result  # never empty — the user always gets feedback
    assert "단계 한도" in result
    assert mock_client.messages.create.call_count == MAX_ITERATIONS


@patch("prompts.capabilities.notion.notion")
@patch("services.agent._client")
def test_empty_response_without_cap_returns_retry_message(mock_client, mock_notion):
    """An empty final response that is NOT iteration-cap exhaustion returns a
    generic retry message rather than going silent."""
    mock_client.messages.create.side_effect = [
        _response("max_tokens", []),  # no text, no tool_use → break on iter 0
    ]

    result = run(user_text="요청", thread_ts="T_empty")

    assert result
    assert "다시 시도" in result
    assert mock_client.messages.create.call_count == 1


@patch("prompts.capabilities.notion.notion")
@patch("services.agent._client")
def test_normal_text_response_is_returned_verbatim(mock_client, mock_notion):
    """The terminal-state feedback must not interfere with a normal answer."""
    mock_client.messages.create.side_effect = [
        _response("end_turn", [_text_block("정상 응답입니다.")]),
    ]
    result = run(user_text="안녕", thread_ts="T_ok")
    assert result == "정상 응답입니다."


@patch("prompts.capabilities.notion.notion")
@patch("services.agent._client")
def test_poisoned_history_self_heals_on_next_run(mock_client, mock_notion):
    """An already-poisoned persisted history must not produce an invalid API call.

    Simulates the production/SQLite case where a poisoned history survives a
    restart — the load-time sanitizer must repair it before the messages reach
    the Anthropic API.
    """
    STORE.set_history("T_poison", [
        {"role": "user", "content": "이전 질문"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_old_orphan", "name": "notion_search", "input": {}}
        ]},
    ])
    mock_client.messages.create.side_effect = [
        _response("end_turn", [_text_block("이어서 진행합니다")]),
    ]

    result = run(user_text="계속해줘", thread_ts="T_poison")

    assert result == "이어서 진행합니다"

    # The messages sent to the API must pair the orphan tool_use with a tool_result.
    sent_messages = mock_client.messages.create.call_args_list[0].kwargs["messages"]
    for idx, m in enumerate(sent_messages):
        if m["role"] != "assistant" or not isinstance(m["content"], list):
            continue
        tu_ids = {
            (b.get("id") if isinstance(b, dict) else getattr(b, "id", None))
            for b in m["content"]
            if (b.get("type") if isinstance(b, dict) else getattr(b, "type", None)) == "tool_use"
        }
        if "toolu_old_orphan" in tu_ids:
            nxt = sent_messages[idx + 1]
            assert nxt["role"] == "user"
            assert isinstance(nxt["content"], list)
            assert {r["tool_use_id"] for r in nxt["content"]} >= {"toolu_old_orphan"}
            break
    else:
        pytest.fail("orphan tool_use not found in messages sent to the API")
