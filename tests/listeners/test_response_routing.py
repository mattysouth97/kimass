"""Tests that the assistant listener routes Block Kit vs. mrkdwn correctly."""

from unittest.mock import MagicMock


def test_block_kit_list_routed_to_chat_postMessage_with_blocks():
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()
    fake_blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*hello*"}}]

    assistant._deliver_response(
        response=fake_blocks,
        say=say, client=client, channel="C1", thread_ts="1.0",
    )

    assert client.chat_postMessage.called
    call_kwargs = client.chat_postMessage.call_args.kwargs
    assert call_kwargs.get("blocks") == fake_blocks
    assert call_kwargs.get("channel") == "C1"
    assert call_kwargs.get("thread_ts") == "1.0"
    say.assert_not_called()


def test_string_routed_to_say():
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()

    assistant._deliver_response(
        response="네, 알겠습니다.",
        say=say, client=client, channel="C1", thread_ts="1.0",
    )

    say.assert_called_once_with("네, 알겠습니다.")
    client.chat_postMessage.assert_not_called()


def test_unknown_type_falls_back_to_say_with_str_conversion():
    """Defensive: if response is something unexpected (e.g., dict), don't crash — coerce to str."""
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()

    assistant._deliver_response(
        response={"unexpected": "shape"},
        say=say, client=client, channel="C1", thread_ts="1.0",
    )

    say.assert_called_once()


def test_empty_list_falls_back_to_say():
    """An empty list shouldn't trigger chat_postMessage(blocks=[]) — that's a Slack API error."""
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()

    assistant._deliver_response(
        response=[],
        say=say, client=client, channel="C1", thread_ts="1.0",
    )

    # Either: empty list → coerce to say (silence), or skip both. Just don't crash and don't post empty blocks.
    if client.chat_postMessage.called:
        kwargs = client.chat_postMessage.call_args.kwargs
        assert kwargs.get("blocks") != []
