"""Agentic loop: Claude + Notion tools.

Each call to run() handles one user message. Within the call, Claude may
issue multiple tool_use blocks; we execute them, feed results back, and
loop until Claude produces a plain text response (stop_reason='end_turn')
or we hit the iteration cap.
"""

import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Callable
from anthropic import Anthropic, BadRequestError

from prompts.agents.planning_agent import PLANNING_AGENT_PROFILE
from prompts.agents.design_agent import DESIGN_AGENT_PROFILE
from prompts.agents.competitor_agent import COMPETITOR_AGENT_PROFILE
from services import notion, g2b, manus, web_search, web_fetch
from services import figma as _figma_mod
from services import projects as _projects_mod
from services import question_blocks as _qb_mod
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

# Figma MCP configuration — read once at module load.
# FIGMA_MCP_TOKEN must be set to enable MCP; FIGMA_MCP_URL defaults to the
# official Figma MCP server endpoint.
_FIGMA_MCP_URL_DEFAULT = "https://mcp.figma.com/mcp"
_FIGMA_MCP_BETA_HEADER = "mcp-client-2025-04-04"

MODEL = "claude-sonnet-4-5"
MODEL_RFP_WRITER = "claude-opus-4-7"
# 2048 was far too low for a tool-calling agent: emitting a compose_hwpx_draft
# call with a large `intake` dict, or summarising 7 tool results, routinely
# blew the budget and returned stop_reason="max_tokens" mid-tool-call — which
# used to poison thread history (see _sanitize_loaded_history). 8192 gives
# real headroom; the loop fix handles truncation correctly even so.
MAX_TOKENS = 8192
MAX_ITERATIONS = 8

# Rough ceiling for the messages list sent on any single API call. The model's
# hard limit is 200K tokens; this leaves headroom for the system prompt, the
# tool schemas, and the model's own output. When the history estimate exceeds
# this, _trim_to_token_budget drops the oldest whole turns — the safety net
# behind the `prompt is too long` 400 (Fix A removes the retry storm and Fix C
# removes the giant RFP body, but a genuinely long conversation can still
# accumulate past the limit).
_TOKEN_BUDGET = 150_000
_CHARS_PER_TOKEN = 3  # crude: Korean ~2-3 chars/token + JSON structural overhead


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

# Returned by run() when the short-circuit posted a Block Kit question (with
# buttons) directly via slack_client — the listener must NOT also say() the
# question text, otherwise the user sees the question twice. Identity-compared
# at the listener boundary; do not move/reassign this string elsewhere.
BLOCKS_POSTED_SENTINEL = "__kimbiseo_blocks_posted__"

def _extract_text(content_blocks) -> str:
    """Pull the text out of an Anthropic message's content blocks."""
    parts = []
    for block in content_blocks:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


# ---------------------------------------------------------------------------
# History repair — defense-in-depth against orphan tool_use blocks.
#
# The Anthropic API rejects any assistant message whose tool_use blocks are
# not immediately followed by a user message carrying matching tool_result
# blocks. A `max_tokens` truncation mid-tool-call used to persist exactly that
# orphan, permanently 400-ing every later turn in the thread. The loop in
# run() prevents NEW poisoning; _sanitize_loaded_history heals histories
# already poisoned on disk (SqliteThreadStateStore survives restarts) and
# guards against any other path that might persist an orphan.
# ---------------------------------------------------------------------------


def _block_attr(block, attr: str):
    """Read an attribute from a content block that may be a dict OR an SDK object.

    InMemoryThreadStateStore keeps SDK Block objects as-is; SqliteThreadStateStore
    persists them as dicts via .model_dump(). Repair must handle both shapes.
    """
    if isinstance(block, dict):
        return block.get(attr)
    return getattr(block, attr, None)


def _tool_use_ids(content) -> list:
    """Return the ids of every tool_use block in a message's content list."""
    if not isinstance(content, list):
        return []
    return [
        _block_attr(b, "id")
        for b in content
        if _block_attr(b, "type") == "tool_use"
    ]


