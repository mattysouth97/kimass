"""Tests for services.notion.read_page() and the block-to-markdown converter."""

from datetime import datetime, timezone
from unittest.mock import patch

from services.notion import read_page, _blocks_to_markdown, _freshness_note


def _page_object(last_edited_time: str = "2026-05-01T12:00:00.000Z"):
    return {
        "id": "abc123",
        "url": "https://notion.so/abc123",
        "last_edited_time": last_edited_time,
        "properties": {
            "title": {
                "type": "title",
                "title": [{"plain_text": "테스트 페이지"}],
            }
        },
    }


def _block(_type: str, text: str, _id: str = "blk", has_children: bool = False) -> dict:
    return {
        "id": _id,
        "type": _type,
        "has_children": has_children,
        _type: {
            "rich_text": [{"plain_text": text}],
        },
    }


def test_blocks_to_markdown_handles_supported_block_types():
    blocks = [
        _block("heading_1", "큰 제목"),
        _block("heading_2", "중간 제목"),
        _block("heading_3", "작은 제목"),
        _block("paragraph", "일반 문단."),
        _block("bulleted_list_item", "글머리 항목"),
        _block("numbered_list_item", "번호 항목"),
        _block("quote", "인용구"),
        {"id": "x", "type": "divider", "has_children": False, "divider": {}},
        _block("to_do", "할 일", has_children=False) | {"to_do": {"rich_text": [{"plain_text": "할 일"}], "checked": False}},
        _block("code", "print(1)", has_children=False) | {"code": {"rich_text": [{"plain_text": "print(1)"}], "language": "python"}},
    ]

    md = _blocks_to_markdown(blocks, fetch_children=lambda _id: [])

    assert "# 큰 제목" in md
    assert "## 중간 제목" in md
    assert "### 작은 제목" in md
    assert "일반 문단." in md
    assert "- 글머리 항목" in md
    assert "1. 번호 항목" in md
    assert "> 인용구" in md
    assert "---" in md
    assert "- [ ] 할 일" in md
    assert "```python" in md
    assert "print(1)" in md


def test_blocks_to_markdown_recurses_into_children():
    parent = _block("toggle", "토글", _id="parent", has_children=True)
    child = _block("paragraph", "토글 안의 내용", _id="child")

    def fetch_children(block_id):
        return [child] if block_id == "parent" else []

    md = _blocks_to_markdown([parent], fetch_children=fetch_children)
    assert "토글 안의 내용" in md


def test_blocks_to_markdown_unknown_type_marked_as_unsupported():
    blocks = [{"id": "x", "type": "embed", "has_children": False, "embed": {}}]
    md = _blocks_to_markdown(blocks, fetch_children=lambda _id: [])
    assert "[unsupported block: embed]" in md


def test_blocks_to_markdown_walks_into_column_list():
    """The bug that hid Notion column-layout content from the bot.

    Real Notion pages built with the two-column layout produce
    `column_list -> column -> paragraph` nesting. Before the fix, the unknown
    column_list block emitted a placeholder and skipped the children-recursion,
    so all paragraph text inside the columns was invisible.
    """
    column_list = {
        "id": "cl1",
        "type": "column_list",
        "has_children": True,
        "column_list": {},
    }
    col_left = {"id": "col-left", "type": "column", "has_children": True, "column": {}}
    col_right = {"id": "col-right", "type": "column", "has_children": True, "column": {}}
    left_content = _block("paragraph", "왼쪽 열의 본문 내용.", _id="p-left")
    right_content = _block("paragraph", "오른쪽 열의 본문 내용.", _id="p-right")

    tree = {
        "cl1": [col_left, col_right],
        "col-left": [left_content],
        "col-right": [right_content],
    }

    md = _blocks_to_markdown([column_list], fetch_children=lambda block_id: tree.get(block_id, []))

    assert "왼쪽 열의 본문 내용." in md
    assert "오른쪽 열의 본문 내용." in md
    # Container blocks must NOT emit their type as a placeholder marker.
    assert "[unsupported block: column_list]" not in md
    assert "[unsupported block: column]" not in md


