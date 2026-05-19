# Phase 2 Slash Commands Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship three slash subcommands (`/김비서 ask`, `/김비서 research`, `/김비서 capture`) so users can invoke the bot from any Slack channel without DMing or @-mentioning it.

**Architecture:** New `listeners/slash_commands.py` module following the `register_X(app)` pattern established in this session by `listeners/channel_events.py` (commit `90f5736`). Each invocation starts a fresh thread by posting an ack message; the response `ts` becomes `thread_ts` for any follow-up agent calls or Block Kit prompts. `/ask` and `/research` reuse `services.agent.run`; `/capture` is a direct fetch → KMS write path bypassing the agent loop.

**Tech Stack:** Python 3.11, slack-bolt (Socket Mode), Anthropic SDK, notion-client, pytest. Test command: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5` (baseline before this plan: 479 passed / 0 failed / 241 skipped).

**Spec:** [docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md](../specs/2026-05-19-phase-2-slash-commands-design.md)

---

## File Map

| File | Responsibility |
|---|---|
| Create: `listeners/slash_commands.py` | Dispatcher + 3 sub-handlers + helpers. ~250 lines target. |
| Create: `tests/listeners/test_slash_commands.py` | ~25 tests across 4 groups. |
| Modify: `app.py` | Add `from listeners.slash_commands import register_slash_commands` + `register_slash_commands(app)`. |

No other files touched.

---

## Task 1: Dispatcher skeleton + subcommand parser + usage card

**Files:**
- Create: `listeners/slash_commands.py`
- Create: `tests/listeners/test_slash_commands.py`

This task pins three contracts at once: (1) `ack()` is line 1, (2) `_parse_subcommand` returns `(subcommand, args)`, (3) unknown subcommand routes to `_post_usage`. Future tasks add concrete handlers; this one just gets the dispatch routing right.

- [ ] **Step 1: Write the four failing tests**

```python
# tests/listeners/test_slash_commands.py
"""Tests for listeners.slash_commands.

Spec: docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md
"""

from unittest.mock import MagicMock

import pytest


def test_register_slash_commands_attaches_kimbiseo_command():
    """register_slash_commands must call app.command('/김비서') exactly once."""
    from listeners.slash_commands import register_slash_commands
    app = MagicMock()
    register_slash_commands(app)
    command_names = [c.args[0] for c in app.command.call_args_list]
    assert "/김비서" in command_names


def test_parse_subcommand_splits_on_first_whitespace():
    """'research BEMS 동향' → ('research', 'BEMS 동향')."""
    from listeners.slash_commands import _parse_subcommand
    assert _parse_subcommand("research BEMS 동향") == ("research", "BEMS 동향")
    assert _parse_subcommand("ask ") == ("ask", "")
    assert _parse_subcommand("") == ("", "")
    assert _parse_subcommand("CAPTURE foo") == ("capture", "foo")  # case-insensitive


def test_dispatcher_calls_ack_before_any_chat_postMessage():
    """If a future PR adds slow work before ack(), Slack's 3-sec window
    times out and the command silently dies. Pin the ordering."""
    from listeners.slash_commands import register_slash_commands

    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()
        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_slash_commands(_RecordingApp())

    call_log: list[str] = []
    ack = MagicMock(side_effect=lambda: call_log.append("ack"))
    client = MagicMock()
    client.chat_postMessage.side_effect = lambda **kw: (
        call_log.append("postMessage") or {"ts": "1.0"}
    )

    handlers["/김비서"](
        ack=ack,
        command={"text": "unknown-subcommand", "channel_id": "C1", "user_id": "U1"},
        client=client,
        respond=MagicMock(),
        logger=MagicMock(),
    )

    assert call_log[0] == "ack", f"ack() must run first, got order: {call_log}"


def test_unknown_subcommand_posts_usage_card():
    """Empty or unknown subcommand → usage card in-channel."""
    from listeners.slash_commands import register_slash_commands

    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()
        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_slash_commands(_RecordingApp())
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    handlers["/김비서"](
        ack=MagicMock(),
        command={"text": "", "channel_id": "C1", "user_id": "U1"},
        client=client,
        respond=MagicMock(),
        logger=MagicMock(),
    )

    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "/김비서 ask" in posted
    assert "/김비서 research" in posted
    assert "/김비서 capture" in posted
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 4 FAIL with `ModuleNotFoundError: No module named 'listeners.slash_commands'`.

