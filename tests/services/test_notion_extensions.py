"""Unit tests for the KB-capture extensions to services/notion.py."""

from unittest.mock import MagicMock, patch

import pytest


def _mock_query_response(items):
    """Build a Notion `databases.query` response shape from item dicts."""
    return {"results": items, "has_more": False, "next_cursor": None}


@patch("services.notion._client")
def test_db_query_projects_returns_normalized_records(mock_client):
    mock_client.databases.query.return_value = _mock_query_response([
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
    mock_client.databases.query.return_value = _mock_query_response([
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
    mock_client.databases.query.side_effect = [
        {"results": [{"id": "p1", "url": "", "properties": {}}], "has_more": True, "next_cursor": "cur1"},
        {"results": [{"id": "p2", "url": "", "properties": {}}], "has_more": False, "next_cursor": None},
    ]

    from services.notion import db_query_projects
    out = db_query_projects(filter={})
    assert [r["id"] for r in out] == ["p1", "p2"]
