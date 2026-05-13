"""Agentic loop: Claude + Notion tools.

Each call to run() handles one user message. Within the call, Claude may
issue multiple tool_use blocks; we execute them, feed results back, and
loop until Claude produces a plain text response (stop_reason='end_turn')
or we hit the iteration cap.
"""

import logging
import os
import time
from anthropic import Anthropic

from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS
from services import notion, g2b
import json

_log = logging.getLogger("kimbiseo.agent")
_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

MODEL = "claude-sonnet-4-5"
MAX_TOKENS = 2048
MAX_ITERATIONS = 8
MAX_HISTORY = 20

# Special tool name that short-circuits the agentic loop: Claude uses it to
# pause and ask the user a clarifying question. The loop returns the question
# text to Slack and waits for the user's next message to resume.
ASK_USER_TOOL = "ask_user_question"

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
    """Handle one user message in the given Slack thread.

    Loops up to MAX_ITERATIONS, executing tool_use blocks each iteration.
    On the final iteration `tools` is dropped so Claude must produce text.
    """
    run_started = time.perf_counter()
    _log.info(f"agent.run START thread={thread_ts[:10]}… text={user_text[:60]!r}")
    history = THREAD_HISTORY.get(thread_ts, [])
    messages = list(history) + [{"role": "user", "content": user_text}]

    final_resp = None
    for iteration in range(MAX_ITERATIONS):
        is_last = iteration == MAX_ITERATIONS - 1
        kwargs = {
            "model": MODEL,
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT_KR,
            "messages": list(messages),    # shallow copy for test-stability
        }
        if not is_last:
            kwargs["tools"] = NOTION_TOOLS

        anthropic_started = time.perf_counter()
        resp = _client.messages.create(**kwargs)
        anthropic_ms = (time.perf_counter() - anthropic_started) * 1000
        _log.info(f"  iter={iteration} anthropic={anthropic_ms:.0f}ms stop={resp.stop_reason}")
        messages.append({"role": "assistant", "content": resp.content})
        final_resp = resp

        if resp.stop_reason != "tool_use":
            break

        tool_blocks = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]

        # If Claude wants to ask the user a clarifying question, short-circuit:
        # return the question to Slack now and resume on the next user message.
        # We MUST emit a synthetic tool_result for every tool_use in this assistant
        # message — Anthropic's API rejects an assistant tool_use without a paired
        # tool_result on the next turn.
        ask_blocks = [b for b in tool_blocks if b.name == ASK_USER_TOOL]
        if ask_blocks:
            placeholder_results = [
                {
                    "type": "tool_result",
                    "tool_use_id": b.id,
                    "content": (
                        "사용자에게 질문 전달됨. 답변은 다음 메시지로 도착합니다."
                        if b.name == ASK_USER_TOOL
                        else f"보류됨: {b.name} 호출은 사용자 답변 후 다시 평가하세요."
                    ),
                }
                for b in tool_blocks
            ]
            messages.append({"role": "user", "content": placeholder_results})
            THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
            return ask_blocks[0].input["question"]

        tool_results = [_execute_tool(b) for b in tool_blocks]
        messages.append({"role": "user", "content": tool_results})

    THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
    total_ms = (time.perf_counter() - run_started) * 1000
    _log.info(f"agent.run END thread={thread_ts[:10]}… total={total_ms:.0f}ms")
    return _extract_text(final_resp.content)


_TOOL_DISPATCH = {
    "notion_search":                 lambda inp: notion.search(**inp),
    "notion_read_page":              lambda inp: notion.read_page(**inp),
    "notion_create_page":            lambda inp: notion.create_page(**inp),
    "notion_append_blocks":          lambda inp: notion.append_blocks(**inp),
    "g2b_search_bids":               lambda inp: g2b.search_bids(**inp),
    "notion_query_database":         lambda inp: notion.query_database(**inp),
    "notion_update_page_properties": lambda inp: notion.update_page_properties(**inp),
}


def _execute_tool(tool_use_block) -> dict:
    """Run one tool_use block, return a tool_result block payload.

    Errors are captured as tool_result with is_error=True so Claude can
    apologize or retry instead of crashing the loop."""
    name = tool_use_block.name
    tool_use_id = tool_use_block.id
    handler = _TOOL_DISPATCH.get(name)

    if handler is None:
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": f"Unknown tool: {name}",
            "is_error": True,
        }

    started = time.perf_counter()
    try:
        result = handler(tool_use_block.input)
        elapsed_ms = (time.perf_counter() - started) * 1000
        _log.info(f"    tool {name} OK in {elapsed_ms:.0f}ms")
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": json.dumps(result, ensure_ascii=False, default=str),
        }
    except Exception as e:
        elapsed_ms = (time.perf_counter() - started) * 1000
        _log.warning(f"    tool {name} FAILED in {elapsed_ms:.0f}ms: {type(e).__name__}: {e}")
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": f"Tool {name} failed: {e}",
            "is_error": True,
        }
