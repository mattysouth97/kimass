"""Tests for services.web_search — Anthropic web search with Exa fallback.

Coverage:
  - Happy path: Anthropic backend returns results correctly normalized
  - Korean query round-trip: no mojibake; query passed through unchanged
  - Exa fallback: triggered when EXA_API_KEY set and Anthropic raises RateLimitError
  - Both-fail RuntimeError: Anthropic fails + no EXA_API_KEY → RuntimeError, sanitized
  - Sanitized error: RuntimeError message must not contain API key value
  - Schema-not-hardcoded: tool type sourced from module constant, not literal string
  - max_results: result list capped at max_results
  - Missing fields: missing title/url/snippet become "" not None
"""

import os
from unittest.mock import MagicMock, patch

import pytest

import anthropic as anthropic_mod

from services import web_search as ws
from services.web_search import _ANTHROPIC_WEB_SEARCH_TOOL_NAME


# ---------------------------------------------------------------------------
# Helpers to build fake Anthropic response content blocks
# ---------------------------------------------------------------------------

def _make_search_result_block(title="결과 제목", url="https://example.com", text="요약 내용"):
    """Build a mock WebSearchResultBlock (type='web_search_result')."""
    block = MagicMock()
    block.type = "web_search_result"
    block.title = title
    block.url = url
    block.page_age = text
    block.encrypted_content = ""
    return block


def _make_tool_result_block(items=None):
    """Build a mock WebSearchToolResultBlock (type='web_search_tool_result')."""
    block = MagicMock()
    block.type = "web_search_tool_result"
    block.content = items if items is not None else []
    return block


def _make_anthropic_response(*result_tuples):
    """
    Build a MagicMock Anthropic message with web_search_tool_result blocks.
    Each tuple is (title, url, snippet).
    """
    items = [_make_search_result_block(t, u, s) for t, u, s in result_tuples]
    tool_result_block = _make_tool_result_block(items)
    msg = MagicMock()
    msg.content = [tool_result_block]
    msg.stop_reason = "end_turn"
    return msg


# ---------------------------------------------------------------------------
# Happy path: Anthropic backend
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_web_search_happy_path_anthropic(mock_client):
    """web_search returns normalized records from Anthropic tool result blocks."""
    mock_client.messages.create.return_value = _make_anthropic_response(
        ("AI 최신 뉴스", "https://news.example.com/ai", "AI 관련 최신 소식입니다."),
        ("두 번째 결과", "https://second.example.com", "두 번째 결과 내용"),
    )

    results = ws.web_search("AI 최신 뉴스", max_results=8)

    assert len(results) == 2
    assert results[0]["title"] == "AI 최신 뉴스"
    assert results[0]["url"] == "https://news.example.com/ai"
    assert results[0]["snippet"] == "AI 관련 최신 소식입니다."
    assert results[0]["fetched_at"]  # non-empty ISO timestamp


# ---------------------------------------------------------------------------
# Stable keys: missing fields become "" not None
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_missing_fields_become_empty_string(mock_client):
    """Records with missing title/url/snippet must have "" not None."""
    item = _make_search_result_block(title="", url="", text="")
    item.title = None
    item.url = None
    item.page_age = None
    item.encrypted_content = None

    tool_block = _make_tool_result_block([item])
    msg = MagicMock()
    msg.content = [tool_block]
    mock_client.messages.create.return_value = msg

    results = ws.web_search("test")
    assert len(results) == 1
    assert results[0]["title"] == ""
    assert results[0]["url"] == ""
    assert results[0]["snippet"] == ""
    assert results[0]["fetched_at"] != ""


