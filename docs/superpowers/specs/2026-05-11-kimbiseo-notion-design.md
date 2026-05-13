# 김비서 (Kimbiseo) — Slack AI Assistant with Notion Integration

**Spec date:** 2026-05-11
**Status:** Draft, pending user review
**Project root:** `c:\Users\Nam\Desktop\Slack-App\` (working directly, not in a subfolder)
**Reference guide:** `kimbiseo_slack_bot_guide.md`

---

## 1. Goal

Build a Slack assistant ("김비서") for TheKIE Digital Platform Center that:

1. Answers free-conversation queries in Korean via Anthropic Claude (`claude-sonnet-4-5`).
2. Searches, reads, summarizes, creates, and appends Notion pages on demand, using **tool calling** to decide when to hit Notion.
3. Runs locally today via Slack Socket Mode, and is structured so the same code can be deployed to a server later (Scenario A) without rewriting business logic.

Scope expands on the reference guide, which restricts today's PoC to free conversation only. This spec includes the Notion integration from the start.

---

## 2. Non-goals

The following are intentionally excluded from this build:

- **Streaming responses** — `chat.startStream` deferred to Phase 3 of the reference guide.
- **Cross-process / persistent conversation history** — Phase 4 (Redis / Postgres) of the reference guide.
- **User-level authorization & audit logging** — Phase 5 of the reference guide.
- **HTTP transport** — Phase 6 (server deployment) reuses the same code; only the entrypoint in `app.py` changes.
- **Generic "update any block in any page"** — risky and rarely wanted. We expose append-only writes.
- **Government subsidy search (정부 지원사업)** — feature (C) in the guide, separate task.

---

## 3. Architecture

### 3.1 Module layout

```
Slack-App/
├── .env                          # Secrets (gitignored)
├── .gitignore
├── README.md
├── requirements.txt
├── kimbiseo_slack_bot_guide.md   # Reference guide (already exists)
├── app.py                        # Bolt entrypoint — thin transport layer
├── listeners/
│   ├── __init__.py
│   └── assistant.py              # Slack Assistant class handlers
├── services/
│   ├── __init__.py
│   ├── agent.py                  # Agentic tool-call loop (replaces guide's claude.py)
│   └── notion.py                 # Notion API wrapper (4 tool implementations)
├── prompts/
│   ├── __init__.py
│   ├── system_kr.py              # Korean system prompt
│   └── tools.py                  # JSON Schema declarations for Notion tools
└── docs/
    └── superpowers/specs/
        └── 2026-05-11-kimbiseo-notion-design.md   # This file
```

### 3.2 Layer responsibilities

| Layer | Knows about | Does not know about |
|---|---|---|
| `app.py` | Bolt `App`, transport (Socket Mode today, HTTP later), `.env` loading | Anthropic, Notion, system prompts |
| `listeners/assistant.py` | Slack events (`thread_started`, `user_message`, `app_mention`), suggested prompts | Anthropic SDK calls, Notion SDK calls |
| `services/agent.py` | Anthropic SDK, tool-call loop control, thread history dict | Slack APIs, Notion SDK internals (only the public `services.notion` functions) |
| `services/notion.py` | `notion-client` SDK, markdown ↔ Notion block conversion | Anthropic, Slack |
| `prompts/` | Static strings + JSON Schemas | All SDKs |

The layering principle: each module can be unit-tested by stubbing its dependencies, and swapping Slack for another chat transport (or Claude for another model) is a localized change.

### 3.3 Data flow for one user message

```
1. User types in Slack (DM or @mention in channel)
2. Slack Socket Mode delivers event to app.py
3. listeners/assistant.py receives → calls services.agent.run(text, thread_ts)
4. services/agent.py:
   a. Loads thread history (in-memory dict keyed by thread_ts)
   b. Calls anthropic.messages.create() with tools=NOTION_TOOLS
   c. If stop_reason == "tool_use":
       - Extract tool_use blocks
       - For each, call corresponding services/notion.py function
       - Append tool_result blocks to messages
       - Loop back to (b). Max 8 iterations.
   d. When stop_reason == "end_turn", extract final text
   e. Save trimmed history (last 20 messages) back to in-memory dict
