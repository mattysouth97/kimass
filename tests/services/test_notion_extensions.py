"""Unit tests for the KB-capture extensions to services/notion.py."""

from unittest.mock import MagicMock, patch

import pytest


def _mock_query_response(items):
    """Build a Notion `databases.query` response shape from item dicts."""
    return {"results": items, "has_more": False, "next_cursor": None}


@patch("services.notion._client")
def test_db_query_projects_returns_normalized_records(mock_client):
    mock_client.databases.retrieve.return_value = {
        "data_sources": [{"id": "test-ds-id", "name": "프로젝트"}],
    }
    mock_client.data_sources.query.return_value = _mock_query_response([
        {
            "id": "page-1",
            "url": "https://notion.so/page-1",
            "properties": {
                "제목":             {"type": "title",     "title": [{"plain_text": "프로젝트 Lucia"}]},
                "단계":             {"type": "select",    "select": {"name": "🟢 진행 중"}},
                "진행상황":         {"type": "select",    "select": {"name": "🟢 정상"}},
                "담당자":           {"type": "people",    "people": [{"id": "U001", "name": "김민수"}]},
                "마지막 업데이트": {"type": "date",      "date": {"start": "2026-05-10"}},
            },
        },
    ])

    from services.notion import db_query_projects

    out = db_query_projects(filter={"property": "단계", "select": {"equals": "🟢 진행 중"}})

    assert len(out) == 1
    rec = out[0]
    assert rec["id"] == "page-1"
    assert rec["제목"] == "프로젝트 Lucia"
    assert rec["단계"] == "🟢 진행 중"
    assert rec["진행상황"] == "🟢 정상"
    assert rec["담당자"] == {"id": "U001", "name": "김민수"}
    assert rec["마지막 업데이트"] == "2026-05-10"
    assert rec["url"] == "https://notion.so/page-1"


@patch("services.notion._client")
def test_db_query_projects_handles_missing_properties(mock_client):
    """A row with no 담당자 or no 마지막 업데이트 must not crash."""
    mock_client.databases.retrieve.return_value = {
        "data_sources": [{"id": "test-ds-id", "name": "프로젝트"}],
    }
    mock_client.data_sources.query.return_value = _mock_query_response([
        {
            "id": "page-2",
            "url": "https://notion.so/page-2",
            "properties": {
                "제목":   {"type": "title",  "title": [{"plain_text": "프로젝트 X"}]},
                "단계":   {"type": "select", "select": None},
                "담당자": {"type": "people", "people": []},
            },
        },
    ])

    from services.notion import db_query_projects
    out = db_query_projects(filter={})

    assert out[0]["담당자"] is None
    assert out[0]["단계"] == ""
    assert out[0].get("마지막 업데이트", "") == ""


@patch("services.notion._client")
def test_db_query_projects_paginates(mock_client):
    """Two-page response is drained into a single list."""
    mock_client.databases.retrieve.return_value = {
        "data_sources": [{"id": "test-ds-id", "name": "프로젝트"}],
    }
    mock_client.data_sources.query.side_effect = [
        {"results": [{"id": "p1", "url": "", "properties": {}}], "has_more": True, "next_cursor": "cur1"},
        {"results": [{"id": "p2", "url": "", "properties": {}}], "has_more": False, "next_cursor": None},
    ]

    from services.notion import db_query_projects
    out = db_query_projects(filter={})
    assert [r["id"] for r in out] == ["p1", "p2"]


@patch("services.notion._client")
def test_update_project_properties_writes_typed_values(mock_client):
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_project_properties

    result = update_project_properties(
        page_id="page-1",
        props={
            "단계": "🟢 진행 중",
            "진행상황": "🟡 지연",
            "마지막 업데이트": "2026-05-13",
        },
    )

    mock_client.pages.update.assert_called_once()
    kwargs = mock_client.pages.update.call_args.kwargs
    assert kwargs["page_id"] == "page-1"
    sent_props = kwargs["properties"]
    assert sent_props["단계"] == {"select": {"name": "🟢 진행 중"}}
    assert sent_props["진행상황"] == {"select": {"name": "🟡 지연"}}
    assert sent_props["마지막 업데이트"] == {"date": {"start": "2026-05-13"}}
    assert result["updated_props"] == ["단계", "진행상황", "마지막 업데이트"]