# ---------------------------------------------------------------------------
# Snippet source: never the opaque encrypted_content; prefer model summaries
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_encrypted_content_never_used_as_snippet(mock_client):
    """An opaque encrypted_content token must NEVER become the snippet.

    Regression (KMS-page blob): Anthropic's WebSearchResultBlock has no
    plaintext excerpt field. The old code did snippet = page_age or
    encrypted_content, so when page_age was None the opaque encrypted blob
    landed in the KMS research-session page.
    """
    blob = "EowJCioIDxgCIiQ1YTBlYTdiMy1hNGQ0LTQ4YWYt" + "Zm9vYmFyYmF6" * 50
    item = _make_search_result_block(title="에너지엑스", url="https://app.zillinks.com/c/X")
    item.page_age = None              # the common case — no page age
    item.encrypted_content = blob     # the opaque API-internal token

    msg = MagicMock()
    msg.content = [_make_tool_result_block([item])]
    mock_client.messages.create.return_value = msg

    results = ws.web_search("에너지엑스 회사")

    assert len(results) == 1
    assert blob not in results[0]["snippet"]
    # No model summary and no page_age → empty snippet, never the blob.
    assert results[0]["snippet"] == ""


@patch("services.web_search._anthropic_client")
def test_snippet_uses_model_written_summary(mock_client):
    """When the search model emits per-source summary JSON, that is the snippet."""
    url = "https://app.zillinks.com/c/X"
    item = _make_search_result_block(title="에너지엑스", url=url)
    item.page_age = None
    item.encrypted_content = "OPAQUE_TOKEN_xxxxxxxx"

    text_block = MagicMock()
    text_block.type = "text"
    text_block.text = (
        '[{"url": "https://app.zillinks.com/c/X", '
        '"summary": "에너지엑스는 에너지 관리 솔루션을 제공하는 기업입니다."}]'
    )

    msg = MagicMock()
    msg.content = [_make_tool_result_block([item]), text_block]
    mock_client.messages.create.return_value = msg

    results = ws.web_search("에너지엑스 회사")

    assert results[0]["snippet"] == "에너지엑스는 에너지 관리 솔루션을 제공하는 기업입니다."


# ---------------------------------------------------------------------------
# max_results cap
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_max_results_caps_output(mock_client):
    """Result list must not exceed max_results."""
    tuples = [(f"제목 {i}", f"https://ex.com/{i}", f"요약 {i}") for i in range(10)]
    mock_client.messages.create.return_value = _make_anthropic_response(*tuples)

    results = ws.web_search("query", max_results=3)
    assert len(results) <= 3


# ---------------------------------------------------------------------------
# Korean query round-trip
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_korean_query_passthrough(mock_client):
    """Korean query string must reach the API without mojibake."""
    mock_client.messages.create.return_value = _make_anthropic_response()

    korean_query = "에너지관리시스템 최신 기술 동향 2026"
    ws.web_search(korean_query)

    call_kwargs = mock_client.messages.create.call_args
    # messages[0]["content"] must equal the original Korean string
    messages_arg = call_kwargs.kwargs.get("messages") or call_kwargs.args[0] if call_kwargs.args else call_kwargs.kwargs["messages"]
    assert messages_arg[0]["content"] == korean_query


# ---------------------------------------------------------------------------
# Schema-not-hardcoded: tool type comes from module constant
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_tool_type_uses_module_constant(mock_client):
    """The tool dict's 'type' field must match _ANTHROPIC_WEB_SEARCH_TOOL_NAME."""
    mock_client.messages.create.return_value = _make_anthropic_response()

    ws.web_search("test query")

    call_kwargs = mock_client.messages.create.call_args
    tools_arg = call_kwargs.kwargs.get("tools")
    assert tools_arg is not None, "tools kwarg must be passed to messages.create"
    assert len(tools_arg) == 1
    tool = tools_arg[0]
    # The type value must come from the module constant — test against the constant,
    # not against a hardcoded string literal here, so any future rename is caught once.
    assert tool["type"] == _ANTHROPIC_WEB_SEARCH_TOOL_NAME
    assert tool["name"] == "web_search"


