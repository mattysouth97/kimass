"""김비서 Slack Bot entrypoint.

This file is intentionally tiny: it loads env vars, builds the Bolt App,
registers listeners, and binds the transport (Socket Mode today).

To move to HTTP transport later (production), replace the bottom block
with a SlackRequestHandler wired into Flask/FastAPI. Nothing else needs
to change.
"""

import logging
import os
import re
import sys

# Korean Windows consoles default to cp949, which can't encode emoji or some CJK
# extensions and crashes on print(). Force UTF-8 on stdout/stderr so log lines
# and emoji print on any platform; falls back to '?' for unencodable chars instead
# of raising.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

# CRITICAL: load_dotenv() must run BEFORE the local imports below.
# services/agent.py and services/notion.py construct API clients at module-import
# time via os.environ.get(...) — if .env isn't loaded yet, the clients are built
# with api_key=None and fail on first call with a confusing SDK error.
load_dotenv()

# Fail fast at startup instead of mid-conversation if any required env var is missing.
_required = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"]
_missing = [k for k in _required if not os.environ.get(k)]
if _missing:
    raise SystemExit(f"Missing required env vars in .env: {', '.join(_missing)}")

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from listeners.assistant import register_assistant
from listeners.approvals import register_approvals
from listeners.questions import register_questions
from services.agent import run as agent_run, BLOCKS_POSTED_SENTINEL
from services.slack_feedback import run_with_heartbeat


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)
register_approvals(app)
register_questions(app)


# Channel @mention handler — outside the Assistant view, e.g. `@김비서 안녕`
@app.event("app_mention")
def handle_mention(event, say, logger):
    try:
        text = re.sub(r"<@[A-Z0-9]+>", "", event.get("text", "")).strip()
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
    logger.info(f"file_shared event received: file_id={event.get('file_id')} channel={event.get('channel_id')}")


@app.event("message")
def handle_message_file_share(event, logger):
    """Log message subtype=file_share events to avoid unhandled-event warnings."""
    if event.get("subtype") == "file_share":
        logger.info(f"message file_share event: channel={event.get('channel')} ts={event.get('ts')}")


if __name__ == "__main__":
    # Friday 09:00 KST portfolio-digest cron. The lambda closes over
    # app.client so services/scheduler.py stays Slack-agnostic and
    # services/projects.py stays APScheduler-agnostic — they only meet here.
    # run_friday_cycle no-ops cleanly when KIMBISEO_DIGEST_CHANNEL_ID is unset.
    from services import scheduler as _scheduler_mod
    from services import projects as _projects_mod
    _friday_scheduler = _scheduler_mod.start_scheduler(
        lambda: _projects_mod.run_friday_cycle(app.client)
    )

    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("🤖 김비서 시작...")
    handler.start()
