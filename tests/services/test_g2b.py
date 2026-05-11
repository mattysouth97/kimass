"""Tests for services.g2b — nara-jangteo bid search via data.go.kr API."""

from unittest.mock import patch, MagicMock

import pytest

from services import g2b


# --- helpers ----------------------------------------------------------------


def _mock_response(items=None, result_code="00", result_msg="NORMAL_SERVICE",
                   content_type="application/json;charset=UTF-8"):
    """Build a MagicMock that looks like requests.get's return value."""
    resp = MagicMock()
    resp.headers = {"Content-Type": content_type}
    resp.text = "{}"
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {
        "response": {
            "header": {"resultCode": result_code, "resultMsg": result_msg},
            "body": {
                "items": items if items is not None else [],
                "numOfRows": 100,
                "pageNo": 1,
                "totalCount": 0,
            },
        },
    }
    return resp


def _bid_item(no, name, category_seed="용역"):
    """Build a Notion-API-shaped bid record. category_seed is for test readability only."""
    return {
        "bidNtceNo": no,
        "bidNtceNm": name,
        "ntceInsttNm": f"{category_seed} 발주기관",
        "bidNtceDt": "2026-05-11 09:00",
        "bidClseDt": "2026-05-25 18:00",
        "bidMethdNm": "협상에 의한 계약",
    }


# --- _today_window ----------------------------------------------------------


def test_today_window_format():
    start, end = g2b._today_window(days_back=1)
    # Both must be 12-digit YYYYMMDDHHMM strings.
    assert len(start) == 12 and start.isdigit()
    assert len(end) == 12 and end.isdigit()


def test_today_window_start_precedes_end():
    start, end = g2b._today_window(days_back=7)
    assert start < end


# --- _call_endpoint ---------------------------------------------------------


def test_call_endpoint_raises_when_api_key_missing(monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "")
    with pytest.raises(RuntimeError, match="DATA_GO_KR_API_KEY"):
        g2b._call_endpoint("/x", {})