def test_module_constant_is_string_and_nonempty():
    """_ANTHROPIC_WEB_SEARCH_TOOL_NAME must be a non-empty string."""
    assert isinstance(_ANTHROPIC_WEB_SEARCH_TOOL_NAME, str)
    assert len(_ANTHROPIC_WEB_SEARCH_TOOL_NAME) > 0


# ---------------------------------------------------------------------------
# Exa fallback: triggered on RateLimitError when EXA_API_KEY is set
# ---------------------------------------------------------------------------

def _make_rate_limit_error():
    """Build a minimal anthropic.RateLimitError."""
    fake_response = MagicMock()
    fake_response.status_code = 429
    fake_response.headers = {}
    return anthropic_mod.RateLimitError(
        message="rate limited",
        response=fake_response,
        body={"error": {"type": "rate_limit_error"}},
    )


def _make_api_status_error(status_code=500):
    """Build a minimal anthropic.APIStatusError."""
    fake_response = MagicMock()
    fake_response.status_code = status_code
    fake_response.headers = {}
    return anthropic_mod.APIStatusError(
        message=f"server error {status_code}",
        response=fake_response,
        body={"error": {"type": "api_error"}},
    )


@patch("services.web_search._exa_client")
@patch("services.web_search._anthropic_client")
def test_exa_fallback_on_rate_limit(mock_anthropic, mock_exa, monkeypatch):
    """When Anthropic raises RateLimitError and EXA_API_KEY is set, use Exa."""
    monkeypatch.setenv("EXA_API_KEY", "exa-test-key")

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()

    # Build a fake Exa response
    exa_item = MagicMock()
    exa_item.title = "Exa 결과"
    exa_item.url = "https://exa.example.com"
    exa_item.text = "Exa 검색 내용"
    exa_response = MagicMock()
    exa_response.results = [exa_item]
    mock_exa.search_and_contents.return_value = exa_response

    results = ws.web_search("에너지", max_results=5)

    assert len(results) == 1
    assert results[0]["title"] == "Exa 결과"
    assert results[0]["url"] == "https://exa.example.com"
    assert results[0]["snippet"] == "Exa 검색 내용"
    mock_exa.search_and_contents.assert_called_once()


@patch("services.web_search._exa_client")
@patch("services.web_search._anthropic_client")
def test_exa_fallback_on_api_status_error(mock_anthropic, mock_exa, monkeypatch):
    """When Anthropic raises APIStatusError (5xx) and EXA_API_KEY is set, use Exa."""
    monkeypatch.setenv("EXA_API_KEY", "exa-test-key")

    mock_anthropic.messages.create.side_effect = _make_api_status_error(503)

    exa_item = MagicMock()
    exa_item.title = "Fallback 결과"
    exa_item.url = "https://fallback.example.com"
    exa_item.text = "Fallback 내용"
    exa_response = MagicMock()
    exa_response.results = [exa_item]
    mock_exa.search_and_contents.return_value = exa_response

    results = ws.web_search("query", max_results=3)
    assert results[0]["title"] == "Fallback 결과"