def _tool_result_ids(content) -> set:
    """Return the tool_use_ids covered by tool_result blocks in a content list."""
    if not isinstance(content, list):
        return set()
    return {
        _block_attr(b, "tool_use_id")
        for b in content
        if _block_attr(b, "type") == "tool_result"
    }


def _placeholder_tool_result(tool_use_id: str) -> dict:
    """A synthetic tool_result standing in for a tool call that never ran."""
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": (
            "이전 응답이 토큰 한도(max_tokens)로 중단되어 이 도구 호출은 "
            "실행되지 않았습니다. 무시하고 계속 진행하세요."
        ),
        "is_error": True,
    }


def _sanitize_loaded_history(history: list) -> list:
    """Repair a history so every assistant tool_use block is immediately
    followed by a user message carrying matching tool_result blocks.

    Returns a new list; the input is not mutated. A valid history passes
    through unchanged (same dict references, equal by value).
    """
    if not history:
        return history
    repaired: list = []
    i = 0
    while i < len(history):
        msg = history[i]
        repaired.append(msg)
        i += 1
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        tu_ids = [tid for tid in _tool_use_ids(msg.get("content")) if tid]
        if not tu_ids:
            continue
        nxt = history[i] if i < len(history) else None
        nxt_is_tool_result_msg = (
            isinstance(nxt, dict)
            and nxt.get("role") == "user"
            and isinstance(nxt.get("content"), list)
            and bool(_tool_result_ids(nxt.get("content")))
        )
        covered = _tool_result_ids(nxt.get("content")) if nxt_is_tool_result_msg else set()
        missing = [tid for tid in tu_ids if tid not in covered]
        if not missing:
            continue
        placeholders = [_placeholder_tool_result(tid) for tid in missing]
        if nxt_is_tool_result_msg:
            # Merge the missing placeholders into the existing tool_result msg.
            repaired.append({"role": "user", "content": list(nxt["content"]) + placeholders})
            i += 1  # consume nxt — replaced by the merged version
        else:
            # nxt is text / absent / non-user: insert a fresh tool_result msg.
            repaired.append({"role": "user", "content": placeholders})
    return repaired


def _estimate_tokens(messages: list) -> int:
    """Crude token estimate for a messages list — total character count over a
    fixed divisor. Precise enough only to decide 'are we near the context limit'.
    """
    return sum(len(str(m.get("content", ""))) for m in messages) // _CHARS_PER_TOKEN


def _trim_to_token_budget(messages: list) -> list:
    """Drop the oldest turns until the messages list fits _TOKEN_BUDGET.

    Pairing-safe: after dropping a message, if the new front is a user message
    carrying tool_result blocks, its paired tool_use is gone — so that orphan
    tool_result is dropped too (Anthropic 400s on a tool_result with no
    preceding tool_use just as it does on the reverse). The final (most recent)
    message is never dropped. Returns the input unchanged when it already fits.
    """
    if _estimate_tokens(messages) <= _TOKEN_BUDGET:
        return messages
    original_len = len(messages)
    trimmed = list(messages)
    while len(trimmed) > 1 and _estimate_tokens(trimmed) > _TOKEN_BUDGET:
        trimmed.pop(0)
        # Never leave an orphan tool_result at the front — its tool_use is gone.
        while (
            len(trimmed) > 1
            and isinstance(trimmed[0], dict)
            and trimmed[0].get("role") == "user"
            and _tool_result_ids(trimmed[0].get("content"))
        ):
            trimmed.pop(0)
    if len(trimmed) < original_len:
        _log.warning(
            "history trimmed %d→%d messages (~%dK est. tokens) to fit context budget",
            original_len, len(trimmed), _estimate_tokens(messages) // 1000,
        )
    return trimmed


# Process-level flag: once Figma MCP auth fails, stop trying for the rest of
# the bot's lifetime. Avoids the latency + crash of re-attempting a bad token
# on every design turn. Cleared by a process restart, which is the right
# trigger after the user fixes their token.
_figma_mcp_disabled_until_restart = False


