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
