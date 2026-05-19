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
from typing import Any

_log = logging.getLogger("kimbiseo.slash_commands")

_USAGE_TEXT = (
    "사용법:\n"
    "  /김비서 ask <질문>           빠른 KB-우선 답변\n"
    "  /김비서 research <질문>      딥리서치 (3-5분, KMS에 자동 기록)\n"
    "  /김비서 capture <URL|텍스트>  KMS에 캡처"
)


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


def register_slash_commands(app: Any) -> None:
    """Attach the /김비서 handler to a Bolt app.

    Uniform with register_assistant / register_approvals / register_questions
    / register_channel_events.
    """

    @app.command("/김비서")
    def handle_kimbiseo_command(ack, command, client, respond, logger):
        # MUST be line 1: Slack's 3-sec ack window is hard physics.
        ack()
        subcommand, args = _parse_subcommand(command.get("text", ""))
        if subcommand not in {"ask", "research", "capture"}:
            _post_usage(client, command)
            return
        # Subsequent tasks add: _handle_ask, _handle_research, _handle_capture
        _post_usage(client, command)
