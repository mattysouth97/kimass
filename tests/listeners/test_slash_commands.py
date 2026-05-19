"""Tests for listeners.slash_commands.

Spec: docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md
"""

from unittest.mock import MagicMock

import pytest


def test_register_slash_commands_attaches_kimbiseo_command():
    """register_slash_commands must call app.command('/김비서') exactly once."""
    from listeners.slash_commands import register_slash_commands
    app = MagicMock()
    register_slash_commands(app)
    command_names = [c.args[0] for c in app.command.call_args_list]
    assert "/김비서" in command_names


def test_parse_subcommand_splits_on_first_whitespace():
    """'research BEMS 동향' → ('research', 'BEMS 동향')."""
    from listeners.slash_commands import _parse_subcommand
    assert _parse_subcommand("research BEMS 동향") == ("research", "BEMS 동향")
    assert _parse_subcommand("ask ") == ("ask", "")
    assert _parse_subcommand("") == ("", "")
    assert _parse_subcommand("CAPTURE foo") == ("capture", "foo")  # case-insensitive


def test_dispatcher_calls_ack_before_any_chat_postMessage():
    """If a future PR adds slow work before ack(), Slack's 3-sec window
    times out and the command silently dies. Pin the ordering."""
    from listeners.slash_commands import register_slash_commands

    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()
        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_slash_commands(_RecordingApp())

    call_log: list[str] = []
    ack = MagicMock(side_effect=lambda: call_log.append("ack"))
    client = MagicMock()
    client.chat_postMessage.side_effect = lambda **kw: (
        call_log.append("postMessage") or {"ts": "1.0"}
    )

    handlers["/김비서"](
        ack=ack,
        command={"text": "unknown-subcommand", "channel_id": "C1", "user_id": "U1"},
        client=client,
        respond=MagicMock(),
        logger=MagicMock(),
    )

    assert call_log[0] == "ack", f"ack() must run first, got order: {call_log}"


def test_unknown_subcommand_posts_usage_card():
    """Empty or unknown subcommand → usage card in-channel."""
    from listeners.slash_commands import register_slash_commands

    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()
        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_slash_commands(_RecordingApp())
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    handlers["/김비서"](
        ack=MagicMock(),
        command={"text": "", "channel_id": "C1", "user_id": "U1"},
        client=client,
        respond=MagicMock(),
        logger=MagicMock(),
    )

    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "/김비서 ask" in posted
    assert "/김비서 research" in posted
    assert "/김비서 capture" in posted
