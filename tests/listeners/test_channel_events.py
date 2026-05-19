"""Tests for listeners.channel_events — the Bolt registration entry point
for channel-scope events (app_mention, file_shared, message:file_share).

The handlers themselves were moved out of app.py on 2026-05-19 (C4 in the
remaining-roadmap). These tests pin the registration shape so future
refactors can't silently de-register them.
"""

import re
from unittest.mock import MagicMock, patch

import pytest

from listeners.channel_events import (
    _MENTION_TOKEN_RE,
    register_channel_events,
)


def test_register_channel_events_attaches_three_handlers():
    """register_channel_events must call app.event(...) for the three
    channel-scope event names. If a future change drops one, the bot will
    silently stop responding in that surface — this test catches that."""
    app = MagicMock()
    register_channel_events(app)

    event_names = [c.args[0] for c in app.event.call_args_list]
    assert "app_mention" in event_names
    assert "file_shared" in event_names
    assert "message" in event_names


def test_mention_token_regex_strips_user_id():
    """The mention prefix `<@U12ABC>` must be removed before agent_run is
    invoked so the LLM doesn't see the literal token in user_text."""
    assert _MENTION_TOKEN_RE.sub("", "<@U12ABC> 안녕").strip() == "안녕"
    assert _MENTION_TOKEN_RE.sub("", "<@U12ABC> <@U34DEF> hi").strip() == "hi"
    assert _MENTION_TOKEN_RE.sub("", "no token here") == "no token here"


def test_app_mention_handler_empty_text_returns_greeting():
    """If a user @mentions the bot with no other text, respond with the
    Korean greeting instead of calling agent_run."""
    app = MagicMock()
    register_channel_events(app)

    # The first @app.event("app_mention") call's first arg captured by
    # MagicMock side-effect inspection. We re-extract the handler via
    # app.event.call_args_list -> the wrapped function arg.
    mention_handler = None
    for call in app.event.call_args_list:
        if call.args[0] == "app_mention":
            # The handler is wrapped: app.event returns a decorator. With
            # MagicMock, decorator(handler) just calls Mock(handler) and
            # records the handler as the first arg. To inspect, we exploit
            # that the decorator MUST have been called once with the fn.
            decorator_mock = app.event.return_value
            assert decorator_mock.call_args is not None
            mention_handler = decorator_mock.call_args.args[0]
            break

    # MagicMock's app.event returns a different mock per call, so the
    # above won't reliably get the right handler — drop down to a more
    # robust approach: register on a real-like recorder.
    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()

        def event(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_channel_events(_RecordingApp())
    say = MagicMock()
    logger = MagicMock()

    handlers["app_mention"](
        event={"text": "<@U1>", "channel": "C1", "ts": "1.0"},
        say=say,
        logger=logger,
    )

    say.assert_called_once_with("안녕하세요, 무엇을 도와드릴까요?")


def test_app_mention_handler_calls_agent_for_real_text():
    """When the mention has real text, agent_run is invoked with the
    stripped text and the say() callback receives the answer."""
    handlers = {}

    class _RecordingApp:
        client = MagicMock()

        def event(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_channel_events(_RecordingApp())
    say = MagicMock()
    logger = MagicMock()

    with patch("listeners.channel_events.agent_run", return_value="답변") as agent, \
         patch(
             "listeners.channel_events.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ):
        handlers["app_mention"](
            event={
                "text": "<@U1> BEMS 시장 알려줘",
                "channel": "C1",
                "ts": "100.0",
                "thread_ts": "100.0",
            },
            say=say,
            logger=logger,
        )

    agent.assert_called_once()
    call_kwargs = agent.call_args.kwargs
    assert call_kwargs["user_text"] == "BEMS 시장 알려줘"
    assert call_kwargs["thread_ts"] == "100.0"
    assert call_kwargs["channel_id"] == "C1"
    say.assert_called_once_with("답변")


def test_app_mention_handler_blocks_sentinel_suppresses_say():
    """When the agent posts Block Kit directly, the handler must NOT call
    say() — otherwise the user sees the question twice."""
    from services.agent import BLOCKS_POSTED_SENTINEL

    handlers = {}

    class _RecordingApp:
        client = MagicMock()

        def event(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_channel_events(_RecordingApp())
    say = MagicMock()
    logger = MagicMock()

    with patch(
            "listeners.channel_events.agent_run",
            return_value=BLOCKS_POSTED_SENTINEL,
        ), patch(
            "listeners.channel_events.run_with_heartbeat",
            side_effect=lambda s, f: f(),
        ):
        handlers["app_mention"](
            event={"text": "<@U1> question", "channel": "C1", "ts": "1.0"},
            say=say,
            logger=logger,
        )

    say.assert_not_called()
