"""Channel-scope Slack events (outside the DM Assistant view).

`app_mention`, `file_shared`, and `message:file_share` were previously
defined inline in app.py. They live here now so app.py stays at
entrypoint-glue size and the registration pattern is uniform with
register_assistant / register_approvals / register_questions.

The handlers' Korean responses and run_with_heartbeat behavior are
unchanged from the inline versions in app.py prior to this move.
"""

import re
from typing import Any

from services.agent import run as agent_run, BLOCKS_POSTED_SENTINEL
from services.slack_feedback import run_with_heartbeat


# Matches the Slack user-ID token that prefixes every @mention message body.
# E.g. "<@U12ABC> 안녕" → " 안녕" after substitution.
_MENTION_TOKEN_RE = re.compile(r"<@[A-Z0-9]+>")


def register_channel_events(app: Any) -> None:
    """Register all channel-scope event handlers on the given Bolt app.

    Three handlers:
      - app_mention      — `@김비서 …` in any channel
      - file_shared      — log only; RFP intake handles file uploads via DM
      - message          — log file_share subtype to silence unhandled-event warnings
    """

    @app.event("app_mention")
    def handle_mention(event, say, logger):
        try:
            text = _MENTION_TOKEN_RE.sub("", event.get("text", "")).strip()
            if not text:
                say("안녕하세요, 무엇을 도와드릴까요?")
                return
            thread_ts = event.get("thread_ts") or event.get("ts", "")
            # run_with_heartbeat posts a liveness ping if agent_run blocks past
            # ~25s, so a slow channel reply reads as "still working", not dead.
            answer = run_with_heartbeat(
                say,
                lambda: agent_run(
                    user_text=text,
                    thread_ts=thread_ts,
                    channel_id=event.get("channel"),
                    slack_client=app.client,
                ),
            )
            if answer == BLOCKS_POSTED_SENTINEL:
                return
            say(answer)
        except Exception as e:
            logger.exception(f"app_mention 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.")

    @app.event("file_shared")
    def handle_file_shared(event, logger):
        """Log file_shared events (channels). Actual RFP intake is handled in the
        Assistant DM flow via handle_user_message."""
        logger.info(
            f"file_shared event received: file_id={event.get('file_id')} "
            f"channel={event.get('channel_id')}"
        )

    @app.event("message")
    def handle_message_file_share(event, logger):
        """Log message subtype=file_share events to avoid unhandled-event warnings."""
        if event.get("subtype") == "file_share":
            logger.info(
                f"message file_share event: channel={event.get('channel')} "
                f"ts={event.get('ts')}"
            )
