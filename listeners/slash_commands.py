"""Slack slash command handlers — Phase 2 surface expansion.

Three subcommands under one Slack slash command `/김비서`:
  - ask <q>       — quick KB-first answer (Flow A)
  - research <q>  — deep research via DR-B loop (Flow B)
  - capture <url|permalink|text>  — direct KMS capture (Flow C)

Spec: docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md

Module pattern mirrors listeners/channel_events.py (commit 90f5736):
register_slash_commands(app) attaches handlers; app.py calls it once.
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from services import web_fetch
from services.agent import (
    run as agent_run,
    BLOCKS_POSTED_SENTINEL,
    _sanitize_tool_error,
)
from services.notion_kb import kms_record_slack_thread
from services.slack_feedback import run_with_heartbeat
from slack_sdk.errors import SlackApiError

_log = logging.getLogger("kimbiseo.slash_commands")

_USAGE_TEXT = (
    "사용법:\n"
    "  /김비서 ask <질문>           빠른 KB-우선 답변\n"
    "  /김비서 research <질문>      딥리서치 (3-5분, KMS에 자동 기록)\n"
    "  /김비서 capture <URL|텍스트>  KMS에 캡처"
)


# Slack permalink shape: workspace.slack.com/archives/{C|D|G}<id>/p<16-digit-ts>
# Timestamp is always 10 seconds + 6 microseconds = 16 digits; the trailing $
# anchor ensures a 17+-digit string does not prefix-match, keeping the
# dotted-form conversion in _resolve_permalink_to_text safe.
# C = public channel, D = DM, G = private channel/mpim
_SLACK_PERMALINK_RE = re.compile(
    r"https://[a-zA-Z0-9.-]+\.slack\.com/archives/([CDG][A-Z0-9]+)/p(\d{16})$"
)
_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def _detect_capture_kind(input_text: str) -> tuple[str, str]:
    """Detect capture input kind: permalink → URL → text (in that order).

    Returns:
        (kind, normalized_input) where kind ∈ {"permalink", "url", "text"}.
        normalized_input is the stripped input ready for the next stage.
    """
    stripped = input_text.strip()
    if _SLACK_PERMALINK_RE.match(stripped):
        return ("permalink", stripped)
    if _URL_RE.match(stripped):
        return ("url", stripped)
    return ("text", stripped)


def _resolve_permalink_to_text(client: Any, permalink: str) -> dict | None:
    """Resolve a Slack permalink to {text, author_user_id, ts, channel_id}
    via conversations.history. Returns None on any access failure (caller
    falls through to URL kind per spec §5.3)."""
    m = _SLACK_PERMALINK_RE.match(permalink)
    if not m:
        return None
    channel_id = m.group(1)
    raw_ts = m.group(2)
    # Slack permalink ts is "1234567890123456" → "1234567890.123456"
    ts = f"{raw_ts[:-6]}.{raw_ts[-6:]}"
    try:
        resp = client.conversations_history(
            channel=channel_id,
            latest=ts,
            inclusive=True,
            limit=1,
        )
        msgs = resp.get("messages", [])
        if not msgs:
            return None
        msg = msgs[0]
        return {
            "text": msg.get("text", ""),
            "author_user_id": msg.get("user", ""),
            "ts": msg.get("ts", ts),
            "channel_id": channel_id,
        }
    except (SlackApiError, KeyError, AttributeError) as e:
        _log.warning(
            "_resolve_permalink_to_text failed: %s: %s",
            type(e).__name__, str(e)[:120],
        )
        return None


def _parse_subcommand(text: str) -> tuple[str, str]:
    """'research BEMS 동향' → ('research', 'BEMS 동향'). Case-insensitive."""
    parts = text.strip().split(None, 1)
    return (
        parts[0].lower() if parts else "",
        parts[1] if len(parts) > 1 else "",
    )


def _post_usage(client: Any, command: dict) -> None:
    """In-channel usage card."""
    client.chat_postMessage(
        channel=command["channel_id"],
        text=_USAGE_TEXT,
    )


def _sanitize(msg: str) -> str:
    """Redact tokens and URLs from an error string using the agent's redactor.

    Wraps _sanitize_tool_error (which expects an exception) so callers can
    pass a plain string without repeating the StubErr dance.
    """
    class _StubErr(Exception):
        pass

    result = _sanitize_tool_error("slash", _StubErr(msg))
    prefix = "Tool slash failed: "
    return result[len(prefix):] if result.startswith(prefix) else result


def _post_error(client: Any, command: dict, msg: str) -> None:
    """In-channel error reply. Passes msg through the agent's redactor so
    tokens/URLs don't leak to Slack."""
    client.chat_postMessage(channel=command["channel_id"], text=_sanitize(msg))


