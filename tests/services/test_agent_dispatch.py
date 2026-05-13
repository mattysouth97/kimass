"""Tests for services.agent._execute_tool — dispatching tool_use blocks
to the right services.notion function."""

from unittest.mock import patch, MagicMock

import pytest

from services.agent import _execute_tool, _build_dispatch
from services.run_budget import RunBudget
from services.run_context import RunContext


def _tool_use(name: str, input_: dict, id_: str = "tu_1"):
    block = MagicMock()
    block.type = "tool_use"
    block.name = name
    block.input = input_
    block.id = id_
    return block


def _make_dispatch(**overrides):
    """Build a minimal dispatch dict for pure-tool tests."""
    ctx = RunContext(
        thread_ts="T1",
        channel_id=None,
        slack_client=None,
        budget=RunBudget(),
    )
    d = _build_dispatch(ctx)
    d.update(overrides)
    return d


@patch("services.agent.notion")
def test_dispatch_search(mock_notion):
    mock_notion.search.return_value = [{"id": "x", "title": "T", "url": "u", "last_edited_time": ""}]
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_search", {"query": "EMS", "page_size": 5}), dispatch)

    mock_notion.search.assert_called_once_with(query="EMS", page_size=5)
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "tu_1"
    assert "T" in result["content"]


@patch("services.agent.notion")
def test_dispatch_read(mock_notion):
    mock_notion.read_page.return_value = {"title": "T", "url": "u", "markdown": "body"}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_read_page", {"page_id": "p1"}), dispatch)

    mock_notion.read_page.assert_called_once_with(page_id="p1")
    assert "body" in result["content"]


@patch("services.agent.notion")
def test_dispatch_create(mock_notion):
    mock_notion.create_page.return_value = {"id": "new", "url": "https://..."}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use(
        "notion_create_page",
        {"parent_page_id": "parent", "title": "회의록", "markdown_body": "# Agenda"},
    ), dispatch)

    mock_notion.create_page.assert_called_once_with(
        parent_page_id="parent", title="회의록", markdown_body="# Agenda"
    )
    assert "new" in result["content"]


@patch("services.agent.notion")
def test_dispatch_append(mock_notion):
    mock_notion.append_blocks.return_value = {"appended_block_count": 3}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use(
        "notion_append_blocks",
        {"page_id": "p", "markdown_body": "note"},
    ), dispatch)

    mock_notion.append_blocks.assert_called_once_with(page_id="p", markdown_body="note")
    assert "3" in result["content"]


@patch("services.agent.notion")
def test_dispatch_unknown_tool_returns_error(mock_notion):
    dispatch = _make_dispatch()
    result = _execute_tool(_tool_use("notion_delete_page", {}), dispatch)

    assert result["type"] == "tool_result"
    assert result.get("is_error") is True
    assert "unknown tool" in result["content"].lower()


@patch("services.agent.notion")
def test_dispatch_tool_exception_returns_error_result(mock_notion):
    mock_notion.search.side_effect = RuntimeError("API down")
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}), dispatch)

    assert result.get("is_error") is True
    assert "API down" in result["content"]


# ---------------------------------------------------------------------------
# _sanitize_tool_error (Blocker F)
# ---------------------------------------------------------------------------

def test_sanitize_tool_error_redacts_url():
    """URLs in exception messages must be replaced with [url-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("request failed: https://api.notion.com/v1/pages?token=abc123")
    result = _sanitize_tool_error("notion_search", exc)

    assert "[url-redacted]" in result
    assert "https://" not in result
    assert result.startswith("Tool notion_search failed:")


def test_sanitize_tool_error_redacts_slack_token():
    """Slack bot tokens must be replaced with [token-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("auth error with xoxb-123456-abcdef-GHIJKL")
    result = _sanitize_tool_error("slack_search_history", exc)

    assert "[token-redacted]" in result
    assert "xoxb-" not in result


def test_sanitize_tool_error_redacts_anthropic_token():
    """Anthropic sk-ant- tokens must be replaced with [token-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("invalid key sk-ant-api03-XXXXX")
    result = _sanitize_tool_error("compose_hwpx_draft", exc)

    assert "[token-redacted]" in result
    assert "sk-ant-" not in result


def test_sanitize_tool_error_preserves_plain_message():
    """Messages without URLs or tokens are returned unchanged (minus prefix)."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("파이프라인 예산 초과")
    result = _sanitize_tool_error("compose_hwpx_draft", exc)

    assert result == "Tool compose_hwpx_draft failed: 파이프라인 예산 초과"


def test_dispatch_tool_error_sanitized_in_response():
    """_execute_tool must use _sanitize_tool_error, not bare str(e)."""
    from services.agent import _execute_tool, _build_dispatch
    from services.run_budget import RunBudget

    ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())
    dispatch = _build_dispatch(ctx)
    # Inject a handler that raises with a token in the message
    dispatch["notion_search"] = lambda inp: (_ for _ in ()).throw(
        RuntimeError("failed: xoxb-secret-token-abc GET https://api.notion.com/pages")
    )

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}), dispatch)

    assert result.get("is_error") is True
    assert "xoxb-" not in result["content"]
    assert "https://" not in result["content"]
    assert "[token-redacted]" in result["content"] or "[url-redacted]" in result["content"]


