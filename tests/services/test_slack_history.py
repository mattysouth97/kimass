"""Tests for services.slack_history — Slack conversation history search."""

import unicodedata
from unittest.mock import MagicMock, patch, call

import pytest

from services import slack_history
from services.slack_history import search_thread_history
from slack_sdk.errors import SlackApiError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(channels=None, history_pages=None):
    """Build a MagicMock WebClient.

    channels: list of channel dicts returned by conversations_list
    history_pages: list of lists — each inner list is one page of messages
                   returned by successive conversations_history calls.
    """
    client = MagicMock()

    # conversations_list response
    channels = channels or []
    list_resp = MagicMock()
    list_resp.get = lambda key, default=None: (
        channels if key == "channels" else
        {} if key == "response_metadata" else
        default
    )
    client.conversations_list.return_value = list_resp

    # conversations_history responses (one per call)
    if history_pages is None:
        history_pages = [[]]

    history_responses = []
    for i, page in enumerate(history_pages):
        resp = MagicMock()
        is_last = i == len(history_pages) - 1
        next_cursor = "" if is_last else f"cursor_{i+1}"

        def _get(key, default=None, _page=page, _cursor=next_cursor, _is_last=is_last):
            if key == "messages":
                return _page
            if key == "has_more":
                return not _is_last
            if key == "response_metadata":
                return {"next_cursor": _cursor}
            return default

        resp.get = _get
        history_responses.append(resp)

    client.conversations_history.side_effect = history_responses
    return client


def _msg(ts, text, user="U001", thread_ts=None):
    """Build a minimal Slack message dict."""
    m = {"ts": ts, "text": text, "user": user}
    if thread_ts:
        m["thread_ts"] = thread_ts
    return m


def _slack_api_error(error_code="not_in_channel"):
    """Build a SlackApiError with a fake response."""
    resp = MagicMock()
    resp.__getitem__ = lambda self, key: error_code if key == "error" else None
    return SlackApiError(message=error_code, response=resp)


# ---------------------------------------------------------------------------
# Happy path — single channel, query matches
# ---------------------------------------------------------------------------

def test_single_channel_match_returns_record():
    msgs = [_msg("111.0", "EMS system report"), _msg("222.0", "unrelated item")]
    client = _make_client(history_pages=[msgs])

    results = search_thread_history("EMS system", channel_id="C001", client=client)

    assert len(results) == 1
    rec = results[0]
    assert rec["ts"] == "111.0"
    assert rec["channel"] == "C001"
    assert rec["user"] == "U001"
    assert rec["text"] == "EMS system report"
    assert rec["permalink"] == ""
    assert "thread_ts" in rec


def test_no_match_returns_empty_list():
    msgs = [_msg("111.0", "completely unrelated")]
    client = _make_client(history_pages=[msgs])

    results = search_thread_history("EMS", channel_id="C001", client=client)

    assert results == []


# ---------------------------------------------------------------------------
# Record shape is stable (missing fields → empty string)
# ---------------------------------------------------------------------------

def test_record_shape_stable_when_fields_missing():
    """Messages without user or thread_ts must still produce a well-shaped record."""
    bare_msg = {"ts": "999.0", "text": "hello EMS"}  # no user, no thread_ts
    client = _make_client(history_pages=[[bare_msg]])

    results = search_thread_history("EMS", channel_id="C001", client=client)

    assert len(results) == 1
    rec = results[0]
    assert rec["user"] == ""
    assert rec["thread_ts"] == ""
    assert rec["permalink"] == ""


# ---------------------------------------------------------------------------
# Korean NFC normalization
# ---------------------------------------------------------------------------

def test_korean_nfc_normalization_matches():
    """NFC-normalized query must match NFC-normalized message text."""
    # "에너지" in NFC (composed form)
    korean_nfc = unicodedata.normalize("NFC", "에너지")
    # Same string in NFD (decomposed form) — different bytes, same visual
    korean_nfd = unicodedata.normalize("NFD", "에너지")

    # Message stored in NFD, query in NFC — should still match after normalization
    msg = _msg("100.0", f"{korean_nfd} 관리 시스템")
    client = _make_client(history_pages=[[msg]])

    results = search_thread_history(korean_nfc, channel_id="C001", client=client)
    assert len(results) == 1