def _run_agent_in_thread(
    client: Any,
    command: dict,
    *,
    user_text: str,
    ack_text: str,
) -> None:
    """Shared agent-loop runner for /ask and /research.

    Posts an ack bubble, captures its ts as the new thread_ts, runs
    agent.run() under heartbeat protection, and posts the final answer
    in the thread (unless BLOCKS_POSTED_SENTINEL says Block Kit was
    already emitted directly to the thread).
    """
    resp = client.chat_postMessage(
        channel=command["channel_id"],
        text=ack_text,
    )
    thread_ts = resp["ts"]

    def _say_in_thread(msg: str) -> None:
        client.chat_postMessage(
            channel=command["channel_id"], thread_ts=thread_ts, text=msg
        )

    answer = run_with_heartbeat(
        _say_in_thread,
        lambda: agent_run(
            user_text=user_text,
            thread_ts=thread_ts,
            channel_id=command["channel_id"],
            slack_client=client,
            user_id=command["user_id"],
        ),
    )

    if answer != BLOCKS_POSTED_SENTINEL:
        client.chat_postMessage(
            channel=command["channel_id"], thread_ts=thread_ts, text=answer
        )


def _derive_title(text: str, max_chars: int = 80) -> str:
    """First non-empty line of text, truncated. Falls back to '캡처' if empty."""
    for line in text.split("\n"):
        cleaned = line.strip()
        if cleaned:
            return cleaned[:max_chars]
    return "캡처"


def _build_capture_body(kind: str, source: str, text: str) -> list[dict]:
    """Build Notion blocks for a capture: source section + raw notes section."""
    blocks: list[dict] = [
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "Source"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": source}}]},
        },
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": f"Raw Notes ({kind})"}}]},
        },
    ]
    # Text may be long; chunk into 1900-char paragraphs (Notion's rich_text limit
    # is 2000 chars per content block; 1900 leaves slack for safe chunking).
    chunk_size = 1900
    for i in range(0, len(text), chunk_size):
        chunk = text[i : i + chunk_size]
        blocks.append({
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": chunk}}]},
        })
    return blocks


