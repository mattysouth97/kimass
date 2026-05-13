"""Tests for services.notion.archive_page."""

from unittest.mock import patch, MagicMock

from services import notion


@patch("services.notion._client")
def test_archive_page_calls_pages_update_with_archived_true(mock_client):
    mock_client.pages.update.return_value = {
        "id": "abc-123",
        "archived": True,
        "url": "https://notion.so/abc-123",
    }

    result = notion.archive_page(page_id="abc-123")

    mock_client.pages.update.assert_called_once_with(page_id="abc-123", archived=True)
    assert result["id"] == "abc-123"
    assert result["archived"] is True
    assert result["url"] == "https://notion.so/abc-123"


@patch("services.notion._client")
def test_archive_page_handles_missing_url_in_response(mock_client):
    """Notion sometimes omits url for already-archived pages."""
    mock_client.pages.update.return_value = {"id": "abc-123", "archived": True}

    result = notion.archive_page(page_id="abc-123")

    assert result["url"] == ""


@patch("services.notion._client")
def test_archive_page_propagates_notion_api_errors(mock_client):
    mock_client.pages.update.side_effect = RuntimeError("notion API error")

    import pytest
    with pytest.raises(RuntimeError, match="notion API error"):
        notion.archive_page(page_id="abc-123")