def test_run_context_is_frozen():
    """RunContext must be immutable — mutation raises FrozenInstanceError."""
    import dataclasses
    ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.channel_id = "C2"  # type: ignore[misc]


def test_select_model_defaults_to_sonnet(monkeypatch):
    """Without the writer-mode flag, _select_model returns the Sonnet default."""
    from services.agent import _select_model, MODEL
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    assert _select_model() == MODEL == "claude-sonnet-4-5"


def test_select_model_uses_opus_in_writer_mode(monkeypatch):
    """With KIMBISEO_ENABLE_RFP_WRITER_MODE=1, _select_model returns Opus 4.7."""
    from services.agent import _select_model, MODEL_RFP_WRITER
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    assert _select_model() == MODEL_RFP_WRITER == "claude-opus-4-7"


def test_select_model_autonomous_rfp_mode_still_sonnet(monkeypatch):
    """Autonomous RFP mode keeps Sonnet — only Writer mode upgrades to Opus."""
    from services.agent import _select_model, MODEL
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    assert _select_model() == MODEL == "claude-sonnet-4-5"


def test_run_uses_planning_profile_for_planning_intent(monkeypatch):
    """run() with a planning-intent message should select the planning profile."""
    from unittest.mock import MagicMock, patch
    from services import agent as agent_mod

    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        resp = MagicMock()
        resp.content = [MagicMock(type="text", text="ok")]
        resp.stop_reason = "end_turn"
        return resp

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = fake_create
        agent_mod.run(user_text="EMS 제안서 작성해줘", thread_ts="T1")

    assert len(captured["tools"]) >= 8
    tool_names = {t["name"] for t in captured["tools"]}
    assert "notion_search" in tool_names
    assert "g2b_search_bids" in tool_names


def test_run_uses_design_profile_for_design_intent(monkeypatch):
    """run() with a design-intent message should select the design profile."""
    from unittest.mock import MagicMock, patch
    from services import agent as agent_mod

    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        resp = MagicMock()
        resp.content = [MagicMock(type="text", text="ok")]
        resp.stop_reason = "end_turn"
        return resp

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = fake_create
        agent_mod.run(user_text="Figma 시안 검토 부탁", thread_ts="T2")

    tool_names = {t["name"] for t in captured["tools"]}
    assert tool_names == {"ask_user_question", "web_search", "web_fetch"}
    assert "디자인" in captured["system"]


@patch("services.agent.notion")
def test_dispatch_archive_page(mock_notion):
    mock_notion.archive_page.return_value = {"id": "abc-123", "archived": True, "url": "u"}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_archive_page", {"page_id": "abc-123"}), dispatch)

    mock_notion.archive_page.assert_called_once_with(page_id="abc-123")
    assert result["type"] == "tool_result"
    assert "archived" in result["content"]


@patch("services.agent.web_fetch")
def test_dispatch_web_fetch(mock_web_fetch):
    mock_web_fetch.fetch.return_value = {
        "url": "https://example.com",
        "status": 200,
        "content_type": "text/html",
        "title": "Example",
        "text": "Hello world",
        "truncated": False,
    }
    dispatch = _make_dispatch()

    result = _execute_tool(
        _tool_use("web_fetch", {"url": "https://example.com"}),
        dispatch,
    )

    mock_web_fetch.fetch.assert_called_once_with(url="https://example.com")
    assert result["type"] == "tool_result"
    assert "Hello world" in result["content"]


@patch("services.agent.manus")
def test_dispatch_delegate_to_manus(mock_manus):
    mock_manus.delegate_task.return_value = {
        "manus_task_id": "t1",
        "status_url": "https://manus.im/t1",
        "estimated_completion": "2026-05-13T18:00",
    }
    dispatch = _make_dispatch()

    result = _execute_tool(
        _tool_use("delegate_to_manus", {"task_type": "competitor_research", "prompt": "EMS 경쟁사 5곳"}),
        dispatch,
    )

    mock_manus.delegate_task.assert_called_once_with(
        task_type="competitor_research", prompt="EMS 경쟁사 5곳"
    )
    assert result["type"] == "tool_result"
    assert "t1" in result["content"]