def _call_anthropic(kwargs: dict, *, profile_name: str):
    """Dispatch to the correct Anthropic API endpoint.

    When the Design agent is active AND FIGMA_MCP_TOKEN is set AND the token
    hasn't already failed in this process, route through the beta MCP
    endpoint so Figma's MCP write tools (create_new_file, use_figma, ...)
    are available. Tool list is discovered server-side at runtime — do NOT
    hard-code names here. See https://www.figma.com/developers/mcp.

    If the MCP server rejects the token (BadRequestError on auth), fall back
    to the standard endpoint and disable MCP for the rest of the process so
    design requests still respond (with REST-only Figma tools) instead of
    crashing the user-facing flow.
    """
    global _figma_mcp_disabled_until_restart

    figma_token = os.environ.get("FIGMA_MCP_TOKEN", "")
    if profile_name == "design" and figma_token and not _figma_mcp_disabled_until_restart:
        figma_url = os.environ.get("FIGMA_MCP_URL", _FIGMA_MCP_URL_DEFAULT)
        mcp_kwargs = dict(kwargs)
        mcp_kwargs["mcp_servers"] = [
            {
                "type": "url",
                "url": figma_url,
                "name": "figma",
                "authorization_token": figma_token,
            }
        ]
        mcp_kwargs["extra_headers"] = {"anthropic-beta": _FIGMA_MCP_BETA_HEADER}
        _log.info("  MCP enabled: Figma MCP server=%s", figma_url)
        try:
            return _client.beta.messages.create(**mcp_kwargs)
        except BadRequestError as exc:
            if "MCP" in str(exc) or "authorization" in str(exc).lower():
                _figma_mcp_disabled_until_restart = True
                _log.warning(
                    "  Figma MCP auth failed — disabling MCP for this process. "
                    "FIGMA_MCP_TOKEN appears to be invalid (the MCP server "
                    "rejected it). Falling back to REST-only Figma tools. "
                    "To restore write capability, obtain a valid Figma MCP "
                    "OAuth token and restart the bot."
                )
                # fall through to the standard endpoint
            else:
                raise
    return _client.messages.create(**kwargs)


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
    profile = {
        "planning": PLANNING_AGENT_PROFILE,
        "design": DESIGN_AGENT_PROFILE,
        "competitor": COMPETITOR_AGENT_PROFILE,
    }.get(profile_name, PLANNING_AGENT_PROFILE)
    _log.info(f"  agent profile selected: {profile_name}")

    ctx = RunContext(
        thread_ts=thread_ts,
        channel_id=channel_id,
        slack_client=slack_client,
        budget=RunBudget(),
    )
    dispatch = _build_dispatch(ctx)

    # Sanitize on load: a history poisoned by a past max_tokens truncation
    # (orphan tool_use with no paired tool_result) self-heals here instead of
    # 400-ing the API forever. No-op for healthy histories.
    history = _sanitize_loaded_history(store.get_history(thread_ts))
    messages = list(history) + [{"role": "user", "content": user_text}]

    final_resp = None
    for iteration in range(MAX_ITERATIONS):
        is_last = iteration == MAX_ITERATIONS - 1
        kwargs = {
            "model": _select_model(),
            "max_tokens": MAX_TOKENS,
            "system": profile["system_prompt"],
            # Trim oldest turns if the conversation would overflow the context
            # window. list() keeps the shallow-copy test-stability guarantee
            # (_trim_to_token_budget returns `messages` itself when it fits).
            "messages": list(_trim_to_token_budget(messages)),
        }
        if not is_last:
            kwargs["tools"] = profile["tools"]

        anthropic_started = time.perf_counter()
        resp = _call_anthropic(kwargs, profile_name=profile_name)
        anthropic_ms = (time.perf_counter() - anthropic_started) * 1000
        _log.info(f"  iter={iteration} anthropic={anthropic_ms:.0f}ms stop={resp.stop_reason}")
        messages.append({"role": "assistant", "content": resp.content})
        final_resp = resp

        # Collect local tool_use blocks for dispatch. mcp_tool_use blocks are
        # handled server-side by Anthropic — skip them.
        #
        # We break on the ABSENCE of tool_use blocks, NOT on stop_reason. A
        # `max_tokens` truncation can leave a tool_use block in content with
        # stop_reason != "tool_use"; breaking here without executing + pairing
        # it would persist an orphan tool_use and 400 every later turn in the
        # thread. Whenever tool_use blocks are present we MUST execute them and
        # append tool_results to keep the history valid.
        tool_blocks = [
            b for b in resp.content
            if getattr(b, "type", None) == "tool_use"
        ]
        if not tool_blocks:
            break
        if resp.stop_reason == "max_tokens":
            _log.warning(
                "  iter=%d hit max_tokens with %d tool_use block(s) — executing "
                "and pairing tool_results to keep history valid",
                iteration, len(tool_blocks),
            )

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

            # Block Kit enhancement: if Claude provided an `options` array,
            # post the question with predefined buttons + an "Other" button
            # so the user can click instead of typing. Falls back to plain
            # text if the Slack post fails or no slack_client/channel_id is
            # available (e.g. unit tests). The plain-text path keeps the
            # existing contract — string returned, listener `say()`s it.
            question_text = ask_blocks[0].input["question"]
            options = ask_blocks[0].input.get("options") or []
            if options and ctx.slack_client is not None and ctx.channel_id:
                qid = _qb_mod.register_pending_question(
                    thread_ts=thread_ts,
                    channel_id=ctx.channel_id,
                    question=question_text,
                    options=options,
                )
                blocks = _qb_mod.build_question_blocks(qid, question_text, options)
                try:
                    ctx.slack_client.chat_postMessage(
                        channel=ctx.channel_id,
                        thread_ts=thread_ts,
                        text=question_text,
                        blocks=blocks,
                    )
                    return BLOCKS_POSTED_SENTINEL
                except Exception as post_exc:  # noqa: BLE001
                    _log.warning(
                        "ask_user_question Block Kit post failed (%s) — "
                        "falling back to plain text",
                        post_exc,
                    )

            return question_text

        tool_results = [_execute_tool(b, dispatch) for b in tool_blocks]
        messages.append({"role": "user", "content": tool_results})

    store.set_history(thread_ts, messages)
    total_ms = (time.perf_counter() - run_started) * 1000
    _log.info(f"agent.run END thread={thread_ts[:10]}… total={total_ms:.0f}ms")

    answer = _extract_text(final_resp.content) if final_resp else ""
    if answer:
        return answer

    # No text in the final response — never go silent. Tell the user *why*
    # so they know the turn ended (and how to proceed) rather than wondering
    # whether the bot crashed.
    #
    # `iteration` is still bound after the loop (range(MAX_ITERATIONS) always
    # runs at least once). Reaching the final index means the agent spent its
    # whole tool-calling budget; the last iteration drops `tools`, so Claude
    # was forced to produce text and still came back empty.
    hit_iteration_cap = iteration == MAX_ITERATIONS - 1
    if hit_iteration_cap:
        _log.warning("agent.run produced no text after exhausting MAX_ITERATIONS")
        return (
            "요청이 복잡하여 처리 단계 한도에 도달했고, 최종 답변을 완성하지 "
            "못했습니다. 요청을 더 작은 단위로 나눠 다시 말씀해 주시겠어요?"
        )
    _log.warning(
        "agent.run produced no text (stop_reason=%s)",
        getattr(final_resp, "stop_reason", "?"),
    )
    return (
        "죄송합니다, 응답 본문을 생성하지 못했습니다. 잠시 후 다시 시도하거나 "
        "요청을 조금 더 구체적으로 말씀해 주세요."
    )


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


