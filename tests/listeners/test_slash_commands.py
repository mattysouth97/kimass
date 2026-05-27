"""Tests for listeners.slash_commands.

Spec: docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md
"""

from typing import Any, Callable
from unittest.mock import MagicMock, patch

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

    handlers: dict[str, Callable[..., Any]] = {}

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

    handlers: dict[str, Callable[..., Any]] = {}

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


# Reusable fixture-helper for tasks 2-10
def _make_handler() -> Callable[..., Any]:
    """Create a fresh handler dict via the _RecordingApp pattern."""
    from listeners.slash_commands import register_slash_commands

    handlers: dict[str, Callable[..., Any]] = {}

    class _RecordingApp:
        client = MagicMock()

        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn

            return _decorator

    register_slash_commands(_RecordingApp())
    return handlers["/김비서"]


def test_ask_posts_thread_root_then_calls_agent_run():
    """ask handler: post ack bubble → capture ts → agent.run with that ts."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1234.5678"}

    with patch("listeners.slash_commands.agent_run", return_value="답변") as agent, \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ):
        handler(
            ack=MagicMock(),
            command={"text": "ask BEMS 시장 동향", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_called_once()
    kwargs = agent.call_args.kwargs
    assert kwargs["user_text"] == "BEMS 시장 동향"
    assert kwargs["thread_ts"] == "1234.5678"
    assert kwargs["channel_id"] == "C1"
    assert kwargs["user_id"] == "U1"

    # Two chat_postMessage calls: the ack bubble + the final answer
    assert client.chat_postMessage.call_count == 2
    final_call = client.chat_postMessage.call_args_list[1]
    assert final_call.kwargs["thread_ts"] == "1234.5678"
    assert final_call.kwargs["text"] == "답변"


def test_ask_with_empty_args_posts_error_not_agent_call():
    """`/김비서 ask` with no question is a usage error, not an agent call."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run") as agent:
        handler(
            ack=MagicMock(),
            command={"text": "ask", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_not_called()
    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "질문" in posted  # Korean error message mentions "question"


def test_ask_blocks_sentinel_suppresses_final_post():
    """If the agent posted Block Kit directly (BLOCKS_POSTED_SENTINEL),
    the handler must NOT post a final answer — would duplicate the prompt."""
    from services.agent import BLOCKS_POSTED_SENTINEL

    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.agent_run",
        return_value=BLOCKS_POSTED_SENTINEL,
    ), patch(
        "listeners.slash_commands.run_with_heartbeat",
        side_effect=lambda s, f: f(),
    ):
        handler(
            ack=MagicMock(),
            command={"text": "ask 질문", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # Only the ack bubble — no final answer post
    assert client.chat_postMessage.call_count == 1


def test_research_prepends_slash_command_string_to_user_text():
    """user_text must be the literal '/김비서 research <args>' string so
    the system prompt at prompts/system_kr.py:447 recognizes it as
    tier='deep' trigger."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "9.9"}

    with patch("listeners.slash_commands.agent_run", return_value="답변") as agent, \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ):
        handler(
            ack=MagicMock(),
            command={"text": "research BEMS 동향", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    assert agent.call_args.kwargs["user_text"] == "/김비서 research BEMS 동향"
    # Ack bubble should mention 3-5 min expectation
    first_post = client.chat_postMessage.call_args_list[0].kwargs["text"]
    assert "3-5분" in first_post


def test_research_with_empty_args_posts_error():
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run") as agent:
        handler(
            ack=MagicMock(),
            command={"text": "research", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_not_called()


def test_research_trigger_string_appears_verbatim_in_system_prompt():
    """Drift guard: the literal '/김비서 research' string is hardcoded in
    two places — listeners/slash_commands.py (the user_text the handler
    constructs) and the research capability prompt section (the trigger
    phrase that routes the agent to tier='deep'). If either drifts, the
    slash command silently degrades to tier='normal' with no other test
    failure.

    This test fails fast if the trigger string disappears from the system
    prompt — surfacing the drift before it ships.
    """
    from config import Config
    from prompts.capabilities import registry
    prompt = registry.build_system_prompt(registry.active_capabilities(Config()))
    assert "/김비서 research" in prompt, (
        "The '/김비서 research' trigger string was removed from the research "
        "capability prompt section (prompts/capabilities/research.py). "
        "listeners/slash_commands.py::_handle_research relies on it for tier='deep' "
        "routing. Restore it or update both sides together."
    )


@pytest.mark.parametrize("input_text, expected_kind", [
    ("https://workspace.slack.com/archives/C123/p1234567890123456", "permalink"),
    ("https://workspace.slack.com/archives/D123/p1234567890123456", "permalink"),  # DM channel
    ("https://workspace.slack.com/archives/G123/p1234567890123456", "permalink"),  # group
    ("https://example.com/article", "url"),
    ("http://example.com/", "url"),
    ("https://workspace.slack.com/archives/missing-format", "url"),  # malformed Slack URL
    ("그냥 메모하고 싶은 텍스트", "text"),
    ("", "text"),  # empty
    ("not a url either", "text"),
])
def test_detect_capture_kind(input_text, expected_kind):
    from listeners.slash_commands import _detect_capture_kind
    kind, _ = _detect_capture_kind(input_text)
    assert kind == expected_kind


def test_capture_text_writes_to_kms_with_correct_payload():
    """Text-kind capture: 'memo this' → KMS page with source=user, no original_link."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "5.5"}

    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-abc"
    fake_page.name = "메모 일부..."

    with patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture 회의에서 나온 BEMS 시장 메모",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    kms.assert_called_once()
    kwargs = kms.call_args.kwargs
    assert kwargs["original_link"] == ""  # text-kind has no source link
    assert "U1" in kwargs["participants"]
    assert "김비서" in kwargs["participants"]
    assert kwargs["triggered_by"] == "U1"
    # body_blocks must be non-empty
    assert len(kwargs["body_blocks"]) > 0

    # Two messages: "캡처 중…" then "✅ KMS에 저장 완료" with Notion link
    assert client.chat_postMessage.call_count == 2
    receipt = client.chat_postMessage.call_args_list[1].kwargs["text"]
    assert "https://notion.so/page-abc" in receipt
    assert "✅" in receipt


def test_capture_kms_write_failure_posts_error_in_thread():
    """If kms_record_slack_thread raises, the error must be posted
    THREADED under the ack bubble, not at channel root."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "6.6"}

    with patch(
        "listeners.slash_commands.kms_record_slack_thread",
        side_effect=RuntimeError("notion 500"),
    ):
        handler(
            ack=MagicMock(),
            command={"text": "capture some memo", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # Exactly 2 posts: ack at root, error in thread
    assert client.chat_postMessage.call_count == 2
    error_call = client.chat_postMessage.call_args_list[1]
    assert error_call.kwargs.get("thread_ts") == "6.6"
    assert "❌" in error_call.kwargs["text"]
    assert "KMS 저장 실패" in error_call.kwargs["text"]


def test_capture_url_fetches_then_writes_kms():
    """URL kind: web_fetch.fetch → text + title → KMS page with original_link."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "7.7"}
    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-xyz"
    fake_page.name = "Korea — Wikipedia"

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        return_value={
            "url": "https://en.wikipedia.org/wiki/Korea",
            "text": "Korea is a region in East Asia...",
            "title": "Korea — Wikipedia",
            "status": 200,
            "content_type": "text/html",
            "truncated": False,
        },
    ) as fetch, patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://en.wikipedia.org/wiki/Korea",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    fetch.assert_called_once_with("https://en.wikipedia.org/wiki/Korea", max_chars=5000)
    kms_kwargs = kms.call_args.kwargs
    assert kms_kwargs["original_link"] == "https://en.wikipedia.org/wiki/Korea"
    # Body should include the fetched text
    body_text_content = " ".join(
        b["paragraph"]["rich_text"][0]["text"]["content"]
        for b in kms_kwargs["body_blocks"]
        if b["type"] == "paragraph"
    )
    assert "Korea is a region" in body_text_content


def test_capture_url_fetch_failure_posts_error_and_skips_kms_write():
    """If web_fetch raises, post a sanitized error and do NOT write KMS."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("403 forbidden"),
    ), patch(
        "listeners.slash_commands.kms_record_slack_thread",
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://denied.example.com/secret",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    kms.assert_not_called()
    error_post = client.chat_postMessage.call_args.kwargs["text"]
    assert "❌" in error_post
    assert "URL 가져오기 실패" in error_post


def test_capture_permalink_resolves_via_conversations_history():
    """Permalink kind: conversations.history → text + author_user_id."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "8.8"}
    client.conversations_history.return_value = {
        "ok": True,
        "messages": [{
            "text": "회의 결정사항: BEMS 시장 진입 결정",
            "user": "U999",
            "ts": "1234567890.123456",
        }],
    }
    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-perm"
    fake_page.name = "회의 결정사항..."

    with patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://workspace.slack.com/archives/C123ABC/p1234567890123456",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # conversations.history was called with the right channel + ts
    client.conversations_history.assert_called_once()
    hist_kwargs = client.conversations_history.call_args.kwargs
    assert hist_kwargs["channel"] == "C123ABC"
    assert hist_kwargs["latest"] == "1234567890.123456"
    assert hist_kwargs["inclusive"] is True
    assert hist_kwargs["limit"] == 1

    # KMS write: original author included in participants; original_link is the permalink
    kms_kwargs = kms.call_args.kwargs
    assert "U999" in kms_kwargs["participants"]
    assert "U1" in kms_kwargs["participants"]
    assert kms_kwargs["original_link"].endswith("/p1234567890123456")


def test_capture_permalink_resolve_failure_falls_through_to_url_kind():
    """If conversations.history fails (missing scope, etc.), the handler
    falls through to URL kind. The URL fetch will then fail (Slack URLs
    aren't public web-fetchable), producing a clear error message."""
    from slack_sdk.errors import SlackApiError

    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}
    client.conversations_history.side_effect = SlackApiError(
        "missing_scope",
        {"error": "missing_scope", "needed": "channels:history"},
    )

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("Slack URLs require auth"),
    ) as fetch, patch(
        "listeners.slash_commands.kms_record_slack_thread",
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://workspace.slack.com/archives/C123/p1234567890123456",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # Fell through: web_fetch was tried (and failed); KMS NOT written
    fetch.assert_called_once()
    kms.assert_not_called()
    # User sees a clear error
    error_post = client.chat_postMessage.call_args.kwargs["text"]
    assert "❌" in error_post


def test_permalink_regex_rejects_non_16_digit_timestamps():
    """The permalink regex requires exactly 16-digit timestamps to keep
    the ts slice in _resolve_permalink_to_text safe."""
    from listeners.slash_commands import _SLACK_PERMALINK_RE
    # Valid 16-digit timestamp matches
    assert _SLACK_PERMALINK_RE.match(
        "https://w.slack.com/archives/C1/p1234567890123456"
    )
    # Short timestamp does NOT match
    assert _SLACK_PERMALINK_RE.match(
        "https://w.slack.com/archives/C1/p123"
    ) is None
    # Wrong-length 17-digit also does NOT match
    assert _SLACK_PERMALINK_RE.match(
        "https://w.slack.com/archives/C1/p12345678901234567"
    ) is None


def test_url_fetch_failure_redacts_secrets_in_error_message():
    """A fetch failure that surfaces a Notion-token-shaped string must NOT
    appear unredacted in the Slack-posted error. Reuses the agent's
    _sanitize_tool_error redactor."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("403 ntn_secret_abc123 unauthorized"),
    ):
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://api.example.com/x",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "ntn_secret_abc123" not in posted


def test_structured_log_line_emitted_per_invocation(caplog):
    """Each invocation should emit one INFO log line with structured fields."""
    import logging
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run", return_value="답변"), \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ), caplog.at_level(logging.INFO, logger="kimbiseo.slash_commands"):
        handler(
            ack=MagicMock(),
            command={"text": "ask hello", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    matching = [
        r for r in caplog.records
        if "slash command" in r.getMessage() and "ask" in r.getMessage()
    ]
    assert len(matching) == 1, [r.getMessage() for r in caplog.records]
    msg = matching[0].getMessage()
    assert "outcome=ok" in msg
    assert "channel=C1" in msg
    assert "user=U1" in msg


def test_capture_url_failure_redacts_token_even_across_truncation_boundary():
    """Regression: tokens that span the 200-char truncation boundary must
    still be redacted. Sanitize THEN truncate, not slice THEN sanitize."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    # Construct an error message where a Notion token lands at char 195-220
    # — after the 200-char slice, but BEFORE if we sanitize first.
    padding = "x" * 190
    error_msg = f"403 forbidden: {padding} ntn_secret_abc123def456ghi789"

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError(error_msg),
    ):
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://api.example.com/x",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    posted = client.chat_postMessage.call_args.kwargs["text"]
    # Even though the token would land at the truncation boundary, the
    # token prefix MUST NOT appear in the posted message.
    assert "ntn_secret_a" not in posted, posted
    assert "ntn_secret" not in posted, posted
