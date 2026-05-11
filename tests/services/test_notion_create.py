"""Tests for services.notion.create_page() and markdown→blocks conversion."""

from unittest.mock import patch

from services.notion import create_page, _markdown_to_blocks


def test_markdown_to_blocks_paragraph():
    blocks = _markdown_to_blocks("Hello world.")
    assert len(blocks) == 1
    assert blocks[0]["type"] == "paragraph"
    assert blocks[0]["paragraph"]["rich_text"][0]["text"]["content"] == "Hello world."


def test_markdown_to_blocks_headings():
    blocks = _markdown_to_blocks("# H1\n## H2\n### H3")
    assert [b["type"] for b in blocks] == ["heading_1", "heading_2", "heading_3"]


def test_markdown_to_blocks_bulleted_list():
    blocks = _markdown_to_blocks("- one\n- two")
    assert [b["type"] for b in blocks] == ["bulleted_list_item", "bulleted_list_item"]
    assert blocks[1]["bulleted_list_item"]["rich_text"][0]["text"]["content"] == "two"


def test_markdown_to_blocks_skips_blank_lines():
    blocks = _markdown_to_blocks("para1\n\npara2")
    assert len(blocks) == 2


def test_markdown_to_blocks_empty_string_returns_no_blocks():
    assert _markdown_to_blocks("") == []


@patch("services.notion._client")
def test_create_page_passes_parent_title_and_body(mock_client):
    mock_client.pages.create.return_value = {
        "id": "newpage-id",
        "url": "https://notion.so/newpage-id",
    }

    result = create_page(
        parent_page_id="parent-id",
        title="회의록 2026-05-11",
        markdown_body="# 안건\n- 발표",
    )

    assert result == {"id": "newpage-id", "url": "https://notion.so/newpage-id"}
    mock_client.pages.create.assert_called_once()
    kwargs = mock_client.pages.create.call_args.kwargs
    assert kwargs["parent"] == {"type": "page_id", "page_id": "parent-id"}
    assert kwargs["properties"]["title"]["title"][0]["text"]["content"] == "회의록 2026-05-11"
    assert len(kwargs["children"]) == 2  # heading_1 + bulleted_list_item


@patch("services.notion._client")
def test_create_page_with_empty_body_creates_no_children(mock_client):
    mock_client.pages.create.return_value = {"id": "x", "url": "https://notion.so/x"}

    create_page(parent_page_id="p", title="빈 페이지", markdown_body="")

    kwargs = mock_client.pages.create.call_args.kwargs
    assert kwargs.get("children", []) == []
