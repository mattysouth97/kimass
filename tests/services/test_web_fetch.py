"""Tests for services.web_fetch."""

import pytest
from unittest.mock import MagicMock, patch
import requests


def test_fetch_rejects_non_http_scheme():
    from services.web_fetch import fetch
    with pytest.raises(ValueError, match="http://"):
        fetch("ftp://example.com")


def test_fetch_happy_path_html():
    from services.web_fetch import fetch

    html = b"<html><head><title>Test Page</title></head><body><p>Hello world</p></body></html>"

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(html))}
    mock_resp.raise_for_status = MagicMock()
    mock_resp.iter_content.return_value = [html]
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    with patch("requests.get", return_value=mock_resp):
        result = fetch("https://example.com")

    assert result["status"] == 200
    assert result["title"] == "Test Page"
    assert "<" not in result["text"]  # HTML tags stripped
    assert "Hello world" in result["text"]
    assert result["truncated"] is False
    assert result["url"] == "https://example.com"


def test_fetch_size_cap_via_content_length():
    from services.web_fetch import fetch

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {
        "Content-Type": "text/html",
        "Content-Length": str(6 * 1024 * 1024),  # 6 MB > 5 MB cap
    }
    mock_resp.raise_for_status = MagicMock()
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    with patch("requests.get", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="너무 큽니다"):
            fetch("https://example.com/bigfile")


def test_fetch_url_redacted_in_error():
    from services.web_fetch import fetch

    url = "https://secret.example.com/private/page"

    mock_resp = MagicMock()
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    exc = requests.exceptions.ConnectionError(f"Failed to connect to {url}")

    with patch("requests.get", side_effect=exc):
        with pytest.raises(RuntimeError) as exc_info:
            fetch(url)

    assert url not in str(exc_info.value)
    assert "[url-redacted]" in str(exc_info.value)
