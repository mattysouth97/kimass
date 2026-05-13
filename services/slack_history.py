"""Slack conversation history search via slack_sdk.WebClient.

Exposes search_thread_history() which performs a substring/NFC-normalized
Korean+English match against messages fetched from conversations.history.

No search.messages API is used (requires a user token we don't have).
Instead, we drain conversations.history per channel with an `oldest` timestamp
cursor to bound the date window and a per-channel cap to prevent blowup.
"""

import os
import unicodedata
from datetime import datetime, timedelta, timezone
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

_token: str | None = None
_client: WebClient | None = None

PER_CHANNEL_CAP = 500       # max messages fetched per channel
HISTORY_PAGE_SIZE = 200     # conversations.history returns up to 200


def _get_client() -> WebClient:
    """Lazy singleton WebClient — created once, reused across calls."""
    global _client, _token
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if _client is None or token != _token:
        _token = token
        _client = WebClient(token=token)
    return _client


def _list_member_channels(client: WebClient) -> list[str]:
    """Return channel IDs the bot is a member of.

    Iterates conversations.list with cursor pagination, filtering by is_member=True.
    Returns [] if the bot is in no channels or the call returns no results.
    """
    channel_ids: list[str] = []
    cursor = None
    try:
        while True:
            kwargs: dict = {
                "types": "public_channel,private_channel,im,mpim",
                "limit": 200,
            }
            if cursor:
                kwargs["cursor"] = cursor
            resp = client.conversations_list(**kwargs)
            for ch in resp.get("channels", []):
                if ch.get("is_member"):
                    channel_ids.append(ch["id"])
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
    except SlackApiError as e:
        raise RuntimeError(
            f"Slack conversations.list failed: {e.response['error']}"
        ) from None
    return channel_ids


def _drain_history(
    client: WebClient,
    channel_id: str,
    oldest: float,
    per_channel_cap: int = PER_CHANNEL_CAP,
) -> list[dict]:
    """Fetch up to per_channel_cap messages from channel_id since oldest (Unix ts).

    conversations.history returns messages newest-first; we pass `oldest` to
    bound the window and paginate via cursor until we reach the cap or exhaust
    the history.
    """
    messages: list[dict] = []
    cursor = None
    try:
        while len(messages) < per_channel_cap:
            remaining = per_channel_cap - len(messages)
            page_size = min(HISTORY_PAGE_SIZE, remaining)
            kwargs: dict = {
                "channel": channel_id,
                "oldest": str(oldest),
                "limit": page_size,
            }
            if cursor:
                kwargs["cursor"] = cursor
            resp = client.conversations_history(**kwargs)
            page_msgs = resp.get("messages", [])
            messages.extend(page_msgs)
            # Enforce the cap: slice in case the API returned more than requested
            if len(messages) >= per_channel_cap:
                messages = messages[:per_channel_cap]
                break
            if not resp.get("has_more") or not page_msgs:
                break
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
    except SlackApiError as e:
        raise RuntimeError(
            f"Slack conversations.history failed for channel {channel_id}: "
            f"{e.response['error']}"
        ) from None
    return messages


def _normalize_record(msg: dict, channel_id: str) -> dict:
    """Map a raw Slack message to the stable output shape.

    Keys: ts, channel, user, text, permalink, thread_ts
    Missing fields default to empty string for a stable shape.
    permalink is intentionally left empty here; callers can enrich it
    if needed (requires an extra API call per message).
    """
    return {
        "ts": msg.get("ts", ""),
        "channel": channel_id,
        "user": msg.get("user", ""),
        "text": msg.get("text", ""),
        "permalink": "",
        "thread_ts": msg.get("thread_ts", ""),
    }


def search_thread_history(
    query: str,
    channel_id: str | None = None,
    days_back: int = 90,
    limit: int = 30,
    client: WebClient | None = None,
) -> list[dict]:
    """Search Slack channel history for messages matching query.

    Parameters
    ----------
    query:
        Substring to search for. Matched case-insensitively with NFC Unicode
        normalization so Korean composed/decomposed forms compare correctly.
    channel_id:
        If given, search only this channel. Otherwise iterates over all channels
        the bot is a member of.
    days_back:
        How far back to search (default 90 days).
    limit:
        Maximum number of matching records to return (default 30).
    client:
        Optional WebClient for testing. Uses module-level lazy singleton if None.

    Returns
    -------
    list[dict] with keys: ts, channel, user, text, permalink, thread_ts.
    Returns [] if no matches found or bot is a member of no channels.

    Raises
    ------
    RuntimeError with a sanitized message (no token) on SlackApiError.
    """
    wc = client if client is not None else _get_client()

    needle = unicodedata.normalize("NFC", query.casefold())
    cutoff_ts = (
        datetime.now(timezone.utc) - timedelta(days=days_back)
    ).timestamp()

    channels = [channel_id] if channel_id else _list_member_channels(wc)
    results: list[dict] = []

    for ch in channels:
        for msg in _drain_history(wc, ch, oldest=cutoff_ts):
            text = unicodedata.normalize("NFC", msg.get("text", "").casefold())
            if needle in text:
                results.append(_normalize_record(msg, ch))
                if len(results) >= limit:
                    return results

    return results
