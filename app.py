"""김비서 Slack Bot entrypoint.

This file is intentionally tiny: it loads env vars, builds the Bolt App,
registers listeners, and binds the transport (Socket Mode today).

To move to HTTP transport later (production), replace the bottom block
with a SlackRequestHandler wired into Flask/FastAPI. Nothing else needs
to change.
"""

import logging
import os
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
from listeners.channel_events import register_channel_events
from listeners.slash_commands import register_slash_commands


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)
register_approvals(app)
register_questions(app)
register_channel_events(app)
register_slash_commands(app)


if __name__ == "__main__":
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("🤖 김비서 시작...")
    handler.start()