def _intake_cache_path(thread_ts: str) -> Path:
    """Temp-file path holding the full extract_rfp result for a thread.

    An RFP body can be ~200K tokens. Routing it through Claude's context as an
    extract_rfp tool result AND back as the compose_hwpx_draft `intake`
    argument blew the 200K context limit (`prompt is too long` 400). So
    extract_rfp caches its full result here, the agent only sees a compact
    preview, and compose_hwpx_draft reads the full intake straight off disk.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", thread_ts) or "default"
    return Path(tempfile.gettempdir()) / f"kimbiseo_intake_{safe}.json"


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
        "notion_query_projects":         lambda inp: _projects_mod.query_projects(**inp),
        "web_search":                    lambda inp: web_search.web_search(**inp),
        "web_fetch":                     lambda inp: web_fetch.fetch(**inp),
        "delegate_to_manus":             lambda inp: manus.delegate_task(**inp),
        "figma_get_file":                lambda inp: _figma_mod.get_file(**inp),
        "figma_get_nodes":               lambda inp: _figma_mod.get_nodes(**inp),
        "figma_get_image_urls":          lambda inp: _figma_mod.get_image_urls(**inp),
        "figma_get_team_components":     lambda inp: _figma_mod.get_team_components(**inp),
        "figma_post_comment":            lambda inp: _figma_mod.post_comment(**inp),
    }

    # Figma create/edit delegation — gated by env var because spawning a
    # Claude Code subprocess assumes the `claude` CLI is installed and the
    # user's Claude Code MCP config (claude.ai Figma server) is authenticated.
    # Default OFF so existing installs aren't surprised by a new dependency.
    if os.environ.get("KIMBISEO_ENABLE_CC_DELEGATE") == "1":
        from services import claude_code_delegate as _cc_delegate_mod

        def _dispatch_cc_delegate(inp: dict):
            # Pre-flight Slack message — the subprocess takes 1-3 min and the
            # agent loop blocks the whole time. Without this, the user sees
            # no acknowledgement and assumes the bot is dead. Best-effort:
            # any Slack failure here is swallowed so the actual work proceeds.
            if slack_client is not None and channel_id:
                try:
                    slack_client.chat_postMessage(
                        channel=channel_id,
                        thread_ts=thread_ts,
                        text="🎨 Figma 생성 중… (보통 1-3분 소요됩니다)",
                    )
                except Exception as _post_exc:  # noqa: BLE001
                    _log.warning("cc_delegate progress-message post failed: %s", _post_exc)

            result = _cc_delegate_mod.delegate(
                task=inp["task"],
                timeout_seconds=inp.get("timeout_seconds", 600),
            )

            # Surface Figma URLs directly to Slack — bypassing Claude's
            # summarization. Without this, Claude (the design agent) often
            # writes an ASCII description of what was created and forgets
            # to paste the URL. Posting from the dispatch wrapper guarantees
            # the URL reaches Slack regardless of how Claude phrases its reply.
            urls = result.get("figma_urls") or []
            if urls and slack_client is not None and channel_id:
                # Slack mrkdwn: bare URLs auto-unfurl, but explicit <url|label>
                # gives a stable click target.
                lines = [f"✅ Figma 파일 생성 완료:"]
                for url in urls:
                    lines.append(f"<{url}|{url}>")
                try:
                    slack_client.chat_postMessage(
                        channel=channel_id,
                        thread_ts=thread_ts,
                        text="\n".join(lines),
                        unfurl_links=True,
                    )
                    # Tell Claude the URL is already in the user's view so it
                    # doesn't need to repeat it (avoids duplicate URL noise).
                    result = dict(result)
                    result["url_already_posted_to_slack"] = True
                except Exception as _post_exc:  # noqa: BLE001
                    _log.warning("cc_delegate URL post failed: %s", _post_exc)
            elif result.get("success") and not urls:
                _log.warning(
                    "cc_delegate succeeded but returned no Figma URL — "
                    "the subprocess may have described the design without "
                    "actually creating a file (MCP unavailable in subprocess?)"
                )

            return result

        dispatch["delegate_to_claude_code"] = _dispatch_cc_delegate
    else:
        def _delegate_disabled_stub(inp: dict):
            raise RuntimeError(
                "delegate_to_claude_code 도구는 비활성화 상태입니다. "
                ".env에 KIMBISEO_ENABLE_CC_DELEGATE=1을 추가하고 봇을 "
                "재시작하면 활성화됩니다."
            )
        dispatch["delegate_to_claude_code"] = _delegate_disabled_stub

    # Either RFP mode (autonomous) or Writer mode (interactive) registers the same 4 RFP tools.
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1" or os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1":
        from services import slack_history as _slack_history_mod
        from services import rfp_extract as _rfp_extract_mod
        from services import propose_pipeline as _propose_pipeline_mod
        from services import slack_upload as _slack_upload_mod

        def _dispatch_extract_rfp(inp: dict):
            result = _rfp_extract_mod.extract_rfp(**inp)
            # Cache the full result (including the ~200K-token full_text) to a
            # temp file so compose_hwpx_draft can read it WITHOUT the RFP body
            # round-tripping through Claude's context window.
            try:
                _intake_cache_path(thread_ts).write_text(
                    json.dumps(result, ensure_ascii=False), encoding="utf-8"
                )
            except Exception as _cache_exc:  # noqa: BLE001
                _log.warning("extract_rfp intake-cache write failed: %s", _cache_exc)
            # Return only a COMPACT view to the agent — structured fields plus a
            # short preview. The agent doesn't need the raw RFP body; it just
            # needs to know extraction succeeded so it can call compose_hwpx_draft.
            full_text = result.get("full_text", "") or ""
            preview = full_text[:1500]
            if len(full_text) > 1500:
                preview += " …(이하 생략 — compose_hwpx_draft가 캐시된 전체 본문 사용)"
            return {
                "status": "RFP 추출 완료",
                "full_text_chars": len(full_text),
                "full_text_preview": preview,
                "sections": result.get("sections", []),
                "detected_fields": result.get("detected_fields", {}),
                "requires_manual_paste": result.get("requires_manual_paste", False),
            }

        dispatch["extract_rfp"] = _dispatch_extract_rfp

        def _dispatch_compose_hwpx_draft(inp: dict):
            # Prefer the full intake cached by extract_rfp — the agent only ever
            # saw a compact preview, so whatever `intake` it echoes back here is
            # incomplete. Fall back to the agent-supplied intake only if no
            # cache exists (e.g. compose called without a prior extract_rfp).
            intake = inp.get("intake")
            cache_path = _intake_cache_path(thread_ts)
            if cache_path.exists():
                try:
                    intake = json.loads(cache_path.read_text(encoding="utf-8"))
                except Exception as _cache_exc:  # noqa: BLE001
                    _log.warning(
                        "intake-cache read failed, using agent-supplied intake: %s",
                        _cache_exc,
                    )
            return _propose_pipeline_mod.compose_hwp_draft(
                intake=intake if intake is not None else inp,
                ctx=ctx,
                # PDF is the default deliverable: the in-process pdf_writer
                # path has no subprocess-CLI fragility. The agent may still
                # request hwpx/hwp/docx explicitly via the tool schema.
                format=inp.get("format", "pdf"),
            )

        dispatch["compose_hwpx_draft"] = _dispatch_compose_hwpx_draft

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
            dispatch["upload_docx_to_thread"] = (
                lambda inp: _slack_upload_mod.upload_docx_to_thread(
                    channel=_ch,
                    thread_ts=_ts,
                    docx_path=inp["docx_path"],
                    title=inp.get("title"),
                    client=_wc,
                )
            )
            dispatch["upload_pdf_to_thread"] = (
                lambda inp: _slack_upload_mod.upload_pdf_to_thread(
                    channel=_ch,
                    thread_ts=_ts,
                    pdf_path=inp["pdf_path"],
                    title=inp.get("title"),
                    client=_wc,
                )
            )
        else:
            dispatch["slack_search_history"] = _raising_stub("slack_search_history")
            dispatch["upload_hwpx_to_thread"] = _raising_stub("upload_hwpx_to_thread")
            dispatch["upload_docx_to_thread"] = _raising_stub("upload_docx_to_thread")
            dispatch["upload_pdf_to_thread"] = _raising_stub("upload_pdf_to_thread")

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
