"""Unit tests for the schema-agnostic notion extensions:
query_database (generic data source query) and update_page_properties
(generic property update with schema discovery)."""

from unittest.mock import MagicMock, patch

import pytest


def _mock_query_response(items, has_more=False, cursor=None):
    return {"results": items, "has_more": has_more, "next_cursor": cursor}


# ---------- query_database ----------

@patch("services.notion._client")
def test_query_database_returns_generic_rows(mock_client):
    mock_client.data_sources.retrieve.return_value = {"id": "ds-1"}  # resolves directly
    mock_client.data_sources.query.return_value = _mock_query_response([
        {
            "id": "page-1",
            "url": "https://notion.so/page-1",
            "last_edited_time": "2026-05-13T00:00:00Z",
            "properties": {
                "이름":         {"type": "title",     "title": [{"plain_text": "테스트 항목"}]},
                "상태":         {"type": "status",    "status": {"name": "진행 중"}},
                "우선순위":     {"type": "select",    "select": {"name": "P0"}},
                "마감일":       {"type": "date",      "date": {"start": "2026-06-01"}},
            },
        },
    ])

    from services.notion import query_database
    rows = query_database(data_source_id="ds-1")

    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == "page-1"
    assert r["url"] == "https://notion.so/page-1"
    assert r["title"] == "테스트 항목"
    assert r["properties"]["상태"] == "진행 중"
    assert r["properties"]["우선순위"] == "P0"
    assert r["properties"]["마감일"] == "2026-06-01"


@patch("services.notion._client")
def test_query_database_falls_back_to_database_id(mock_client):
    """If data_sources.retrieve fails, treat the id as a database_id and look up its first data source."""
    mock_client.data_sources.retrieve.side_effect = [Exception("not a data source")]
    mock_client.databases.retrieve.return_value = {
        "data_sources": [{"id": "discovered-ds-id", "name": "Test"}],
    }
    mock_client.data_sources.query.return_value = _mock_query_response([])

    from services.notion import query_database
    out = query_database(data_source_id="db-id-not-ds")

    assert out == []
    mock_client.databases.retrieve.assert_called_with(database_id="db-id-not-ds")


@patch("services.notion._client")
def test_query_database_paginates(mock_client):
    mock_client.data_sources.retrieve.return_value = {"id": "ds-1"}
    mock_client.data_sources.query.side_effect = [
        _mock_query_response([{"id": "p1", "url": "", "properties": {}}], has_more=True, cursor="c1"),
        _mock_query_response([{"id": "p2", "url": "", "properties": {}}]),
    ]
    from services.notion import query_database
    rows = query_database(data_source_id="ds-1")
    assert [r["id"] for r in rows] == ["p1", "p2"]


# ---------- update_page_properties ----------

@patch("services.notion._client")
def test_update_page_properties_uses_schema_to_build_payload(mock_client):
    # page parent points to a data source
    mock_client.pages.retrieve.return_value = {
        "parent": {"type": "data_source_id", "data_source_id": "ds-1"},
    }
    mock_client.data_sources.retrieve.return_value = {
        "properties": {
            "상태":     {"type": "status"},
            "우선순위": {"type": "select"},
            "마감":     {"type": "date"},
            "이름":     {"type": "title"},
        },
    }
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_page_properties
    result = update_page_properties(
        page_id="page-1",
        props={
            "상태": "진행 중",
            "우선순위": "P0",
            "마감": "2026-06-01",
            "이름": "새 제목",
        },
    )

    assert set(result["updated"]) == {"상태", "우선순위", "마감", "이름"}
    assert result["skipped"] == []

    mock_client.pages.update.assert_called_once()
    sent = mock_client.pages.update.call_args.kwargs["properties"]
    assert sent["상태"] == {"status": {"name": "진행 중"}}
    assert sent["우선순위"] == {"select": {"name": "P0"}}
    assert sent["마감"] == {"date": {"start": "2026-06-01"}}
    assert sent["이름"] == {"title": [{"type": "text", "text": {"content": "새 제목"}}]}


@patch("services.notion._client")
def test_update_page_properties_silently_skips_unknown_properties(mock_client):
    mock_client.pages.retrieve.return_value = {
        "parent": {"type": "data_source_id", "data_source_id": "ds-1"},
    }
    mock_client.data_sources.retrieve.return_value = {
        "properties": {"상태": {"type": "status"}},
    }
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_page_properties
    result = update_page_properties(
        page_id="page-1",
        props={"상태": "진행 중", "없는속성": "값"},
    )

    assert result["updated"] == ["상태"]
    assert result["skipped"] == [{"name": "없는속성", "reason": "존재하지 않는 속성"}]


@patch("services.notion._client")
def test_update_page_properties_records_type_mismatch_in_skipped(mock_client):
    mock_client.pages.retrieve.return_value = {
        "parent": {"type": "data_source_id", "data_source_id": "ds-1"},
    }
    mock_client.data_sources.retrieve.return_value = {
        "properties": {"개수": {"type": "number"}},
    }
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_page_properties
    result = update_page_properties(
        page_id="page-1",
        props={"개수": "not a number"},
    )

    assert result["updated"] == []
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["name"] == "개수"
    assert "숫자" in result["skipped"][0]["reason"]