- [ ] **Step 3: Create `listeners/slash_commands.py` with the dispatcher skeleton**

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 4 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): dispatcher skeleton + subcommand parser + usage card"
```

---

## Task 2: `_handle_ask` — pass user_text to agent.run

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

`/김비서 ask <q>` posts an ack bubble in the channel, captures the response `ts` as the new `thread_ts`, calls `agent.run`, and posts the answer in the thread. If the agent returns `BLOCKS_POSTED_SENTINEL` (because it posted Block Kit directly via `ask_user_question`), suppress the final post.

- [ ] **Step 1: Write the three failing tests**

Append to `tests/listeners/test_slash_commands.py`:

```python
from unittest.mock import patch


# Reusable fixture-helper for tasks 2-10
def _make_handler():
    """Create a fresh handler dict via the _RecordingApp pattern."""
    from listeners.slash_commands import register_slash_commands
    handlers: dict[str, callable] = {}

    class _RecordingApp:
        client = MagicMock()
        def command(self, name):
            def _decorator(fn):
                handlers[name] = fn
                return fn
            return _decorator

    register_slash_commands(_RecordingApp())
    return handlers["/김비서"]


def test_ask_posts_thread_root_then_calls_agent_run():
    """ask handler: post ack bubble → capture ts → agent.run with that ts."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1234.5678"}

    with patch("listeners.slash_commands.agent_run", return_value="답변") as agent, \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ):
        handler(
            ack=MagicMock(),
            command={"text": "ask BEMS 시장 동향", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_called_once()
    kwargs = agent.call_args.kwargs
    assert kwargs["user_text"] == "BEMS 시장 동향"
    assert kwargs["thread_ts"] == "1234.5678"
    assert kwargs["channel_id"] == "C1"
    assert kwargs["user_id"] == "U1"

    # Two chat_postMessage calls: the ack bubble + the final answer
    assert client.chat_postMessage.call_count == 2
    final_call = client.chat_postMessage.call_args_list[1]
    assert final_call.kwargs["thread_ts"] == "1234.5678"
    assert final_call.kwargs["text"] == "답변"


def test_ask_with_empty_args_posts_error_not_agent_call():
    """`/김비서 ask` with no question is a usage error, not an agent call."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run") as agent:
        handler(
            ack=MagicMock(),
            command={"text": "ask", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_not_called()
    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "질문" in posted  # Korean error message mentions "question"


def test_ask_blocks_sentinel_suppresses_final_post():
    """If the agent posted Block Kit directly (BLOCKS_POSTED_SENTINEL),
    the handler must NOT post a final answer — would duplicate the prompt."""
    from services.agent import BLOCKS_POSTED_SENTINEL

    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.agent_run",
        return_value=BLOCKS_POSTED_SENTINEL,
    ), patch(
        "listeners.slash_commands.run_with_heartbeat",
        side_effect=lambda s, f: f(),
    ):
        handler(
            ack=MagicMock(),
            command={"text": "ask 질문", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # Only the ack bubble — no final answer post
    assert client.chat_postMessage.call_count == 1
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 3 new FAIL with `AttributeError: module 'listeners.slash_commands' has no attribute 'agent_run'` (the patch target doesn't exist yet).

- [ ] **Step 3: Add imports + `_handle_ask` to `listeners/slash_commands.py`**

Add to the imports block at the top:

```python
from services.agent import run as agent_run, BLOCKS_POSTED_SENTINEL
from services.slack_feedback import run_with_heartbeat
```

Add after `_post_usage` and before `register_slash_commands`:

```python
def _post_error(client: Any, command: dict, msg: str) -> None:
    """In-channel error reply. Caller is responsible for sanitization."""
    client.chat_postMessage(channel=command["channel_id"], text=msg)


def _handle_ask(client: Any, command: dict, args: str, logger) -> None:
    """Flow A: quick KB-first answer."""
    if not args.strip():
        _post_error(client, command, "❌ 질문 인자가 필요합니다. 예: `/김비서 ask BEMS 시장 동향`")
        return

    resp = client.chat_postMessage(
        channel=command["channel_id"],
        text=f"💬 <@{command['user_id']}>의 질문을 처리 중…\n> {args}",
    )
    thread_ts = resp["ts"]

    def _say_in_thread(msg: str) -> None:
        client.chat_postMessage(
            channel=command["channel_id"], thread_ts=thread_ts, text=msg
        )

    answer = run_with_heartbeat(
        _say_in_thread,
        lambda: agent_run(
            user_text=args,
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
```

Update the dispatcher inside `register_slash_commands` to actually call `_handle_ask`:

```python
    @app.command("/김비서")
    def handle_kimbiseo_command(ack, command, client, respond, logger):
        ack()
        subcommand, args = _parse_subcommand(command.get("text", ""))
        try:
            if subcommand == "ask":
                _handle_ask(client, command, args, logger)
            elif subcommand not in {"research", "capture"}:
                _post_usage(client, command)
            else:
                # research and capture wired by later tasks
                _post_usage(client, command)
        except Exception:
            logger.exception("slash command failure")
            _post_error(client, command, "❌ 처리 중 오류가 발생했습니다.")
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 7 PASS (4 from Task 1 + 3 new).

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): /김비서 ask handler with fresh-thread + heartbeat"
```

---

## Task 3: `_handle_research` — hint prefix recognized by system prompt

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

Identical shape to `_handle_ask`, except `user_text = f"/김비서 research {args}"`. The literal `/김비서 research <주제>` string is already documented at [prompts/system_kr.py:447](../../../prompts/system_kr.py#L447) as a `tier='deep'` trigger.

- [ ] **Step 1: Write the failing test**

Append:

```python
def test_research_prepends_slash_command_string_to_user_text():
    """user_text must be the literal '/김비서 research <args>' string so
    the system prompt at prompts/system_kr.py:447 recognizes it as
    tier='deep' trigger."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "9.9"}

    with patch("listeners.slash_commands.agent_run", return_value="답변") as agent, \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ):
        handler(
            ack=MagicMock(),
            command={"text": "research BEMS 동향", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    assert agent.call_args.kwargs["user_text"] == "/김비서 research BEMS 동향"
    # Ack bubble should mention 3-5 min expectation
    first_post = client.chat_postMessage.call_args_list[0].kwargs["text"]
    assert "3-5분" in first_post or "3~5분" in first_post


def test_research_with_empty_args_posts_error():
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run") as agent:
        handler(
            ack=MagicMock(),
            command={"text": "research", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    agent.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_research_prepends_slash_command_string_to_user_text -v
```

Expected: FAIL — currently the `research` branch falls to `_post_usage`.

- [ ] **Step 3: Add `_handle_research` and wire it into the dispatcher**

Add after `_handle_ask`:

```python
def _handle_research(client: Any, command: dict, args: str, logger) -> None:
    """Flow B: deep research via DR-B loop."""
    if not args.strip():
        _post_error(client, command, "❌ 질문 인자가 필요합니다. 예: `/김비서 research BEMS 시장 동향`")
        return

    resp = client.chat_postMessage(
        channel=command["channel_id"],
        text=(
            f"🔍 <@{command['user_id']}>의 깊이 조사 시작…\n"
            f"> {args}\n예상 3-5분."
        ),
    )
    thread_ts = resp["ts"]

    def _say_in_thread(msg: str) -> None:
        client.chat_postMessage(
            channel=command["channel_id"], thread_ts=thread_ts, text=msg
        )

    # The literal /김비서 research <args> string is recognized by
    # prompts/system_kr.py:447 as a tier='deep' trigger.
    user_text = f"/김비서 research {args}"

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
```

Update the dispatcher's `research` branch:

```python
            elif subcommand == "research":
                _handle_research(client, command, args, logger)
            elif subcommand == "capture":
                # wired by Task 4-7
                _post_usage(client, command)
```

- [ ] **Step 4: Run all tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 9 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): /김비서 research handler with system-prompt trigger prefix"
```

---

## Task 4: `_detect_capture_kind` — input cascade detection

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

Pure function. Detects permalink → URL → text in that order. No I/O.

- [ ] **Step 1: Write the parametrized failing test**

Append:

```python
@pytest.mark.parametrize("input_text, expected_kind", [
    ("https://workspace.slack.com/archives/C123/p1234567890123456", "permalink"),
    ("https://workspace.slack.com/archives/D123/p1234567890123456", "permalink"),  # DM channel
    ("https://workspace.slack.com/archives/G123/p1234567890123456", "permalink"),  # group
    ("https://example.com/article", "url"),
    ("http://example.com/", "url"),
    ("https://workspace.slack.com/archives/missing-format", "url"),  # malformed Slack URL
    ("그냥 메모하고 싶은 텍스트", "text"),
    ("", "text"),  # empty
    ("not a url either", "text"),
])
def test_detect_capture_kind(input_text, expected_kind):
    from listeners.slash_commands import _detect_capture_kind
    kind, _ = _detect_capture_kind(input_text)
    assert kind == expected_kind
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_detect_capture_kind -v
```

Expected: 9 FAIL with `AttributeError: ... has no attribute '_detect_capture_kind'`.

- [ ] **Step 3: Add `_detect_capture_kind` to `listeners/slash_commands.py`**

Add right after the `_USAGE_TEXT` constant:

```python
# Slack permalink shape: workspace.slack.com/archives/{C|D|G}<id>/p<ts>
# C = public channel, D = DM, G = private channel/mpim
_SLACK_PERMALINK_RE = re.compile(
    r"https://[a-zA-Z0-9.-]+\.slack\.com/archives/([CDG][A-Z0-9]+)/p(\d+)"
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_detect_capture_kind -v
```

Expected: 9 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): _detect_capture_kind input cascade (permalink/url/text)"
```

---

## Task 5: `_handle_capture` — text branch (simplest end-to-end)

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

Raw-text input → KMS write. No URL fetch, no Slack permalink resolution. Pins the two-message UX pattern ("📎 캡처 중…" then "✅ KMS에 저장 완료") and the `kms_record_slack_thread` call shape.

- [ ] **Step 1: Write the failing test**

Append:

```python
def test_capture_text_writes_to_kms_with_correct_payload():
    """Text-kind capture: 'memo this' → KMS page with source=user, no original_link."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "5.5"}

    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-abc"
    fake_page.name = "메모 일부..."

    with patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture 회의에서 나온 BEMS 시장 메모",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    kms.assert_called_once()
    kwargs = kms.call_args.kwargs
    assert kwargs["original_link"] == ""  # text-kind has no source link
    assert "U1" in kwargs["participants"]
    assert kwargs["triggered_by"] == "U1"
    # body_blocks must be non-empty
    assert len(kwargs["body_blocks"]) > 0

    # Two messages: "캡처 중…" then "✅ KMS에 저장 완료" with Notion link
    assert client.chat_postMessage.call_count == 2
    receipt = client.chat_postMessage.call_args_list[1].kwargs["text"]
    assert "https://notion.so/page-abc" in receipt
    assert "✅" in receipt
```

- [ ] **Step 2: Run test to verify it fails**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_capture_text_writes_to_kms_with_correct_payload -v
```

Expected: FAIL with `AttributeError: ... 'kms_record_slack_thread'` (patch target missing).

- [ ] **Step 3: Add imports + `_handle_capture` text branch + helper**

Add to imports:

```python
from datetime import datetime

from services.notion_kb import kms_record_slack_thread
```

Add a helper before `_handle_ask`:

```python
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
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "# Source"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": source}}]},
        },
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": f"# Raw Notes ({kind})"}}]},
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
```

Add `_handle_capture` (text branch only for this task):

```python
def _handle_capture(client: Any, command: dict, args: str, logger) -> None:
    """Flow C: direct KMS capture of a URL, Slack permalink, or raw text."""
    if not args.strip():
        _post_error(client, command, "❌ 입력이 필요합니다. 예: `/김비서 capture <URL 또는 텍스트>`")
        return

    kind, normalized = _detect_capture_kind(args)

    # Resolve input to (text, author_id, original_link) per kind.
    # URL and permalink kinds added in Tasks 6 and 7.
    if kind == "text":
        text = normalized
        author_id = command["user_id"]
        original_link = ""
    else:
        # URL/permalink branches added later; for now fall through to text.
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

    participants = sorted({author_id, command["user_id"]})

    page = kms_record_slack_thread(
        name=_derive_title(text, max_chars=80),
        participants=participants,
        date=datetime.now(),
        original_link=original_link,
        body_blocks=body_blocks,
        triggered_by=command["user_id"],
    )

    client.chat_postMessage(
        channel=command["channel_id"],
        thread_ts=thread_ts,
        text=f"✅ KMS에 저장 완료\n📄 <{page.url}|{page.name}>",
    )
```

Update the dispatcher's `capture` branch:

```python
            elif subcommand == "capture":
                _handle_capture(client, command, args, logger)
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 19 PASS (10 from Tasks 1-4 + 9 detect_capture + 1 new).

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): /김비서 capture text branch + KMS write payload"
```

---

## Task 6: `_handle_capture` — URL branch + fetch failure fallback

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

URL kind: `web_fetch.fetch(url, max_chars=5000)` → use `text` field as body content. Fetch failure → post error and skip KMS write.

- [ ] **Step 1: Write the two failing tests**

Append:

```python
def test_capture_url_fetches_then_writes_kms():
    """URL kind: web_fetch.fetch → text + title → KMS page with original_link."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "7.7"}
    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-xyz"
    fake_page.name = "Korea — Wikipedia"

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        return_value={
            "url": "https://en.wikipedia.org/wiki/Korea",
            "text": "Korea is a region in East Asia...",
            "title": "Korea — Wikipedia",
            "status": 200,
            "content_type": "text/html",
            "truncated": False,
        },
    ) as fetch, patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://en.wikipedia.org/wiki/Korea",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    fetch.assert_called_once_with("https://en.wikipedia.org/wiki/Korea", max_chars=5000)
    kms_kwargs = kms.call_args.kwargs
    assert kms_kwargs["original_link"] == "https://en.wikipedia.org/wiki/Korea"
    # Body should include the fetched text
    body_text_content = " ".join(
        b["paragraph"]["rich_text"][0]["text"]["content"]
        for b in kms_kwargs["body_blocks"]
        if b["type"] == "paragraph"
    )
    assert "Korea is a region" in body_text_content


def test_capture_url_fetch_failure_posts_error_and_skips_kms_write():
    """If web_fetch raises, post a sanitized error and do NOT write KMS."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("403 forbidden"),
    ), patch(
        "listeners.slash_commands.kms_record_slack_thread",
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://denied.example.com/secret",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    kms.assert_not_called()
    error_post = client.chat_postMessage.call_args.kwargs["text"]
    assert "❌" in error_post
    assert "URL 가져오기 실패" in error_post
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_capture_url_fetches_then_writes_kms tests/listeners/test_slash_commands.py::test_capture_url_fetch_failure_posts_error_and_skips_kms_write -v
```

Expected: 2 FAIL. The first because URL branch isn't wired (falls to text); the second because `_handle_capture` currently doesn't `try/except` web_fetch.

- [ ] **Step 3: Add `web_fetch` import + URL branch**

Add to imports:

```python
from services import web_fetch
```

Replace the entire `_handle_capture` body's "Resolve input" section with:

```python
    text: str
    author_id: str
    original_link: str

    if kind == "url":
        try:
            result = web_fetch.fetch(normalized, max_chars=5000)
            text = result["text"]
            original_link = normalized
            author_id = command["user_id"]
        except Exception as e:
            _post_error(
                client, command,
                f"❌ URL 가져오기 실패: {str(e)[:200]} — KMS에 저장하지 않았습니다.",
            )
            return
    elif kind == "text":
        text = normalized
        author_id = command["user_id"]
        original_link = ""
    else:
        # permalink branch wired in Task 7
        text = normalized
        author_id = command["user_id"]
        original_link = ""
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 21 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): /김비서 capture URL branch with fetch-failure fallback"
```

---

## Task 7: `_handle_capture` — permalink branch + cascade fallback

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

Permalink kind: resolve via `client.conversations.history` to get the message text + author. If resolution fails (missing scope, bot not in target channel), fall through to URL kind — which will then fail on its own (since Slack URLs aren't web-fetchable) and produce a clear error message.

- [ ] **Step 1: Write the two failing tests**

Append:

```python
def test_capture_permalink_resolves_via_conversations_history():
    """Permalink kind: conversations.history → text + author_user_id."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "8.8"}
    client.conversations_history.return_value = {
        "ok": True,
        "messages": [{
            "text": "회의 결정사항: BEMS 시장 진입 결정",
            "user": "U999",
            "ts": "1234567890.123456",
        }],
    }
    fake_page = MagicMock()
    fake_page.url = "https://notion.so/page-perm"
    fake_page.name = "회의 결정사항..."

    with patch(
        "listeners.slash_commands.kms_record_slack_thread",
        return_value=fake_page,
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://workspace.slack.com/archives/C123ABC/p1234567890123456",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # conversations.history was called with the right channel + ts
    client.conversations_history.assert_called_once()
    hist_kwargs = client.conversations_history.call_args.kwargs
    assert hist_kwargs["channel"] == "C123ABC"
    assert hist_kwargs["latest"] == "1234567890.123456"
    assert hist_kwargs["inclusive"] is True
    assert hist_kwargs["limit"] == 1

    # KMS write: original author included in participants; original_link is the permalink
    kms_kwargs = kms.call_args.kwargs
    assert "U999" in kms_kwargs["participants"]
    assert "U1" in kms_kwargs["participants"]
    assert kms_kwargs["original_link"].endswith("/p1234567890123456")


def test_capture_permalink_resolve_failure_falls_through_to_url_kind():
    """If conversations.history fails (missing scope, etc.), the handler
    falls through to URL kind. The URL fetch will then fail (Slack URLs
    aren't public web-fetchable), producing a clear error message."""
    from slack_sdk.errors import SlackApiError

    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}
    client.conversations_history.side_effect = SlackApiError(
        "missing_scope",
        {"error": "missing_scope", "needed": "channels:history"},
    )

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("Slack URLs require auth"),
    ) as fetch, patch(
        "listeners.slash_commands.kms_record_slack_thread",
    ) as kms:
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://workspace.slack.com/archives/C123/p1234567890123456",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    # Fell through: web_fetch was tried (and failed); KMS NOT written
    fetch.assert_called_once()
    kms.assert_not_called()
    # User sees a clear error
    error_post = client.chat_postMessage.call_args.kwargs["text"]
    assert "❌" in error_post
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_capture_permalink_resolves_via_conversations_history tests/listeners/test_slash_commands.py::test_capture_permalink_resolve_failure_falls_through_to_url_kind -v
```

Expected: 2 FAIL. Permalink branch currently falls to text-kind no-op.

- [ ] **Step 3: Add `_resolve_permalink_to_text` helper + wire permalink branch**

Add helper after `_detect_capture_kind`:

```python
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
    except Exception as e:
        _log.warning(f"_resolve_permalink_to_text failed: {type(e).__name__}: {str(e)[:120]}")
        return None
```

Replace the `kind == "permalink"` branch in `_handle_capture`. Current code (added in Task 5/6) has permalink falling into the `else` branch — replace the whole resolution section with:

```python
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
        try:
            result = web_fetch.fetch(normalized, max_chars=5000)
            text = result["text"]
            original_link = normalized
            author_id = command["user_id"]
        except Exception as e:
            _post_error(
                client, command,
                f"❌ URL 가져오기 실패: {str(e)[:200]} — KMS에 저장하지 않았습니다.",
            )
            return
    elif kind == "text":
        text = normalized
        author_id = command["user_id"]
        original_link = ""
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 23 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): /김비서 capture permalink branch + cascade fallback"
```

---

## Task 8: Error sanitization + structured logging

**Files:**
- Modify: `listeners/slash_commands.py`
- Modify: `tests/listeners/test_slash_commands.py`

Spec §7 sanitization: route every user-facing error through `services.agent._sanitize_tool_error` to redact tokens/URLs. Spec §7 logging: one structured INFO line per invocation with outcome ∈ {ok, usage, error}.

- [ ] **Step 1: Write the two failing tests**

Append:

```python
def test_url_fetch_failure_redacts_secrets_in_error_message():
    """A fetch failure that surfaces a Notion-token-shaped string must NOT
    appear unredacted in the Slack-posted error. Reuses the agent's
    _sanitize_tool_error redactor."""
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch(
        "listeners.slash_commands.web_fetch.fetch",
        side_effect=RuntimeError("403 ntn_secret_abc123 unauthorized"),
    ):
        handler(
            ack=MagicMock(),
            command={
                "text": "capture https://api.example.com/x",
                "channel_id": "C1",
                "user_id": "U1",
            },
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    posted = client.chat_postMessage.call_args.kwargs["text"]
    assert "ntn_secret_abc123" not in posted


def test_structured_log_line_emitted_per_invocation(caplog):
    """Each invocation should emit one INFO log line with structured fields."""
    import logging
    handler = _make_handler()
    client = MagicMock()
    client.chat_postMessage.return_value = {"ts": "1.0"}

    with patch("listeners.slash_commands.agent_run", return_value="답변"), \
         patch(
             "listeners.slash_commands.run_with_heartbeat",
             side_effect=lambda s, f: f(),
         ), caplog.at_level(logging.INFO, logger="kimbiseo.slash_commands"):
        handler(
            ack=MagicMock(),
            command={"text": "ask hello", "channel_id": "C1", "user_id": "U1"},
            client=client,
            respond=MagicMock(),
            logger=MagicMock(),
        )

    matching = [
        r for r in caplog.records
        if "slash command" in r.getMessage() and "ask" in r.getMessage()
    ]
    assert len(matching) == 1, [r.getMessage() for r in caplog.records]
    msg = matching[0].getMessage()
    assert "outcome=ok" in msg
    assert "channel=C1" in msg
    assert "user=U1" in msg
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py::test_url_fetch_failure_redacts_secrets_in_error_message tests/listeners/test_slash_commands.py::test_structured_log_line_emitted_per_invocation -v
```

Expected: 2 FAIL. Sanitization isn't routed; no structured log line yet.

- [ ] **Step 3: Add sanitization to `_post_error` + structured log line in dispatcher**

Update the imports block:

```python
from services.agent import (
    run as agent_run,
    BLOCKS_POSTED_SENTINEL,
    _sanitize_tool_error,
)
```

Update `_post_error`:

```python
def _post_error(client: Any, command: dict, msg: str) -> None:
    """In-channel error reply. Passes msg through the agent's redactor so
    tokens/URLs don't leak to Slack."""
    # _sanitize_tool_error expects (name, exc); we synthesize a stub exc
    # to reuse its redaction without changing its signature.
    class _StubErr(Exception):
        pass
    redacted = _sanitize_tool_error("slash", _StubErr(msg))
    # _sanitize_tool_error prepends "Tool <name> failed: " — strip it
    # so the Korean error prefix from the caller stays clean.
    if redacted.startswith("Tool slash failed: "):
        redacted = redacted[len("Tool slash failed: ") :]
    client.chat_postMessage(channel=command["channel_id"], text=redacted)
```

Update the URL-fetch failure path inside `_handle_capture` to use `_post_error` (it already does — but verify the message goes through). The current code is:

```python
            _post_error(
                client, command,
                f"❌ URL 가져오기 실패: {str(e)[:200]} — KMS에 저장하지 않았습니다.",
            )
```

This will redact via `_post_error`. No change needed.

Add structured logging to the dispatcher. Replace the body of `handle_kimbiseo_command`:

```python
    @app.command("/김비서")
    def handle_kimbiseo_command(ack, command, client, respond, logger):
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
```

- [ ] **Step 4: Run all tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/listeners/test_slash_commands.py -v
```

Expected: 25 PASS.

- [ ] **Step 5: Commit**

```bash
git add listeners/slash_commands.py tests/listeners/test_slash_commands.py
git commit -m "feat(slash_commands): redact secrets in error replies + structured per-invocation log"
```

---

## Task 9: Wire into app.py

**Files:**
- Modify: `app.py`

One-line import + one-line registration, mirroring commit `90f5736`'s `register_channel_events` pattern.

- [ ] **Step 1: Add the import**

In [app.py](../../../app.py) — the existing imports block has:

```python
from listeners.assistant import register_assistant
from listeners.approvals import register_approvals
from listeners.questions import register_questions
from listeners.channel_events import register_channel_events
```

Add one line after the channel_events import:

```python
from listeners.slash_commands import register_slash_commands
```

- [ ] **Step 2: Add the registration call**

The existing block:

```python
app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)
register_approvals(app)
register_questions(app)
register_channel_events(app)
```

Add one line after register_channel_events:

```python
register_slash_commands(app)
```

- [ ] **Step 3: Smoke-test the import path**

```
.venv/Scripts/python.exe -c "import app; print('app.py imports OK')"
```

Expected: `app.py imports OK` (no traceback).

- [ ] **Step 4: Run the full test suite**

```
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: `504 passed, 241 skipped` (479 baseline + 25 new).

- [ ] **Step 5: Commit**

```bash
git add app.py
git commit -m "feat(slash_commands): wire register_slash_commands into app.py"
```

---

## Task 10: Roadmap update + manual smoke gate

**Files:**
- Modify: `docs/superpowers/plans/2026-05-19-kimbiseo-remaining-roadmap.md`

Mark Section D1 (Phase 2 slash commands) as done. The 5-step manual smoke test is run BY THE HUMAN after they update the Slack manifest (Spec §6) — automated tests can't do that. This task lands the code; the manual gate is a separate, documented prerequisite for declaring D1 truly complete in production.

- [ ] **Step 1: Read the roadmap doc's D1 section**

```
.venv/Scripts/python.exe -c "import pathlib; p = pathlib.Path('docs/superpowers/plans/2026-05-19-kimbiseo-remaining-roadmap.md'); print('\n'.join(line for line in p.read_text(encoding='utf-8').splitlines() if 'D1' in line))"
```

Expected: lines mentioning D1 in the roadmap, including the `### D1: Phase 2` header.

- [ ] **Step 2: Replace D1's section heading with a DONE-marked variant**

Find the line:

```markdown
### D1: Phase 2 — Slash commands (~3 days)
```

Replace it with:

```markdown
### ~~D1~~ ✅ Code shipped 2026-05-19 — Phase 2 slash commands (manual smoke pending Slack manifest update)
```

And immediately below the original `**Status:**` line, append:

```markdown

**Implementation:** Landed in this session's commits (after `99cf48d`): dispatcher + 3 subcommand handlers + 25 new tests. Spec at [docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md](../specs/2026-05-19-phase-2-slash-commands-design.md). Plan at [docs/superpowers/plans/2026-05-19-phase-2-slash-commands.md](2026-05-19-phase-2-slash-commands.md).

**User action required to declare D1 complete in production:**
1. Update Slack manifest per spec §6.1 (`/김비서` slash command + `should_escape: false`).
2. Add scopes per spec §6.2 (`commands`, `channels:history`; optionally `groups:history` / `im:history` / `mpim:history`).
3. Click "Reinstall to Workspace" in api.slack.com.
4. Run the 5-step manual smoke per spec §8.4 (autocomplete shows `/김비서`; ask/research/capture × URL × permalink all green; zero `outcome=error` log lines).
```

- [ ] **Step 3: Commit the roadmap update**

```bash
git add docs/superpowers/plans/2026-05-19-kimbiseo-remaining-roadmap.md
git commit -m "docs(roadmap): mark D1 (Phase 2 slash commands) code-shipped, manual smoke pending"
```

- [ ] **Step 4: Hand off the manual smoke checklist to the user**

Output the following to the human partner (not a code change — a runtime conversational hand-off):

```
Phase 2 code is in. To declare D1 complete in production:

1. Open api.slack.com/apps/<app-id>/app-manifest, add:
     features:
       slash_commands:
         - command: /김비서
           url: ""
           description: 김비서에게 명령
           usage_hint: ask|research|capture <인자>
           should_escape: false

2. In OAuth scopes, ensure `commands` + `channels:history` are present.
   Optionally add `groups:history`, `im:history`, `mpim:history` if you
   want capture-from-private-channel permalinks.

3. Click "Reinstall to Workspace" → approve scopes.

4. In any channel where the bot is a member:
     /김비서                           → usage card
     /김비서 ask kimbiseo이 뭐야        → threaded answer ~10s
     /김비서 research BEMS 시장 동향    → progress card + KMS page 3-5min
     /김비서 capture https://en.wikipedia.org/wiki/Korea  → KMS page
     /김비서 capture <slack-permalink-of-prior-message>   → KMS page
       with original author as participant

5. Tail .omc/logs and confirm: zero `outcome=error` log lines across
   the 5 commands above.
```

---

## Self-review (executed inline 2026-05-19)

**1. Spec coverage:**
- §1 Goal — Task 1 sets up the surface; Tasks 2/3/5-7 implement the three subcommands.
- §2 Decisions D1 (state model) — Task 2 step 3 (`thread_ts = resp["ts"]`) + reuse in Tasks 3, 5-7.
- §2 D2 (in-channel) — all `chat_postMessage` calls use `channel_id` from the command payload; no `respond()` used for final answers.
- §2 D3 (hybrid) — Tasks 2/3 wire `agent.run`; Tasks 5-7 wire direct path.
- §2 D4 (input cascade) — Tasks 4 (detect) + 5 (text) + 6 (URL) + 7 (permalink with fallback).
- §3 Architecture — Tasks 1 + 9 cover the module shape and app.py wiring.
- §4 Components — Tasks 1 (dispatcher + parser + usage), 2/3/5/6/7 (handlers), 8 (sanitization + log).
- §5 Data flow — each sub-flow is reproduced step-by-step in the matching task.
- §6 Slack manifest — Task 10 step 4 hands the manifest checklist to the user.
- §7 Error handling — Task 6 (URL fail), Task 7 (permalink cascade), Task 8 (sanitization + structured log). Cases #1-12 from the spec all reachable.
- §8 Testing strategy — Tasks 1-8 collectively land 25 tests across the 4 groups; Task 9 runs the full suite; Task 10 hand-off documents the 5-step manual smoke.
- §9 Out of scope — no Phase 3 work, no profile system, no `respond()` for final answers — verified.

No gaps.

**2. Placeholder scan:** None of "TBD", "TODO", "implement later", "Add appropriate error handling" appear in any task. Every code step has full code. Every command has the exact invocation.

**3. Type consistency:**
- `_parse_subcommand` returns `tuple[str, str]` — used consistently in dispatcher and tests.
- `_detect_capture_kind` returns `tuple[str, str]` — used consistently.
- `_resolve_permalink_to_text` returns `dict | None` — caller checks `is not None` in Task 7.
- `kms_record_slack_thread` kwargs match `services/notion_kb.py:214` (verified via grep during spec self-review).
- `web_fetch.fetch` signature matches `services/web_fetch.py:26` (verified during spec self-review).
- `agent_run` kwargs match `services/agent.py::run` (used in `listeners/channel_events.py` from commit `90f5736` — same shape).
- `_sanitize_tool_error` matches `services/agent.py:34-44` (verified during spec self-review).
- `BLOCKS_POSTED_SENTINEL` matches `services/agent.py:95` (verified).

All types consistent.

---

## Acceptance metrics

| Metric | Target | Check |
|---|---|---|
| Full test suite | `504 passed, 241 skipped` | Task 9 step 4 |
| All tasks committed | 10 commits with `feat(slash_commands):` or `docs(roadmap):` prefix | `git log --oneline dev ^99cf48d` |
| User-action smoke ready | 5-step checklist delivered | Task 10 step 4 hand-off |
| Spec coverage | every spec section maps to a task | Self-review §1 above |
