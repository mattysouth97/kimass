"""Tests for services.notion.read_page() and the block-to-markdown converter."""

from unittest.mock import patch

from services.notion import read_page, _blocks_to_markdown


def _page_object():
    return {
        "id": "abc123",
        "url": "https://notion.so/abc123",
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
def test_read_page_returns_title_url_markdown(mock_client):
    mock_client.pages.retrieve.return_value = _page_object()
    mock_client.blocks.children.list.return_value = {
        "results": [_block("paragraph", "본문 한 줄.")],
        "has_more": False,
    }

    result = read_page("abc123")

    assert result["title"] == "테스트 페이지"
    assert result["url"] == "https://notion.so/abc123"
    assert "본문 한 줄." in result["markdown"]
