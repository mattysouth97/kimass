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
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from listeners.assistant import register_assistant
from services.agent import run as agent_run


load_dotenv()
logging.basicConfig(level=logging.INFO)

app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)


# Channel @mention handler — outside the Assistant view, e.g. `@김비서 안녕`
@app.event("app_mention")
def handle_mention(event, say, logger):
    try:
        text = re.sub(r"<@[A-Z0-9]+>", "", event.get("text", "")).strip()
        if not text:
            say("안녕하세요, 무엇을 도와드릴까요?")
            return
        thread_ts = event.get("thread_ts") or event.get("ts", "")
        say(agent_run(user_text=text, thread_ts=thread_ts))
    except Exception as e:
        logger.exception(f"app_mention 핸들러 오류: {e}")
        say("죄송합니다, 처리 중 오류가 발생했습니다.")


if __name__ == "__main__":
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("🤖 김비서 시작...")
    handler.start()
