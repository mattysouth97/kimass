"""Agentic loop: Claude + Notion tools.

Each call to run() handles one user message. Within the call, Claude may
issue multiple tool_use blocks; we execute them, feed results back, and
loop until Claude produces a plain text response (stop_reason='end_turn')
or we hit the iteration cap.
"""

import logging
import os
import re
import time
from typing import Callable
from anthropic import Anthropic

from prompts.agents.planning_agent import PLANNING_AGENT_PROFILE
from prompts.agents.design_agent import DESIGN_AGENT_PROFILE
from services import notion, g2b, manus, web_search, web_fetch
from services.agent_router import classify as _classify_agent
from services.run_budget import RunBudget
from services.run_context import RunContext
from services.thread_state import STORE, ThreadStateStore
import json

_URL_RE = re.compile(r"https?://\S+")
_TOKEN_RE = re.compile(
    r"\b(?:xoxb-|xapp-|ntn_|sk-ant-|secret_)[A-Za-z0-9_-]+"
)


def _sanitize_tool_error(name: str, exc: BaseException) -> str:
    """Return a sanitized error message with URLs and tokens redacted."""
    msg = str(exc)
    msg = _URL_RE.sub("[url-redacted]", msg)
    msg = _TOKEN_RE.sub("[token-redacted]", msg)
    return f"Tool {name} failed: {msg}"

_log = logging.getLogger("kimbiseo.agent")
_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

MODEL = "claude-sonnet-4-5"
MODEL_RFP_WRITER = "claude-opus-4-7"
MAX_TOKENS = 2048
MAX_ITERATIONS = 8


def _select_model() -> str:
    """Pick the Anthropic model based on the active RFP mode.

    Writer mode uses Opus 4.7 to match the original Korean RFP Writer
    agent's design; autonomous and legacy modes use Sonnet 4.5.
    """
    if os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1":
        return MODEL_RFP_WRITER
    return MODEL

# Special tool name that short-circuits the agentic loop: Claude uses it to
# pause and ask the user a clarifying question. The loop returns the question
# text to Slack and waits for the user's next message to resume.
ASK_USER_TOOL = "ask_user_question"

def _extract_text(content_blocks) -> str:
    """Pull the text out of an Anthropic message's content blocks."""
    parts = []
    for block in content_blocks:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


def run(
    user_text: str,
    thread_ts: str,
    channel_id: str | None = None,
    slack_client=None,
    store: ThreadStateStore | None = None,
) -> str:
    """Handle one user message in the given Slack thread.

    Loops up to MAX_ITERATIONS, executing tool_use blocks each iteration.
    On the final iteration `tools` is dropped so Claude must produce text.

    Args:
        user_text: The user's message text.
        thread_ts: Slack thread timestamp (used as history key).
        channel_id: Slack channel ID; required for channel-aware tools.
        slack_client: slack_sdk.WebClient instance; required for channel-aware tools.
        store: ThreadStateStore to use; defaults to the module-level STORE singleton.
    """
    run_started = time.perf_counter()
    _log.info(f"agent.run START thread={thread_ts[:10]}… text={user_text[:60]!r}")

    if store is None:
        store = STORE

    profile_name = _classify_agent(user_text)
    profile = PLANNING_AGENT_PROFILE if profile_name == "planning" else DESIGN_AGENT_PROFILE
    _log.info(f"  agent profile selected: {profile_name}")

    ctx = RunContext(
        thread_ts=thread_ts,
        channel_id=channel_id,
        slack_client=slack_client,
        budget=RunBudget(),
    )
    dispatch = _build_dispatch(ctx)

    history = store.get_history(thread_ts)
    messages = list(history) + [{"role": "user", "content": user_text}]

    final_resp = None
    for iteration in range(MAX_ITERATIONS):
        is_last = iteration == MAX_ITERATIONS - 1
        kwargs = {
            "model": _select_model(),
            "max_tokens": MAX_TOKENS,
            "system": profile["system_prompt"],
            "messages": list(messages),    # shallow copy for test-stability
        }
        if not is_last:
            kwargs["tools"] = profile["tools"]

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
            store.set_history(thread_ts, messages)
            return ask_blocks[0].input["question"]

        tool_results = [_execute_tool(b, dispatch) for b in tool_blocks]
        messages.append({"role": "user", "content": tool_results})

    store.set_history(thread_ts, messages)
    total_ms = (time.perf_counter() - run_started) * 1000
    _log.info(f"agent.run END thread={thread_ts[:10]}… total={total_ms:.0f}ms")
    return _extract_text(final_resp.content)


