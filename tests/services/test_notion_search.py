"""Tests for services.notion.search()."""

from unittest.mock import patch, MagicMock

from services.notion import search


def _fake_notion_search_response():
    return {
        "results": [
            {
                "object": "page",
                "id": "abc123",
                "url": "https://notion.so/abc123",
                "last_edited_time": "2026-05-10T12:00:00.000Z",
                "properties": {
                    "title": {
                        "type": "title",
                        "title": [{"plain_text": "EMS 도입 로드맵"}],
                    }
                },
            },
            {
                "object": "page",
                "id": "def456",
                "url": "https://notion.so/def456",
                "last_edited_time": "2026-05-09T10:00:00.000Z",
                "properties": {
                    "Name": {
                        "type": "title",
                        "title": [{"plain_text": "BEMS 데모 미팅"}],
                    }
                },
            },
        ]
    }


@patch("services.notion._client")
def test_search_returns_normalized_results(mock_client):
    mock_client.search.return_value = _fake_notion_search_response()

    result = search(query="EMS")

    assert len(result) == 2
    assert result[0] == {
        "id": "abc123",
        "title": "EMS 도입 로드맵",
        "url": "https://notion.so/abc123",
        "last_edited_time": "2026-05-10T12:00:00.000Z",
    }
    assert result[1]["title"] == "BEMS 데모 미팅"


@patch("services.notion._client")
def test_search_passes_query_and_page_size(mock_client):
    mock_client.search.return_value = {"results": []}

    search(query="hello", page_size=5)

    mock_client.search.assert_called_once_with(query="hello", page_size=5)


@patch("services.notion._client")
def test_search_clamps_page_size_to_max_20(mock_client):
    mock_client.search.return_value = {"results": []}

    search(query="hello", page_size=999)

    args, kwargs = mock_client.search.call_args
    assert kwargs["page_size"] == 20