def test_korean_case_insensitive_ascii_portion():
    """casefold() ensures ASCII portions of mixed text match case-insensitively."""
    msg = _msg("200.0", "EMS 에너지 관리")
    client = _make_client(history_pages=[[msg]])

    results = search_thread_history("ems 에너지", channel_id="C001", client=client)
    assert len(results) == 1


# ---------------------------------------------------------------------------
# Per-channel cap
# ---------------------------------------------------------------------------

def test_per_channel_cap_limits_fetch(monkeypatch):
    """_drain_history must stop fetching when per_channel_cap is reached."""
    monkeypatch.setattr(slack_history, "PER_CHANNEL_CAP", 3)
    monkeypatch.setattr(slack_history, "HISTORY_PAGE_SIZE", 2)

    page1 = [_msg(f"{i}.0", f"msg {i}") for i in range(2)]
    page2 = [_msg(f"{i+10}.0", f"msg {i+10}") for i in range(5)]  # would be 5 but capped

    client = _make_client(history_pages=[page1, page2])

    msgs = slack_history._drain_history(client, "C001", oldest=0.0, per_channel_cap=3)
    assert len(msgs) <= 3


# ---------------------------------------------------------------------------
# Pagination cursor logic
# ---------------------------------------------------------------------------

def test_pagination_fetches_multiple_pages():
    """When has_more=True, _drain_history must request subsequent pages via cursor."""
    page1 = [_msg("1.0", "first page EMS")]
    page2 = [_msg("2.0", "second page EMS")]

    client = _make_client(history_pages=[page1, page2])

    msgs = slack_history._drain_history(client, "C001", oldest=0.0, per_channel_cap=500)

    assert len(msgs) == 2
    assert client.conversations_history.call_count == 2

    # Second call must include the cursor returned by first response
    second_call_kwargs = client.conversations_history.call_args_list[1][1]
    assert "cursor" in second_call_kwargs


# ---------------------------------------------------------------------------
# All-channels mode (channel_id=None)
# ---------------------------------------------------------------------------

def test_all_channels_mode_iterates_member_channels():
    """When channel_id is None, bot iterates over is_member=True channels."""
    channels = [
        {"id": "C100", "is_member": True},
        {"id": "C200", "is_member": False},  # not a member — should be skipped
        {"id": "C300", "is_member": True},
    ]

    # Need separate side_effect lists for each channel's history call
    client = MagicMock()

    # conversations_list returns a single page with all channels
    list_resp = MagicMock()
    def _list_get(key, default=None):
        if key == "channels":
            return channels
        if key == "response_metadata":
            return {"next_cursor": ""}
        return default
    list_resp.get = _list_get
    client.conversations_list.return_value = list_resp

    # Build history responses for each channel (C100 has a match, C300 has none)
    def _make_hist_resp(msgs, has_more=False):
        resp = MagicMock()
        def _get(key, default=None):
            if key == "messages":
                return msgs
            if key == "has_more":
                return has_more
            if key == "response_metadata":
                return {"next_cursor": ""}
            return default
        resp.get = _get
        return resp

    client.conversations_history.side_effect = [
        _make_hist_resp([_msg("1.0", "EMS report")]),   # C100
        _make_hist_resp([_msg("2.0", "unrelated")]),    # C300
    ]

    results = search_thread_history("EMS", client=client)

    assert len(results) == 1
    assert results[0]["channel"] == "C100"
    # conversations.history called for C100 and C300, not C200
    assert client.conversations_history.call_count == 2
    called_channels = [
        c[1]["channel"] for c in client.conversations_history.call_args_list
    ]
    assert "C100" in called_channels
    assert "C300" in called_channels
    assert "C200" not in called_channels


def test_no_member_channels_returns_empty_list():
    """If bot is a member of no channels, return [] without error."""
    channels = [{"id": "C999", "is_member": False}]
    client = MagicMock()

    list_resp = MagicMock()
    def _list_get(key, default=None):
        if key == "channels":
            return channels
        if key == "response_metadata":
            return {"next_cursor": ""}
        return default
    list_resp.get = _list_get
    client.conversations_list.return_value = list_resp

    results = search_thread_history("EMS", client=client)

    assert results == []
    client.conversations_history.assert_not_called()