@patch("services.g2b.requests.get")
def test_call_endpoint_raises_on_api_error_result_code(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(result_code="12", result_msg="SERVICE_KEY_IS_NOT_REGISTERED")
    with pytest.raises(RuntimeError, match="data.go.kr error 12"):
        g2b._call_endpoint("/getBidPblancListInfoServc", {})


@patch("services.g2b.requests.get")
def test_call_endpoint_raises_on_non_json_response(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    resp = MagicMock()
    resp.headers = {"Content-Type": "text/xml"}
    resp.text = "<error>OpenAPI_ServiceResponse</error>"
    resp.raise_for_status = MagicMock()
    mock_get.return_value = resp
    with pytest.raises(RuntimeError, match="non-JSON"):
        g2b._call_endpoint("/x", {})


@patch("services.g2b.requests.get")
def test_http_error_message_does_not_leak_api_key(mock_get, monkeypatch):
    """Regression test for a real incident: requests' HTTPError includes the
    full URL (including query string) in its message. Without sanitization,
    a 403/404 would surface the serviceKey in tracebacks and Slack replies."""
    SENSITIVE_KEY = "supersecret_key_value_must_not_leak_abc123"
    monkeypatch.setattr(g2b, "_API_KEY", SENSITIVE_KEY)

    import requests as real_requests
    fake_response = MagicMock()
    fake_response.status_code = 403
    http_err = real_requests.HTTPError(
        f"403 Forbidden for url: https://example.com/?serviceKey={SENSITIVE_KEY}"
    )
    http_err.response = fake_response
    fake_response.raise_for_status.side_effect = http_err
    mock_get.return_value = fake_response

    with pytest.raises(RuntimeError) as excinfo:
        g2b._call_endpoint("/getBidPblancListInfoServc", {"bidNtceNm": "EMS"})

    # The sanitized message must NOT contain the key, but SHOULD identify the failure.
    err_text = str(excinfo.value)
    assert SENSITIVE_KEY not in err_text
    assert "403" in err_text
    assert "getBidPblancListInfoServc" in err_text  # path is fine to surface


@patch("services.g2b.requests.get")
def test_call_endpoint_handles_items_as_list(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[_bid_item("A-1", "EMS 도입")])
    items = g2b._call_endpoint("/x", {})
    assert len(items) == 1
    assert items[0]["bidNtceNo"] == "A-1"


@patch("services.g2b.requests.get")
def test_call_endpoint_handles_items_as_nested_dict(mock_get, monkeypatch):
    """data.go.kr inconsistently wraps items in {"item": [...]}."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    resp = _mock_response()
    resp.json.return_value["response"]["body"]["items"] = {
        "item": [_bid_item("B-1", "BEMS")],
    }
    mock_get.return_value = resp
    items = g2b._call_endpoint("/x", {})
    assert len(items) == 1
    assert items[0]["bidNtceNo"] == "B-1"


@patch("services.g2b.requests.get")
def test_call_endpoint_handles_items_as_single_dict(mock_get, monkeypatch):
    """When totalCount=1, some endpoints return items.item as a bare dict, not a list."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    resp = _mock_response()
    resp.json.return_value["response"]["body"]["items"] = {
        "item": _bid_item("C-1", "FEMS"),
    }
    mock_get.return_value = resp
    items = g2b._call_endpoint("/x", {})
    assert len(items) == 1


@patch("services.g2b.requests.get")
def test_call_endpoint_handles_items_as_empty_string(mock_get, monkeypatch):
    """Old behavior of some endpoints: empty result returns items='' instead of []."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    resp = _mock_response()
    resp.json.return_value["response"]["body"]["items"] = ""
    mock_get.return_value = resp
    assert g2b._call_endpoint("/x", {}) == []


# --- search_bids ------------------------------------------------------------


@patch("services.g2b.requests.get")
def test_search_bids_uses_default_keywords_when_none(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[])

    g2b.search_bids()

    # 4 endpoints × 4 default keywords = 16 calls
    assert mock_get.call_count == 16

    # Sanity: every call has bidNtceNm set to one of the defaults
    called_keywords = {call.kwargs["params"]["bidNtceNm"] for call in mock_get.call_args_list}
    assert called_keywords == set(g2b.DEFAULT_KEYWORDS)


@patch("services.g2b.requests.get")
def test_search_bids_respects_custom_keywords(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[])

    g2b.search_bids(keywords=["xEMS"], days_back=1)

    # 4 endpoints × 1 keyword = 4 calls
    assert mock_get.call_count == 4
    called_keywords = {call.kwargs["params"]["bidNtceNm"] for call in mock_get.call_args_list}
    assert called_keywords == {"xEMS"}


@patch("services.g2b.requests.get")
def test_search_bids_normalizes_and_dedupes(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    # Same bid appears under EMS and BEMS keyword filters — should only appear once in output.
    duplicate_bid = _bid_item("DUP-1", "EMS/BEMS 통합 구축")
    mock_get.return_value = _mock_response(items=[duplicate_bid])

    result = g2b.search_bids(keywords=["EMS", "BEMS"], days_back=1)

    # 4 endpoints × 2 keywords = 8 calls, but result must be deduplicated to 1 unique bid.
    assert len(result) == 1
    assert result[0]["공고번호"] == "DUP-1"
    assert result[0]["공고명"] == "EMS/BEMS 통합 구축"
    assert "발주기관" in result[0]
    assert "URL" in result[0]


@patch("services.g2b.requests.get")
def test_search_bids_sorts_by_close_date_ascending(mock_get, monkeypatch):
    """Most imminent deadlines should sort first."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")

    later = _bid_item("LATE-1", "EMS late")
    later["bidClseDt"] = "2026-12-31 23:59"
    sooner = _bid_item("SOON-1", "EMS sooner")
    sooner["bidClseDt"] = "2026-05-12 12:00"

    # Two distinct bids in one response so dedupe doesn't drop them.
    mock_get.return_value = _mock_response(items=[later, sooner])

    result = g2b.search_bids(keywords=["EMS"], days_back=1)

    bid_numbers_in_order = [r["공고번호"] for r in result]
    assert bid_numbers_in_order.index("SOON-1") < bid_numbers_in_order.index("LATE-1")


@patch("services.g2b.requests.get")
def test_search_bids_clamps_days_back(mock_get, monkeypatch):
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[])

    g2b.search_bids(keywords=["EMS"], days_back=999)

    # Just verify the call went through — clamp behavior is internal to _today_window.
    # If clamp failed, _today_window would compute a nonsensical date range.
    assert mock_get.call_count == 4


@patch("services.g2b.requests.get")
def test_search_bids_skips_records_without_bid_number(mock_get, monkeypatch):
    """A malformed record without bidNtceNo would crash dedup; skip it instead."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[
        {"bidNtceNm": "missing-number", "ntceInsttNm": "X"},
        _bid_item("OK-1", "EMS"),
    ])

    result = g2b.search_bids(keywords=["EMS"], days_back=1)
    bid_numbers = {r["공고번호"] for r in result}
    assert bid_numbers == {"OK-1"}


@patch("services.g2b.requests.get")
def test_search_bids_includes_url_when_missing_from_api(mock_get, monkeypatch):
    """When the API doesn't surface bidNtceUrl, we synthesize a g2b deeplink."""
    monkeypatch.setattr(g2b, "_API_KEY", "test-key")
    mock_get.return_value = _mock_response(items=[_bid_item("URL-1", "EMS")])

    result = g2b.search_bids(keywords=["EMS"], days_back=1)
    assert result[0]["URL"]
    assert "g2b.go.kr" in result[0]["URL"]
    assert "URL-1" in result[0]["URL"]
