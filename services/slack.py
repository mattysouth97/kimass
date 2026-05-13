"""Outbound Slack helpers.

The bot defaults to *receiving* events through Bolt; this module is the
narrow surface for *initiating* communication (Friday DMs, weekly digest).

These functions accept a `client` parameter (a slack_sdk WebClient instance)
rather than reading the bot token at import time. This keeps the module
testable and lets callers reuse the Bolt app.client without re-authenticating.
"""

from typing import Any


def send_dm(client: Any, user_id: str, text: str, blocks: list | None = None) -> dict:
    """Open an IM channel with the user and post a message.

    Returns {ts, channel}. Bot must have `im:write` and `chat:write` scopes.
    """
    im = client.conversations_open(users=user_id)
    channel = im["channel"]["id"]
    resp = client.chat_postMessage(channel=channel, text=text, blocks=blocks)
    return {"ts": resp["ts"], "channel": channel}


def post_to_channel(
    client: Any,
    channel: str,
    text: str,
    blocks: list | None = None,
) -> dict:
    """Post to a channel. `channel` can be a channel ID or '#channel-name'."""
    resp = client.chat_postMessage(channel=channel, text=text, blocks=blocks)
    return {"ts": resp["ts"]}