def _handle_capture(client: Any, command: dict, args: str, logger) -> None:
    """Flow C: direct KMS capture of a URL, Slack permalink, or raw text."""
    if not args.strip():
        _post_error(client, command, "❌ 입력이 필요합니다. 예: `/김비서 capture <URL 또는 텍스트>`")
        return

    kind, normalized = _detect_capture_kind(args)

    # Resolve input to (text, author_id, original_link) per kind.
    text: str
    author_id: str
    original_link: str

    if kind == "permalink":
        resolved = _resolve_permalink_to_text(client, normalized)
        if resolved is not None:
            text = resolved["text"]
            author_id = resolved["author_user_id"] or command["user_id"]
            original_link = normalized
        else:
            # Cascade: fall through to URL kind per spec §5.3 / §7 case #8
            kind = "url"

    if kind == "url":
        # max_chars=5000 caps content to keep _build_capture_body chunking
        # (1900 chars/paragraph) under Notion's ~100-block-per-write limit.
        try:
            result = web_fetch.fetch(normalized, max_chars=5000)
            text = result["text"]
            original_link = normalized
            author_id = command["user_id"]
        except (RuntimeError, ValueError) as e:
            # Sanitize THEN truncate — slicing first could cut mid-token and
            # leak the prefix past the redactor's regex match.
            sanitized = _sanitize(str(e))[:200]
            client.chat_postMessage(
                channel=command["channel_id"],
                text=f"❌ URL 가져오기 실패: {sanitized} — KMS에 저장하지 않았습니다.",
            )
            return
    elif kind == "text":
        text = normalized
        author_id = command["user_id"]
        original_link = ""

    resp = client.chat_postMessage(
        channel=command["channel_id"],
        text="📎 캡처 중…",
    )
    thread_ts = resp["ts"]

    body_blocks = _build_capture_body(
        kind=kind,
        source=original_link or "(직접 입력)",
        text=text,
    )

    # Include 김비서 as a participant on every KMS capture for uniformity
    # with kms_record_research_session (services/notion_kb.py:285-288).
    participants = sorted({author_id, command["user_id"], "김비서"})

    try:
        page = kms_record_slack_thread(
            name=_derive_title(text, max_chars=80),
            participants=participants,
            date=datetime.now(timezone.utc),
            original_link=original_link,
            body_blocks=body_blocks,
            triggered_by=command["user_id"],
        )
    except Exception as e:
        # Post the error in-thread so it lands under the "📎 캡처 중…" ack
        # instead of polluting the channel root via the outer handler.
        # Sanitize THEN truncate — slicing first could cut mid-token and
        # leak the prefix past the redactor's regex match.
        sanitized = _sanitize(str(e))[:200]
        client.chat_postMessage(
            channel=command["channel_id"],
            thread_ts=thread_ts,
            text=f"❌ KMS 저장 실패: {sanitized}",
        )
        return

    client.chat_postMessage(
        channel=command["channel_id"],
        thread_ts=thread_ts,
        text=f"✅ KMS에 저장 완료\n📄 <{page.url}|{page.name}>",
    )


def _handle_ask(client: Any, command: dict, args: str, logger) -> None:
    """Flow A: quick KB-first answer."""
    if not args.strip():
        _post_error(client, command, "❌ 질문 인자가 필요합니다. 예: `/김비서 ask BEMS 시장 동향`")
        return

    _run_agent_in_thread(
        client, command,
        user_text=args,
        ack_text=f"💬 <@{command['user_id']}>의 질문을 처리 중…\n> {args}",
    )


def _handle_research(client: Any, command: dict, args: str, logger) -> None:
    """Flow B: deep research via DR-B loop.

    user_text uses the literal /김비서 research <주제> trigger string that
    prompts/system_kr.py:447 recognizes as a tier='deep' trigger. Reusing
    the existing trigger keeps the prompt logic centralized.
    """
    if not args.strip():
        _post_error(client, command, "❌ 질문 인자가 필요합니다. 예: `/김비서 research BEMS 시장 동향`")
        return

    _run_agent_in_thread(
        client, command,
        user_text=f"/김비서 research {args}",
        ack_text=(
            f"🔍 <@{command['user_id']}>의 깊이 조사 시작…\n"
            f"> {args}\n예상 3-5분."
        ),
    )


def register_slash_commands(app: Any) -> None:
    """Attach the /김비서 handler to a Bolt app.

    Uniform with register_assistant / register_approvals / register_questions
    / register_channel_events.
    """

    @app.command("/김비서")
    def handle_kimbiseo_command(ack, command, client, respond, logger):
        # MUST be line 1: Slack's 3-sec ack window is hard physics.
        ack()
        started = time.perf_counter()
        subcommand, args = _parse_subcommand(command.get("text", ""))
        outcome = "ok"
        try:
            if subcommand == "ask":
                _handle_ask(client, command, args, logger)
            elif subcommand == "research":
                _handle_research(client, command, args, logger)
            elif subcommand == "capture":
                _handle_capture(client, command, args, logger)
            else:
                _post_usage(client, command)
                outcome = "usage"
        except Exception:
            outcome = "error"
            logger.exception("slash command failure")
            _post_error(client, command, "❌ 처리 중 오류가 발생했습니다.")
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            _log.info(
                "slash command %s: channel=%s user=%s args=%r duration_ms=%d outcome=%s",
                subcommand or "(none)",
                command.get("channel_id", ""),
                command.get("user_id", ""),
                (args or "")[:120],
                duration_ms,
                outcome,
            )