5. listeners/assistant.py calls say(text) → Slack delivers to user
```

---

## 4. Notion tool surface

Exactly four tools are exposed to Claude. Their JSON schemas live in `prompts/tools.py`; their implementations live in `services/notion.py`.

### 4.1 `notion_search`

| Field | Value |
|---|---|
| Description (Korean, shown to Claude) | "Notion 워크스페이스에서 페이지 또는 데이터베이스를 검색합니다. 사용자가 특정 주제·문서·페이지에 대해 물을 때 사용하세요." |
| Inputs | `query: string` (required), `page_size: integer` (default 10, max 20) |
| Returns | JSON array of `{id, title, url, last_edited_time}` |
| Notion API | `POST /v1/search` |

### 4.2 `notion_read_page`

| Field | Value |
|---|---|
| Description (Korean) | "Notion 페이지의 전체 본문(제목 + 모든 블록)을 마크다운으로 가져옵니다. 검색 결과를 요약하거나 인용하기 전에 사용합니다." |
| Inputs | `page_id: string` (required) |
| Returns | `{title, url, markdown}` |
| Notion API | `GET /v1/pages/{id}` + recursive `GET /v1/blocks/{id}/children` |

The recursive block fetch handles nested toggles, columns, and bulleted lists. Block-to-markdown conversion handles these block types: paragraph, heading_1/2/3, bulleted_list_item, numbered_list_item, to_do, quote, code, divider, callout, toggle. Unknown block types render as `[unsupported block: {type}]`.

### 4.3 `notion_create_page`

| Field | Value |
|---|---|
| Description (Korean) | "지정한 상위 페이지 아래에 새 페이지를 생성합니다. 회의록·메모·로그를 저장할 때 사용합니다." |
| Inputs | `parent_page_id: string` (required), `title: string` (required), `markdown_body: string` (optional) |
| Returns | `{id, url}` |
| Notion API | `POST /v1/pages` with `parent.page_id` set |

Markdown-to-blocks conversion supports the same subset as 4.2 in reverse.

### 4.4 `notion_append_blocks`

| Field | Value |
|---|---|
| Description (Korean) | "기존 Notion 페이지 하단에 마크다운 내용을 추가합니다. 기존 내용은 보존되며, 새 블록이 마지막에 추가됩니다." |
| Inputs | `page_id: string` (required), `markdown_body: string` (required) |
| Returns | `{appended_block_count: integer}` |
| Notion API | `PATCH /v1/blocks/{id}/children` |

**Why no generic update tool:** Notion's update API is block-by-block. A "rewrite this page" tool destroys formatting, embedded mentions, and inline equations. Append covers the realistic write use cases (meeting notes, status updates, log entries) safely.

---

## 5. Agentic loop details

### 5.1 Algorithm

```python
MAX_ITERATIONS = 8
MAX_HISTORY = 20  # messages kept per thread
THREAD_HISTORY: dict[str, list[dict]] = {}

def run(user_text: str, thread_ts: str) -> str:
    history = THREAD_HISTORY.get(thread_ts, [])
    messages = history + [{"role": "user", "content": user_text}]

    for iteration in range(MAX_ITERATIONS):
        is_last = iteration == MAX_ITERATIONS - 1
        kwargs = {
            "model": "claude-sonnet-4-5",
            "max_tokens": 2048,
            "system": SYSTEM_PROMPT_KR,
            "messages": messages,
        }
        if not is_last:
            kwargs["tools"] = NOTION_TOOLS

        resp = client.messages.create(**kwargs)
        messages.append({"role": "assistant", "content": resp.content})

        if resp.stop_reason == "end_turn" or is_last:
            break

        tool_blocks = [b for b in resp.content if b.type == "tool_use"]
        tool_results = [_execute_tool(b) for b in tool_blocks]
        messages.append({"role": "user", "content": tool_results})

    THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
    return _extract_text(resp.content)