def test_blocks_to_markdown_renders_table_rows():
    table = {"id": "tb1", "type": "table", "has_children": True, "table": {}}
    row1 = {
        "id": "r1",
        "type": "table_row",
        "has_children": False,
        "table_row": {
            "cells": [
                [{"plain_text": "항목"}],
                [{"plain_text": "값"}],
            ],
        },
    }
    row2 = {
        "id": "r2",
        "type": "table_row",
        "has_children": False,
        "table_row": {
            "cells": [
                [{"plain_text": "예산"}],
                [{"plain_text": "2조3,657억원"}],
            ],
        },
    }

    md = _blocks_to_markdown(
        [table],
        fetch_children=lambda block_id: [row1, row2] if block_id == "tb1" else [],
    )

    assert "| 항목 | 값 |" in md
    assert "| 예산 | 2조3,657억원 |" in md


def test_blocks_to_markdown_recurses_into_unknown_block_with_children():
    """General safety net: any future Notion block type we don't recognize
    should still get its children rendered. The placeholder is emitted at the
    parent level so debugging is possible, but the inner text is preserved."""
    unknown_parent = {
        "id": "u1",
        "type": "future_widget_2030",
        "has_children": True,
        "future_widget_2030": {},
    }
    inner = _block("paragraph", "안에 들어있는 텍스트입니다.", _id="inner")

    md = _blocks_to_markdown(
        [unknown_parent],
        fetch_children=lambda block_id: [inner] if block_id == "u1" else [],
    )

    assert "[unsupported block: future_widget_2030]" in md
    assert "안에 들어있는 텍스트입니다." in md


@patch("services.notion._client")
def test_read_page_returns_full_metadata(mock_client):
    mock_client.pages.retrieve.return_value = _page_object()
    mock_client.blocks.children.list.return_value = {
        "results": [_block("paragraph", "본문 한 줄.")],
        "has_more": False,
    }

    result = read_page("abc123")

    assert result["title"] == "테스트 페이지"
    assert result["url"] == "https://notion.so/abc123"
    assert "본문 한 줄." in result["markdown"]
    assert result["last_edited_time"] == "2026-05-01T12:00:00.000Z"
    # freshness_note depends on wall-clock vs. the fixture's edit time; we just
    # confirm the key is present here — exact behavior is unit-tested below.
    assert "freshness_note" in result


@patch("services.notion._client")
def test_read_page_surfaces_freshness_warning_for_old_page(mock_client):
    # 2 years old → should trigger the warning regardless of when tests run
    mock_client.pages.retrieve.return_value = _page_object(
        last_edited_time="2024-01-15T08:00:00.000Z"
    )
    mock_client.blocks.children.list.return_value = {"results": [], "has_more": False}

    result = read_page("abc123")

    assert result["freshness_note"]
    assert "오래" in result["freshness_note"]
    assert "개월" in result["freshness_note"]


def test_freshness_note_empty_for_recent_page():
    now = datetime(2026, 5, 11, tzinfo=timezone.utc)
    # 2 months ago — well within the 6-month threshold
    assert _freshness_note("2026-03-11T00:00:00.000Z", now=now) == ""


def test_freshness_note_warns_at_stale_threshold():
    now = datetime(2026, 5, 11, tzinfo=timezone.utc)
    # 8 months ago — past the threshold
    note = _freshness_note("2025-09-11T00:00:00.000Z", now=now)
    assert note != ""
    assert "8개월" in note
    assert "오래" in note


def test_freshness_note_handles_missing_timestamp():
    assert _freshness_note("", now=datetime(2026, 5, 11, tzinfo=timezone.utc)) == ""


def test_freshness_note_handles_malformed_timestamp():
    # Bad input shouldn't crash; just returns empty so the bot keeps working.
    assert _freshness_note("not-a-date", now=datetime(2026, 5, 11, tzinfo=timezone.utc)) == ""