# ---------------------------------------------------------------------------
# Both fail → RuntimeError (sanitized)
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_both_fail_raises_runtime_error(mock_anthropic, monkeypatch):
    """When Anthropic fails and EXA_API_KEY is not set, raises RuntimeError."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()

    with pytest.raises(RuntimeError):
        ws.web_search("query")


@patch("services.web_search._exa_client")
@patch("services.web_search._anthropic_client")
def test_both_fail_raises_runtime_error_when_exa_also_fails(
    mock_anthropic, mock_exa, monkeypatch
):
    """When both Anthropic and Exa fail, RuntimeError is raised."""
    monkeypatch.setenv("EXA_API_KEY", "exa-test-key")

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()
    mock_exa.search_and_contents.side_effect = Exception("Exa internal error")

    with pytest.raises(RuntimeError):
        ws.web_search("query")


# ---------------------------------------------------------------------------
# Sanitized error: API key must not appear in RuntimeError message
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_sanitized_error_no_api_key_in_message(mock_anthropic, monkeypatch):
    """RuntimeError message must not contain the API key value."""
    SENSITIVE_KEY = "sk-ant-supersecret-must-not-leak-xyz987"
    monkeypatch.setenv("ANTHROPIC_API_KEY", SENSITIVE_KEY)
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()

    with pytest.raises(RuntimeError) as excinfo:
        ws.web_search("query")

    err_text = str(excinfo.value)
    assert SENSITIVE_KEY not in err_text


@patch("services.web_search._exa_client")
@patch("services.web_search._anthropic_client")
def test_exa_sanitized_error_no_api_key(mock_anthropic, mock_exa, monkeypatch):
    """Exa fallback RuntimeError must not contain the EXA_API_KEY value."""
    EXA_SENSITIVE_KEY = "exa-supersecret-must-not-leak-abc456"
    monkeypatch.setenv("EXA_API_KEY", EXA_SENSITIVE_KEY)

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()
    mock_exa.search_and_contents.side_effect = Exception(
        f"Unauthorized: invalid key {EXA_SENSITIVE_KEY}"
    )

    with pytest.raises(RuntimeError) as excinfo:
        ws.web_search("query")

    err_text = str(excinfo.value)
    assert EXA_SENSITIVE_KEY not in err_text


# ---------------------------------------------------------------------------
# Exa fallback: no EXA_API_KEY → RuntimeError even if Exa client exists
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_no_exa_key_raises_immediately(mock_anthropic, monkeypatch):
    """When EXA_API_KEY is unset, fallback is skipped and RuntimeError raised."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    mock_anthropic.messages.create.side_effect = _make_rate_limit_error()

    with pytest.raises(RuntimeError) as excinfo:
        ws.web_search("query")

    # Must mention it — helps the on-call engineer know what to fix
    assert "EXA_API_KEY" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Exception chain: original message preserved + __cause__ set (Phase 4 audit fix)
# ---------------------------------------------------------------------------

@patch("services.web_search._anthropic_client")
def test_rate_limit_preserves_original_message_and_chain(mock_anthropic, monkeypatch):
    """The re-raised RateLimitError must include the original detail AND chain to it."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    original = anthropic_mod.RateLimitError(
        "rate_limit_exceeded: you've reached the per-minute cap",
        response=MagicMock(status_code=429, headers={}),
        body={"error": {"type": "rate_limit_error"}},
    )
    mock_anthropic.messages.create.side_effect = original

    with pytest.raises(anthropic_mod.RateLimitError) as exc_info:
        ws._anthropic_web_search(query="에너지 효율", max_results=5, locale="ko-KR")

    err = exc_info.value
    err_str = str(err)
    # Original detail surfaced in the new message
    assert "per-minute cap" in err_str or "rate_limit_exceeded" in err_str
    # Chain preserved — __cause__ points at the original
    assert err.__cause__ is original


@patch("services.web_search._anthropic_client")
def test_api_status_error_preserves_original_message_and_chain(mock_anthropic, monkeypatch):
    """The re-raised APIStatusError must include the original detail AND chain to it."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    original = anthropic_mod.APIStatusError(
        "server error 503: service unavailable",
        response=MagicMock(status_code=503, headers={}),
        body={"error": {"type": "api_error"}},
    )
    mock_anthropic.messages.create.side_effect = original

    with pytest.raises(anthropic_mod.APIStatusError) as exc_info:
        ws._anthropic_web_search(query="에너지 효율", max_results=5, locale="ko-KR")

    err = exc_info.value
    err_str = str(err)
    # Original detail surfaced in the new message
    assert "503" in err_str or "service unavailable" in err_str
    # Chain preserved — __cause__ points at the original
    assert err.__cause__ is original