# ---------------------------------------------------------------------------
# SlackApiError → RuntimeError with sanitization
# ---------------------------------------------------------------------------

def test_conversations_list_slack_error_raises_runtime_error():
    """conversations_list SlackApiError must become RuntimeError with no token."""
    client = MagicMock()
    client.conversations_list.side_effect = _slack_api_error("missing_scope")

    with pytest.raises(RuntimeError, match="missing_scope"):
        search_thread_history("EMS", client=client)


def test_conversations_history_slack_error_raises_runtime_error():
    """conversations_history SlackApiError must become RuntimeError."""
    client = MagicMock()

    list_resp = MagicMock()
    def _list_get(key, default=None):
        if key == "channels":
            return [{"id": "C001", "is_member": True}]
        if key == "response_metadata":
            return {"next_cursor": ""}
        return default
    list_resp.get = _list_get
    client.conversations_list.return_value = list_resp
    client.conversations_history.side_effect = _slack_api_error("not_in_channel")

    with pytest.raises(RuntimeError, match="not_in_channel"):
        search_thread_history("EMS", client=client)


def test_error_message_does_not_contain_token(monkeypatch):
    """SLACK_BOT_TOKEN must never appear in a RuntimeError message."""
    SECRET_TOKEN = "xoxb-super-secret-token-must-not-leak"
    monkeypatch.setenv("SLACK_BOT_TOKEN", SECRET_TOKEN)

    client = MagicMock()
    client.conversations_list.side_effect = _slack_api_error("token_revoked")

    with pytest.raises(RuntimeError) as excinfo:
        search_thread_history("EMS", client=client)

    err_text = str(excinfo.value)
    assert SECRET_TOKEN not in err_text
    assert "token_revoked" in err_text


# ---------------------------------------------------------------------------
# limit parameter
# ---------------------------------------------------------------------------

def test_limit_caps_results():
    """search_thread_history must return at most `limit` records."""
    msgs = [_msg(f"{i}.0", "EMS match") for i in range(20)]
    client = _make_client(history_pages=[msgs])

    results = search_thread_history("EMS", channel_id="C001", limit=5, client=client)

    assert len(results) == 5


def test_limit_returns_early_across_channels():
    """Once limit is reached mid-channel-list, remaining channels are skipped."""
    client = MagicMock()

    channels = [
        {"id": "C100", "is_member": True},
        {"id": "C200", "is_member": True},
    ]
    list_resp = MagicMock()
    def _list_get(key, default=None):
        if key == "channels":
            return channels
        if key == "response_metadata":
            return {"next_cursor": ""}
        return default
    list_resp.get = _list_get
    client.conversations_list.return_value = list_resp

    def _make_hist_resp(msgs):
        resp = MagicMock()
        def _get(key, default=None):
            if key == "messages":
                return msgs
            if key == "has_more":
                return False
            if key == "response_metadata":
                return {"next_cursor": ""}
            return default
        resp.get = _get
        return resp

    # C100 already fills the limit=2; C200 should never be queried
    client.conversations_history.side_effect = [
        _make_hist_resp([_msg("1.0", "EMS"), _msg("2.0", "EMS")]),
    ]

    results = search_thread_history("EMS", limit=2, client=client)

    assert len(results) == 2
    client.conversations_history.call_count == 1  # C200 never queried


# ---------------------------------------------------------------------------
# days_back cutoff is passed as `oldest` to conversations_history
# ---------------------------------------------------------------------------

def test_days_back_sets_oldest_param():
    """The oldest param passed to conversations_history must be within expected range."""
    from datetime import datetime, timezone, timedelta
    import time

    client = _make_client(history_pages=[[]])

    before = time.time()
    search_thread_history("EMS", channel_id="C001", days_back=7, client=client)
    after = time.time()

    call_kwargs = client.conversations_history.call_args[1]
    oldest_passed = float(call_kwargs["oldest"])

    expected_oldest = before - (7 * 86400)
    # Allow ±5 seconds for test execution time
    assert abs(oldest_passed - expected_oldest) < 5
