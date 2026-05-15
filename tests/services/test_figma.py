"""Tests for services.figma — Figma REST API wrapper."""

import os
from unittest.mock import MagicMock, patch

import pytest

import services.figma as figma


def _mock_resp(status=200, json_data=None, text=""):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = json_data or {}
    resp.text = text
    return resp


# ---------------------------------------------------------------------------
# get_file
# ---------------------------------------------------------------------------

def test_get_file_calls_correct_url_and_header(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken123")
    mock_get = MagicMock(return_value=_mock_resp(json_data={"document": {}}))
    with patch("services.figma.requests.get", mock_get):
        figma.get_file("FILEKEY1")
    args, kwargs = mock_get.call_args
    assert args[0] == "https://api.figma.com/v1/files/FILEKEY1"
    assert kwargs["headers"]["X-Figma-Token"] == "figd_testtoken123"


def test_get_file_raises_on_missing_token(monkeypatch):
    monkeypatch.delenv("FIGMA_ACCESS_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="FIGMA_ACCESS_TOKEN가 .env에 설정되지 않았습니다"):
        figma.get_file("abc")


def test_get_file_raises_on_non_200(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_resp = _mock_resp(status=404, text='{"err": "Not found"}')
    with patch("services.figma.requests.get", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="404"):
            figma.get_file("badkey")


def test_get_file_passes_depth_param(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_get = MagicMock(return_value=_mock_resp(json_data={}))
    with patch("services.figma.requests.get", mock_get):
        figma.get_file("KEY", depth=2)
    _, kwargs = mock_get.call_args
    assert kwargs["params"]["depth"] == 2


# ---------------------------------------------------------------------------
# get_nodes
# ---------------------------------------------------------------------------

def test_get_nodes_passes_node_ids_in_query(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_get = MagicMock(return_value=_mock_resp(json_data={"nodes": {}}))
    with patch("services.figma.requests.get", mock_get):
        figma.get_nodes("KEY", ["1:2", "3:4"])
    _, kwargs = mock_get.call_args
    assert kwargs["params"]["ids"] == "1:2,3:4"
    assert args_url(mock_get) == "https://api.figma.com/v1/files/KEY/nodes"


def args_url(mock):
    return mock.call_args[0][0]


# ---------------------------------------------------------------------------
# get_image_urls
# ---------------------------------------------------------------------------

def test_get_image_urls_returns_mapping(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    payload = {"images": {"1:2": "https://cdn.figma.com/img/abc.png"}}
    mock_get = MagicMock(return_value=_mock_resp(json_data=payload))
    with patch("services.figma.requests.get", mock_get):
        result = figma.get_image_urls("KEY", ["1:2"])
    assert result == {"1:2": "https://cdn.figma.com/img/abc.png"}


def test_get_image_urls_passes_scale_and_format(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_get = MagicMock(return_value=_mock_resp(json_data={"images": {}}))
    with patch("services.figma.requests.get", mock_get):
        figma.get_image_urls("KEY", ["1:2"], scale=2.0, format="svg")
    _, kwargs = mock_get.call_args
    assert kwargs["params"]["scale"] == 2.0
    assert kwargs["params"]["format"] == "svg"
    assert kwargs["params"]["ids"] == "1:2"


# ---------------------------------------------------------------------------
# post_comment
# ---------------------------------------------------------------------------

def test_post_comment_uses_post_method(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_post = MagicMock(return_value=_mock_resp(json_data={"id": "c1"}))
    with patch("services.figma.requests.post", mock_post):
        result = figma.post_comment("KEY", "좋아요!", node_id="5:6")
    mock_post.assert_called_once()
    _, kwargs = mock_post.call_args
    assert kwargs["json"]["message"] == "좋아요!"
    assert kwargs["json"]["client_meta"]["node_id"] == "5:6"
    assert result == {"id": "c1"}


def test_post_comment_without_node_id_omits_client_meta(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    mock_post = MagicMock(return_value=_mock_resp(json_data={"id": "c2"}))
    with patch("services.figma.requests.post", mock_post):
        figma.post_comment("KEY", "전체 파일 코멘트")
    _, kwargs = mock_post.call_args
    assert "client_meta" not in kwargs["json"]
    assert kwargs["json"]["message"] == "전체 파일 코멘트"


# ---------------------------------------------------------------------------
# get_team_components
# ---------------------------------------------------------------------------

def test_get_team_components_returns_list(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_testtoken")
    payload = {"meta": {"components": [{"key": "comp1", "name": "Button"}]}}
    mock_get = MagicMock(return_value=_mock_resp(json_data=payload))
    with patch("services.figma.requests.get", mock_get):
        result = figma.get_team_components("TEAM1")
    assert result == [{"key": "comp1", "name": "Button"}]
    assert args_url(mock_get) == "https://api.figma.com/v1/teams/TEAM1/components"


# ---------------------------------------------------------------------------
# Error sanitization
# ---------------------------------------------------------------------------

def test_error_messages_redact_token(monkeypatch):
    """RuntimeError raised on non-200 must NOT contain the Figma PAT."""
    token = "figd_supersecrettoken99"
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", token)
    # Figma might echo the token back in an error body in some edge cases;
    # simulate that scenario in the response text.
    mock_resp = _mock_resp(
        status=401,
        text=f'{{"err": "Invalid token figd_supersecrettoken99"}}',
    )
    with patch("services.figma.requests.get", return_value=mock_resp):
        with pytest.raises(RuntimeError) as exc_info:
            figma.get_file("KEY")
    assert token not in str(exc_info.value)
    assert "[token-redacted]" in str(exc_info.value)