@patch("services.notion._client")
def test_update_project_properties_handles_people_and_relation(mock_client):
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_project_properties
    update_project_properties(
        page_id="page-1",
        props={
            "기여자": ["U001", "U002"],
            "의존 프로젝트": ["page-a", "page-b"],
        },
    )

    kwargs = mock_client.pages.update.call_args.kwargs
    sent = kwargs["properties"]
    assert sent["기여자"] == {"people": [{"id": "U001"}, {"id": "U002"}]}
    assert sent["의존 프로젝트"] == {"relation": [{"id": "page-a"}, {"id": "page-b"}]}


def test_update_project_properties_rejects_unknown_property():
    from services.notion import update_project_properties

    with pytest.raises(ValueError, match="허용되지 않는 속성"):
        update_project_properties(page_id="page-1", props={"제목": "새 제목"})


def test_update_project_properties_rejects_string_where_list_expected():
    """A caller passing a string instead of a list for 기여자 must error loudly,
    not silently iterate characters."""
    from services.notion import update_project_properties

    with pytest.raises(TypeError, match="리스트여야 합니다"):
        update_project_properties(page_id="page-1", props={"기여자": "U001"})


def _heading_block(text: str, level: int = 2, block_id: str = "h-1"):
    return {
        "id": block_id,
        "type": f"heading_{level}",
        f"heading_{level}": {"rich_text": [{"plain_text": text}]},
    }


def _paragraph_block(text: str, block_id: str = "p-1"):
    return {
        "id": block_id,
        "type": "paragraph",
        "paragraph": {"rich_text": [{"plain_text": text}]},
    }


@patch("services.notion._client")
def test_append_to_section_finds_heading_and_appends_after_last_child(mock_client):
    """Page body:
        ## 📥 이번 주 받은 업데이트   ← target
        existing entry
        ## 📝 업데이트 로그            ← stop here
        log entry
    """
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📥 이번 주 받은 업데이트", block_id="h-rcv"),
            _paragraph_block("existing entry",          block_id="p-rcv-1"),
            _heading_block("📝 업데이트 로그",            block_id="h-log"),
            _paragraph_block("log entry",                block_id="p-log-1"),
        ],
        "has_more": False,
    }
    mock_client.blocks.children.append.return_value = {"results": [{"id": "p-new"}]}

    from services.notion import append_to_section

    out = append_to_section(
        page_id="page-1",
        heading_text="📥 이번 주 받은 업데이트",
        markdown=">>> [@u, 5/14] new submission",
    )

    assert out["appended_block_count"] == 1
    append_kwargs = mock_client.blocks.children.append.call_args.kwargs
    assert append_kwargs["block_id"] == "page-1"
    assert append_kwargs.get("after") == "p-rcv-1"


@patch("services.notion._client")
def test_append_to_section_raises_when_heading_missing(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [_heading_block("다른 제목")],
        "has_more": False,
    }

    from services.notion import append_to_section
    with pytest.raises(RuntimeError, match="섹션을 찾지 못했습니다"):
        append_to_section(page_id="page-1", heading_text="📥 이번 주 받은 업데이트", markdown="x")


@patch("services.notion._client")
def test_clear_section_deletes_all_children_until_next_heading(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📥 이번 주 받은 업데이트", block_id="h-rcv"),
            _paragraph_block("entry 1", block_id="p-1"),
            _paragraph_block("entry 2", block_id="p-2"),
            _heading_block("📝 업데이트 로그",   block_id="h-log"),
            _paragraph_block("log",  block_id="p-log"),
        ],
        "has_more": False,
    }

    from services.notion import clear_section
    out = clear_section(page_id="page-1", heading_text="📥 이번 주 받은 업데이트")

    assert out["cleared_block_count"] == 2
    assert any("entry 1" in s for s in out["snapshot"])
    assert any("entry 2" in s for s in out["snapshot"])
    delete_calls = [c.kwargs["block_id"] for c in mock_client.blocks.delete.call_args_list]
    assert delete_calls == ["p-1", "p-2"]


@patch("services.notion._client")
def test_replace_body_section_clears_then_appends(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📋 현황 요약", block_id="h-summary"),
            _paragraph_block("old text",     block_id="p-old"),
            _heading_block("📝 업데이트 로그", block_id="h-log"),
        ],
        "has_more": False,
    }
    mock_client.blocks.children.append.return_value = {"results": [{"id": "p-new"}]}

    from services.notion import replace_body_section

    out = replace_body_section(
        page_id="page-1",
        heading_text="📋 현황 요약",
        new_markdown="새로운 현황 요약 본문",
    )

    assert out["replaced_block_count"] == 1
    assert "old text" in out["snapshot"][0]
    mock_client.blocks.delete.assert_called_once_with(block_id="p-old")
    mock_client.blocks.children.append.assert_called_once()
