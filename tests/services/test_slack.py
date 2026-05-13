"""Unit tests for services/slack.py outbound helpers."""

from unittest.mock import MagicMock, patch


def test_send_dm_opens_im_then_posts():
    fake_client = MagicMock()
    fake_client.conversations_open.return_value = {"channel": {"id": "D001"}}
    fake_client.chat_postMessage.return_value = {"ts": "1234.5678", "channel": "D001"}

    from services.slack import send_dm
    out = send_dm(client=fake_client, user_id="U001", text="안녕하세요", blocks=None)

    fake_client.conversations_open.assert_called_once_with(users="U001")
    fake_client.chat_postMessage.assert_called_once()
    kwargs = fake_client.chat_postMessage.call_args.kwargs
    assert kwargs["channel"] == "D001"
    assert kwargs["text"] == "안녕하세요"
    assert kwargs.get("blocks") is None
    assert out == {"ts": "1234.5678", "channel": "D001"}


def test_send_dm_includes_blocks_when_provided():
    fake_client = MagicMock()
    fake_client.conversations_open.return_value = {"channel": {"id": "D001"}}
    fake_client.chat_postMessage.return_value = {"ts": "1.2", "channel": "D001"}

    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*hi*"}}]

    from services.slack import send_dm
    send_dm(client=fake_client, user_id="U001", text="fallback", blocks=blocks)

    kwargs = fake_client.chat_postMessage.call_args.kwargs
    assert kwargs["blocks"] == blocks


def test_post_to_channel():
    fake_client = MagicMock()
    fake_client.chat_postMessage.return_value = {"ts": "9.9"}

    from services.slack import post_to_channel
    out = post_to_channel(client=fake_client, channel="#projects-weekly", text="digest", blocks=None)

    fake_client.chat_postMessage.assert_called_once_with(
        channel="#projects-weekly", text="digest", blocks=None
    )
    assert out == {"ts": "9.9"}