def _raising_stub(name: str) -> Callable:
    """Return a callable that raises RuntimeError when invoked.

    Used for channel-aware tools when channel_id or slack_client is absent
    from ctx. Raises immediately on call (not on construction) so that
    _build_dispatch() can always construct a complete dispatch dict.
    """
    def _raise(*args, **kwargs):
        raise RuntimeError(
            f"{name} requires channel_id in ctx; "
            "use _build_dispatch(ctx) with a valid channel_id, not None"
        )
    return _raise


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    """Build the tool dispatch dict for this run.

    Pure tools (no channel context needed) are always wired.
    Channel-aware tools are wired when ctx contains both channel_id and
    slack_client; otherwise a raising stub is registered so dispatch lookup
    always succeeds but the tool raises on invocation.

    The ask_user_question tool is handled by the short-circuit in run() —
    it is NOT added to this dispatch.
    """
    channel_id = ctx.channel_id
    thread_ts = ctx.thread_ts
    slack_client = ctx.slack_client

    # Pure tools (no ctx needed) — always wired
    dispatch: dict[str, Callable] = {
        "notion_search":                 lambda inp: notion.search(**inp),
        "notion_read_page":              lambda inp: notion.read_page(**inp),
        "notion_create_page":            lambda inp: notion.create_page(**inp),
        "notion_append_blocks":          lambda inp: notion.append_blocks(**inp),
        "g2b_search_bids":               lambda inp: g2b.search_bids(**inp),
        "notion_query_database":         lambda inp: notion.query_database(**inp),
        "notion_update_page_properties": lambda inp: notion.update_page_properties(**inp),
        "notion_archive_page":           lambda inp: notion.archive_page(**inp),
        "web_search":                    lambda inp: web_search.web_search(**inp),
        "web_fetch":                     lambda inp: web_fetch.fetch(**inp),
        "delegate_to_manus":             lambda inp: manus.delegate_task(**inp),
    }

    # Either RFP mode (autonomous) or Writer mode (interactive) registers the same 4 RFP tools.
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1" or os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1":
        from services import slack_history as _slack_history_mod
        from services import rfp_extract as _rfp_extract_mod
        from services import propose_pipeline as _propose_pipeline_mod
        from services import slack_upload as _slack_upload_mod

        dispatch["extract_rfp"] = lambda inp: _rfp_extract_mod.extract_rfp(**inp)

        dispatch["compose_hwpx_draft"] = (
            lambda inp: _propose_pipeline_mod.compose_hwp_draft(
                intake=inp.get("intake", inp), ctx=ctx
            )
        )

        # Channel-aware tools: wire raising stubs if channel_id or slack_client absent
        if channel_id and slack_client is not None:
            # Capture channel_id/thread_ts/slack_client in closure variables
            _ch = channel_id
            _ts = thread_ts
            _wc = slack_client

            dispatch["slack_search_history"] = (
                lambda inp: _slack_history_mod.search_thread_history(
                    client=_wc, **inp
                )
            )
            dispatch["upload_hwpx_to_thread"] = (
                lambda inp: _slack_upload_mod.upload_hwpx_to_thread(
                    channel=_ch,
                    thread_ts=_ts,
                    hwpx_path=inp["hwpx_path"],
                    title=inp.get("title"),
                    client=_wc,
                )
            )
        else:
            dispatch["slack_search_history"] = _raising_stub("slack_search_history")
            dispatch["upload_hwpx_to_thread"] = _raising_stub("upload_hwpx_to_thread")

    return dispatch


def _execute_tool(tool_use_block, dispatch: dict) -> dict:
    """Run one tool_use block, return a tool_result block payload.

    Errors are captured as tool_result with is_error=True so Claude can
    apologize or retry instead of crashing the loop."""
    name = tool_use_block.name
    tool_use_id = tool_use_block.id
    handler = dispatch.get(name)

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
            "content": _sanitize_tool_error(name, e),
            "is_error": True,
        }