```

### 5.2 Tool execution

`_execute_tool(block)` dispatches on `block.name` to one of the four `services.notion` functions. On exception, it returns a `tool_result` block with `is_error=True` and the exception message — Claude can then apologize or retry differently.

### 5.3 Loop budget exhaustion

On the final iteration the API call is made **without `tools=`**, forcing Claude to produce a text response instead of asking for more tool calls. This guarantees the user always gets a textual answer.

---

## 6. Conversation history

| Property | Decision |
|---|---|
| Storage | In-memory Python dict, module-level in `services/agent.py` |
| Key | Slack `thread_ts` (channel + thread identifier) |
| Eviction | Trim to last 20 messages on each turn |
| Persistence | None. Resets on process restart. |
| Concurrency | Single process / Socket Mode handler is single-threaded for events; no locking needed. |

Acceptable for the PoC. Path to Redis-backed persistence (Phase 4): replace the `dict` with a `redis.Redis` JSON adapter — no other code changes.

---

## 7. Configuration & secrets

All secrets are read from environment variables via `python-dotenv`. The `.env` file is loaded once in `app.py`; modules below it call `os.environ[...]` directly.

| Variable | Source | Used by |
|---|---|---|
| `SLACK_BOT_TOKEN` | Slack app install (xoxb-) | `app.py` |
| `SLACK_APP_TOKEN` | Slack App-Level Token (xapp-) | `app.py` |
| `SLACK_SIGNING_SECRET` | Slack Basic Information | `app.py` (unused in Socket Mode, kept for HTTP migration) |
| `ANTHROPIC_API_KEY` | https://console.anthropic.com | `services/agent.py` |
| `NOTION_API_KEY` | Notion Internal Integration secret | `services/notion.py` |

`.env` is in `.gitignore`. Tokens are never logged or echoed back to the user.

---

## 8. Setup steps (additions to the reference guide)

A new **Step 0: Notion setup** is inserted before the guide's Step 1.

### Step 0: Notion setup

1. Open https://www.notion.so/profile/integrations → **New integration** → Type: **Internal**, Name: `kimbiseo`, Workspace: your workspace.
2. Capabilities: ✅ Read content, ✅ Update content, ✅ Insert content. Save and copy the **Internal Integration Secret**.
3. In Notion, open the top-level page or database that should be reachable (e.g., "TheKIE 디지털플랫폼센터"). Top-right ••• → **Connections** → **+ Add** → search "kimbiseo" → connect. Children inherit access.
4. Paste the secret into `.env` as `NOTION_API_KEY=...` (never paste tokens into chat, commits, or screenshots).
5. Verify with:
   ```powershell
   python -c "from notion_client import Client; import os; from dotenv import load_dotenv; load_dotenv(); print(len(Client(auth=os.environ['NOTION_API_KEY']).search().get('results', [])))"
   ```
   Expected: a non-zero count. Zero = no pages shared with the integration yet.

### Modifications to the guide's Step 2

- `requirements.txt` adds `notion-client>=2.2.1`.
- `.env` template adds `NOTION_API_KEY=`.
- File list adds: `services/agent.py`, `services/notion.py`, `prompts/tools.py`.
- `services/claude.py` from the guide is **replaced** by `services/agent.py`.
- `listeners/assistant.py` calls `agent.run(text, thread_ts)` instead of `reply(text)`.
- System prompt addendum (appended to `SYSTEM_PROMPT_KR`):

  > "당신은 Notion 도구를 사용할 수 있습니다. 사용자가 페이지를 찾아달라거나, 페이지 내용을 요약·인용하거나, 새 페이지를 만들거나, 기존 페이지에 내용을 추가해 달라고 요청하면 적절한 도구를 자동으로 호출하세요. Notion에서 가져온 정보를 인용할 때는 출처 페이지 URL을 함께 제시하세요. 도구가 오류를 반환하면 사용자에게 어떤 단계에서 문제가 생겼는지 알려주세요."

### Modifications to the guide's Step 3 — first run

No changes. Same `python app.py` command, same expected output. Additional smoke test added in Step 4.

---

## 9. Validation scenarios

The guide's existing four tests stay. Add two more:

### Test 5: Notion search + read

Input (in Slack DM): `우리 워크스페이스에서 'EMS' 관련 페이지 찾아서 가장 최근 거 요약해줘`
Expected: Claude calls `notion_search`, then `notion_read_page` on the top result, then responds with a Korean summary citing the page URL.

### Test 6: Notion append

Input: `[some shared page URL]에 오늘 회의 결과 '플랫폼 로드맵 확정' 한 줄 추가해줘`
Expected: Claude calls `notion_append_blocks` with the page ID from the URL and the content. Verifies the new block appears at the bottom of the page in Notion.

---

## 10. Open questions / known limitations

- **Markdown ↔ block conversion fidelity:** Tables, embeds, mentions, equations are not in scope. We fall back to plain-text representation. Acceptable for PoC; revisit in Phase 2 if users need richer fidelity.
- **Rate limits:** Notion API allows ~3 requests/second per integration. The agentic loop with worst-case 8 iterations × N tool calls per iteration could in theory hit this. Not addressing in PoC; will surface as 429 errors if it happens.
- **Token cost:** Each agentic iteration sends the full thread history + accumulated tool results. With 20-message cap and 8 iterations, an extreme case is ~30k input tokens per user message. Acceptable for internal PoC traffic.
- **Repository is not yet a git repo:** Project root is not initialized as git. The reference guide assumes git (it specifies `.gitignore`). The implementation plan should `git init` early so `.env` is protected before any secrets are added.

---

## 11. Deployment migration path (Scenario A)

When moving from laptop Socket Mode to server HTTP later:

1. Replace the bottom of `app.py`:
   ```python
   # Old (Socket Mode):
   SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()

   # New (HTTP over Flask/FastAPI):
   from slack_bolt.adapter.flask import SlackRequestHandler
   handler = SlackRequestHandler(app)
   # ... wire into Flask route
   ```
2. Set the same env vars on the server. `SLACK_APP_TOKEN` becomes unused.
3. In the Slack app manifest, turn off Socket Mode and add `request_url`.
4. Replace in-memory `THREAD_HISTORY` dict with a Redis client (same `dict`-like interface). Phase 4 work.

No changes to `listeners/`, `services/`, or `prompts/` are required.
