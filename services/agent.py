"""Agentic loop: Claude + Notion tools.

Each call to run() handles one user message. Within the call, Claude may
issue multiple tool_use blocks; we execute them, feed results back, and
loop until Claude produces a plain text response (stop_reason='end_turn')
or we hit the iteration cap.
"""

import os
from anthropic import Anthropic

from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS

_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

MODEL = "claude-sonnet-4-5"
MAX_TOKENS = 2048
MAX_ITERATIONS = 8
MAX_HISTORY = 20

# Per-thread conversation history. Keys are Slack thread_ts strings.
# In-memory only — Phase 4 replaces this with Redis.
THREAD_HISTORY: dict[str, list[dict]] = {}


def _extract_text(content_blocks) -> str:
    """Pull the text out of an Anthropic message's content blocks."""
    parts = []
    for block in content_blocks:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


def run(user_text: str, thread_ts: str) -> str:
    """Handle one user message in the given Slack thread. Returns reply text."""
    history = THREAD_HISTORY.get(thread_ts, [])
    messages = list(history) + [{"role": "user", "content": user_text}]

    resp = _client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT_KR,
        tools=NOTION_TOOLS,
        messages=list(messages),
    )
    # Persist (trimmed) history. The tool loop is added in Task 14.
    messages.append({"role": "assistant", "content": resp.content})
    THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
    return _extract_text(resp.content)
