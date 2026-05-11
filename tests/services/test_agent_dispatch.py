"""Tests for services.agent._execute_tool — dispatching tool_use blocks
to the right services.notion function."""

from unittest.mock import patch, MagicMock

from services.agent import _execute_tool


def _tool_use(name: str, input_: dict, id_: str = "tu_1"):
    block = MagicMock()
    block.type = "tool_use"
    block.name = name
    block.input = input_
    block.id = id_
    return block


@patch("services.agent.notion")
def test_dispatch_search(mock_notion):
    mock_notion.search.return_value = [{"id": "x", "title": "T", "url": "u", "last_edited_time": ""}]

    result = _execute_tool(_tool_use("notion_search", {"query": "EMS", "page_size": 5}))

    mock_notion.search.assert_called_once_with(query="EMS", page_size=5)
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "tu_1"
    assert "T" in result["content"]


@patch("services.agent.notion")
def test_dispatch_read(mock_notion):
    mock_notion.read_page.return_value = {"title": "T", "url": "u", "markdown": "body"}

    result = _execute_tool(_tool_use("notion_read_page", {"page_id": "p1"}))

    mock_notion.read_page.assert_called_once_with(page_id="p1")
    assert "body" in result["content"]


@patch("services.agent.notion")
def test_dispatch_create(mock_notion):
    mock_notion.create_page.return_value = {"id": "new", "url": "https://..."}

    result = _execute_tool(_tool_use(
        "notion_create_page",
        {"parent_page_id": "parent", "title": "회의록", "markdown_body": "# Agenda"},
    ))

    mock_notion.create_page.assert_called_once_with(
        parent_page_id="parent", title="회의록", markdown_body="# Agenda"
    )
    assert "new" in result["content"]


@patch("services.agent.notion")
def test_dispatch_append(mock_notion):
    mock_notion.append_blocks.return_value = {"appended_block_count": 3}

    result = _execute_tool(_tool_use(
        "notion_append_blocks",
        {"page_id": "p", "markdown_body": "note"},
    ))

    mock_notion.append_blocks.assert_called_once_with(page_id="p", markdown_body="note")
    assert "3" in result["content"]


@patch("services.agent.notion")
def test_dispatch_unknown_tool_returns_error(mock_notion):
    result = _execute_tool(_tool_use("notion_delete_page", {}))

    assert result["type"] == "tool_result"
    assert result.get("is_error") is True
    assert "unknown tool" in result["content"].lower()


@patch("services.agent.notion")
def test_dispatch_tool_exception_returns_error_result(mock_notion):
    mock_notion.search.side_effect = RuntimeError("API down")

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}))

    assert result.get("is_error") is True
    assert "API down" in result["content"]
