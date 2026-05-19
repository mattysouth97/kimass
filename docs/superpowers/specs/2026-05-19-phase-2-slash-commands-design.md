# Phase 2 — Slack Slash Commands Design

**Status:** Approved 2026-05-19
**Parent spec:** [2026-05-16-kimbiseo-product-redefinition-design.md §8.3](2026-05-16-kimbiseo-product-redefinition-design.md)
**Roadmap entry:** [2026-05-19-kimbiseo-remaining-roadmap.md §D1](../plans/2026-05-19-kimbiseo-remaining-roadmap.md#d1-phase-2--slash-commands-3-days)
**Estimated build:** ~3 days
**Audience:** the agent that will write the implementation plan; future maintainers; the human partner reviewing the rollout.

---

## 1. Goal

Add three subcommands under one Slack slash command `/김비서` so users can invoke the bot from any channel without DMing it or @mentioning it:

| Subcommand | Purpose |
|---|---|
| `/김비서 ask <q>` | Quick KB-first answer (Flow A in the parent spec) |
| `/김비서 research <q>` | Deep research with DR-B progress loop (Flow B) |
| `/김비서 capture <input>` | Direct KMS capture of a URL, Slack permalink, or raw text (Flow C) |

This is **Phase 2** of the flywheel rollout: Phase 1 (DM Assistant + @mention) shipped 2026-05-16; Phase C (W7 L0-L4 refactor) verified live 2026-05-19. Phase 3 (message shortcuts + workflow builder) follows after ≥1 week of Phase 2 usage.

## 2. Decisions (from brainstorm 2026-05-19)

| # | Decision | Reasoning |
|---|---|---|
| D1 | **State model:** each invocation starts a fresh thread. The bot's first `chat_postMessage` response in the channel becomes the thread root. `thread_ts = response.ts`. Follow-ups (`ask_user_question` Block Kit, agent.run resumption) reuse that thread. | Slack doesn't pass `thread_ts` to slash commands by default. Synthetic keys are invisible to debug; full statelessness kills follow-up flows. Posting the thread-root message makes the session a real Slack thread that any channel member can join. |
| D2 | **Visibility:** all three subcommands respond in-channel (ack + final answer). No ephemeral, no per-command flags. | Surface = privacy contract: channel = public, DM = private. Matches Notion/Linear/etc. norms. Per-command flags are YAGNI. |
| D3 | **Agent integration:** hybrid. `/ask` and `/research` ride the existing `services.agent.run` loop with the parsed question as `user_text`; `/research` prepends the literal string `"/김비서 research "` (the existing system prompt at [prompts/system_kr.py:447](../../../prompts/system_kr.py#L447) explicitly recognizes `/김비서 research <주제>` as a `tier='deep'` trigger). `/capture` bypasses the agent loop entirely — direct fetch → KMS write. | Each command runs the machinery it actually needs. Capture doesn't need LLM reasoning, so paying for a multi-iteration agent loop adds latency and unpredictability with no payoff. The research hint reuses the trigger phrase already wired into the system prompt instead of inventing a new marker. |
| D4 | **Capture input:** detect Slack permalink → URL → raw text (in that order). Permalink resolves via `conversations.history`; URL via `services.web_fetch.fetch(url, max_chars=5000)`; text is stored verbatim. Failed permalink resolution falls through to URL kind (and then URL fetch failure → error reply). | Bridges Phase 2 to Phase 3's message-right-click shortcut, which will produce the same permalink shape. The cascading fallback turns config drift (missing `channels:history` scope) into a clear error message rather than silent corruption. |

## 3. Architecture

```
                       Slack workspace
                              │
              POST /commands  ▼
                  ┌────────────────────┐
                  │  Bolt SocketMode   │
                  │  receives command  │
                  └────────┬───────────┘
                           │ ack() ─────── (must be < 3 sec)
                           ▼
              ┌──────────────────────────────────────────┐
              │  listeners/slash_commands.py             │
              │  register_slash_commands(app)            │
              │  @app.command("/김비서")                  │
              │     dispatcher → _handle_{ask|           │
              │                      research|capture}   │
              └──────────────────────────────────────────┘
                           │
       ┌───────────────────┼───────────────────┐
       ▼                   ▼                   ▼
  _handle_ask        _handle_research     _handle_capture
  agent.run(q)        agent.run(           direct fetch +
                       "[hint] " + q)      kms_record_slack_thread
       │                   │                   │
       └──── chat_postMessage(channel, thread_ts=response.ts)
```

**Module shape:** new `listeners/slash_commands.py` with `register_slash_commands(app)`. Uniform with `register_assistant` / `register_approvals` / `register_questions` / `register_channel_events` (the last one shipped this session, commit `90f5736`).

**`app.py` change:** one import line + one registration call. Nothing else.

**Out of scope:**
- No new agent profile (no `services.agent_router` revival).
- No changes to the agent loop, system prompt, or W7 deep_research pipeline.
- No pre-building of Phase 3's shortcut handler (the permalink path is left open for it to share later).

## 4. Components

### 4.1 Dispatcher

```python
def register_slash_commands(app: Any) -> None:
    @app.command("/김비서")
    def handle_kimbiseo_command(ack, command, client, respond, logger):
        ack()  # MUST be line 1 (pre-commit test in §8 pins this)
        subcommand, args = _parse_subcommand(command.get("text", ""))
        try:
            if subcommand == "ask":
                _handle_ask(client, command, args, logger)
            elif subcommand == "research":
                _handle_research(client, command, args, logger)
            elif subcommand == "capture":
                _handle_capture(client, command, args, logger)
            else:
                _post_usage(client, command)
        except Exception:
            logger.exception("slash command failure")
            _post_error(client, command, "처리 중 오류가 발생했습니다.")
```

### 4.2 Sub-handlers

| Function | Responsibility |
|---|---|
| `_handle_ask(client, command, args, logger)` | Validate args non-empty → post ack bubble → capture `thread_ts` → `agent_run(user_text=args, thread_ts, channel_id, slack_client, user_id)` → post answer in thread (skip if `BLOCKS_POSTED_SENTINEL`). |
| `_handle_research(client, command, args, logger)` | Same as ask, but `user_text = f"/김비서 research {args}"` — this string is the trigger phrase the system prompt already recognizes for `tier='deep'`. Ack bubble text mentions "예상 3-5분". |
| `_handle_capture(client, command, args, logger)` | Direct path. See §5.3 data flow. |

### 4.3 Helpers (same module)

```python
_SLACK_PERMALINK_RE = re.compile(
    r"https://[a-zA-Z0-9.-]+\.slack\.com/archives/([CDG][A-Z0-9]+)/p(\d+)"
)

def _parse_subcommand(text: str) -> tuple[str, str]:
    """'research BEMS 동향' → ('research', 'BEMS 동향')."""

def _detect_capture_kind(input_text: str) -> tuple[str, str]:
    """Returns ('permalink' | 'url' | 'text', normalized_input)."""

def _resolve_permalink_to_text(client, permalink: str) -> dict | None:
    """Slack permalink → {text, author_user_id, ts, channel_id} via
    conversations.history. Returns None on access failure (caller falls
    through to URL kind)."""

def _post_usage(client, command) -> None:
    """In-channel usage card with three examples."""

def _post_error(client, command, msg: str) -> None:
    """In-channel error reply. Runs msg through services.agent._sanitize_tool_error
    before posting so tokens/URLs are redacted."""
```

### 4.4 Dependencies (all existing)

| Module | Used for |
|---|---|
| `services.agent.run` | ask + research |
| `services.agent.BLOCKS_POSTED_SENTINEL` | suppress duplicate answer post when Block Kit was already emitted |
| `services.agent._sanitize_tool_error` | error message redaction |
| `services.notion_kb.kms_record_slack_thread` | capture → KMS write |
| `services.web_fetch.fetch` | capture URL → content |
| `services.slack_feedback.run_with_heartbeat` | wrap the agent calls in case W7 stalls |

### 4.5 `app.py` diff

```python
from listeners.slash_commands import register_slash_commands
# ...
register_slash_commands(app)
```

That's it. No other change.

## 5. Data flow

### 5.1 Flow A — `/김비서 ask <q>`

```
1. Slack POST → handle_kimbiseo_command
2. ack()                              # < 3 sec, empty body
3. _handle_ask:
     if not args: _post_error(client, command, "질문 인자가 필요합니다.")
     resp = client.chat_postMessage(
         channel = command["channel_id"],
         text    = f"💬 <@{command['user_id']}>의 질문을 처리 중…\n> {args}",
     )
     thread_ts = resp["ts"]
4. answer = run_with_heartbeat(
       lambda msg: client.chat_postMessage(
           channel=command["channel_id"], thread_ts=thread_ts, text=msg),
       lambda: agent_run(
           user_text   = args,
           thread_ts   = thread_ts,
           channel_id  = command["channel_id"],
           slack_client = client,
           user_id     = command["user_id"],
       ),
   )
5. if answer != BLOCKS_POSTED_SENTINEL:
     client.chat_postMessage(channel=…, thread_ts=thread_ts, text=answer)
```

### 5.2 Flow B — `/김비서 research <q>`

Identical to 5.1 except:
- Step 3 ack: `"🔍 <@{user_id}>의 깊이 조사 시작…\n> {args}\n예상 3-5분."`
- Step 4 `user_text = f"/김비서 research {args}"`

The literal `/김비서 research <주제>` string is the trigger phrase already documented in [prompts/system_kr.py:447](../../../prompts/system_kr.py#L447) as a `tier='deep'` trigger. Reusing it means no new prompt logic to maintain — the bot recognizes the slash-command form whether it arrives via slash command or @mention. W7's 5-stage progress callbacks already `chat_postMessage` into the thread on their own — no new wiring.

### 5.3 Flow C — `/김비서 capture <input>`

```
1. ack()
2. kind, normalized = _detect_capture_kind(args)
3. if kind == "permalink":
       resolved = _resolve_permalink_to_text(client, normalized)
       if resolved is None:
           kind = "url"          # fall through (D4)
       else:
           text = resolved["text"]
           author_id = resolved["author_user_id"]
           original_link = normalized
   if kind == "url":
       try:
           text = web_fetch.fetch(normalized, max_chars=5000)["content"]
       except Exception as e:
           _post_error(client, command,
               f"❌ URL 가져오기 실패: {sanitize(e)} — KMS에 저장하지 않았습니다.")
           return
       author_id = command["user_id"]
       original_link = normalized
   if kind == "text":
       text = args
       author_id = command["user_id"]
       original_link = ""
4. resp = client.chat_postMessage(
       channel = command["channel_id"],
       text    = "📎 캡처 중…",
   )
   thread_ts = resp["ts"]
5. body_blocks = build_capture_body(kind, source=original_link or "(직접 입력)", text=text)
6. page = kms_record_slack_thread(
       name           = _derive_title(text, max_chars=80),
       participants   = sorted({author_id, command["user_id"]}),
       date           = datetime.now(),
       original_link  = original_link,
       body_blocks    = body_blocks,
       triggered_by   = command["user_id"],
   )
7. client.chat_postMessage(
       channel=command["channel_id"], thread_ts=thread_ts,
       text=f"✅ KMS에 저장 완료\n📄 <{page.url}|{page.name}>",
   )
```

Where `build_capture_body(kind, source, text)` returns Notion blocks following the same `# Sources` + `# Raw Notes` shape used by W7's `kms_record_research_session`. Reuses `services.notion._markdown_to_blocks`.

### 5.4 Unknown subcommand

`_post_usage(client, command)` posts an in-channel message:

```
사용법:
  /김비서 ask <질문>           빠른 KB-우선 답변
  /김비서 research <질문>      딥리서치 (3-5분, KMS에 자동 기록)
  /김비서 capture <URL|텍스트>  KMS에 캡처
```

## 6. Slack manifest changes (user-action items)

Code in this PR will not work until you update the Slack app manifest in `api.slack.com/apps/<app-id>/app-manifest`.

### 6.1 Manifest YAML diff

```yaml
features:
  slash_commands:
    - command: /김비서
      url: ""              # Socket Mode — no HTTP URL
      description: 김비서에게 명령
      usage_hint: ask|research|capture <인자>
      should_escape: false   # preserves '<' in Slack permalink URLs
```

### 6.2 Scope checklist

| Scope | Need it? |
|---|---|
| `commands` | Yes — required to receive `/김비서` invocations |
| `chat:write` | Already present (used by @mention handler) |
| `channels:history` | Yes — `_resolve_permalink_to_text` reads via `conversations.history` |
| `groups:history` / `im:history` / `mpim:history` | Optional — enables permalink-capture from private channels / DMs / mpim |

After saving the manifest, click "Reinstall to Workspace" and approve the new scopes.

### 6.3 Per-environment

| Env | What to do |
|---|---|
| Local dev | Restart `app.py`. Bolt picks up the new handler at next start. |
| Fly.io production | `fly deploy`. Container picks up the new code containing `register_slash_commands(app)`. |

No `.env` change. No new env vars. No `fly secrets set`.

## 7. Error handling

| # | Failure | Handling |
|---|---|---|
| 1 | Unknown subcommand | `_post_usage` |
| 2 | Empty args | `_post_error` with example for that subcommand |
| 3 | 3-sec ack misses | Prevented by pinning `ack()` as line 1 (§8 test) |
| 4 | `chat_postMessage` fails (bot not in channel) | Catch `SlackApiError`, fall back to `respond()` ephemeral with "봇을 채널에 초대해주세요: /invite @김비서" |
| 5 | `agent.run` raises (Anthropic 429, 5xx, malformed history) | Catch around the heartbeat call; post `"처리 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."` in thread; existing `_sanitize_loaded_history` self-heals next turn |
| 6 | W7 wall-clock cap exceeded | Existing W7 budget cap surfaces partial result via `[KIMBISEO_TIMEOUT]`; no new handling |
| 7 | `/capture` URL fetch fails | `_handle_capture` posts `"❌ URL 가져오기 실패: {sanitized}"` and skips KMS write |
| 8 | `/capture` permalink resolve fails | Fall through to URL kind (D4) — already cascades to case #7 if URL fetch also fails |
| 9 | KMS write fails | Existing partial-write log line from commit `5da72e4`; user-facing reply: `"❌ KMS 저장 실패: {sanitized}. 통합 권한을 확인해주세요."` |
| 10 | `ask_user_question` Block Kit posted but user never clicks | Existing FIFO eviction in `services/question_blocks._PENDING` (256 cap) |
| 11 | Concurrent identical `/capture` invocations | Acceptable — Notion has no dedup invariant; user can search KMS to verify |
| 12 | User invokes from inside an existing thread | Bot's reply lands at channel root, not user's thread. Usage card notes: "기존 스레드에서 이어가려면 @김비서 멘션을 사용하세요." |

### Sanitization

All user-facing error strings pass through `services.agent._sanitize_tool_error` before reaching `chat_postMessage`. Reuses the existing redactor that strips URLs and tokens (`xoxb-`, `xapp-`, `ntn_`, `sk-ant-`, `secret_`).

### Logging

One structured INFO line per invocation:

```python
_log.info(
    "slash command %s: channel=%s user=%s args=%r duration_ms=%d outcome=%s",
    subcommand, command["channel_id"], command["user_id"],
    args[:120], duration_ms, outcome,
)
```

`outcome ∈ {"ok", "usage", "error"}`.

### Anti-patterns explicitly rejected

| Anti-pattern | Why we skip it |
|---|---|
| Retry logic in the handler | Agent loop + notion client already retry; another layer compounds latency |
| Rate limiting per user | Premature; surface via C5 token logs instead |
| Slack DM the user on error | Crosses surface boundary; errors stay in the channel of invocation |
| Use `respond()` for the final answer | Only 5-sec window after ack; unreliable for long flows. Final answers always go via `chat_postMessage`. |
| `try/except: pass` anywhere | Every catch logs |

## 8. Testing strategy

### 8.1 Unit tests — `tests/listeners/test_slash_commands.py`

~25-30 tests across 4 groups. Mocking pattern matches `tests/listeners/test_channel_events.py` (commit `90f5736`):

| Group | ~Count | Pin |
|---|---|---|
| Dispatcher contract | 5 | `ack()` is line 1; subcommand parser; unknown command → usage; empty text → usage; logger called |
| `_handle_ask` / `_handle_research` | 6 | Thread root creation; `agent.run` call shape; hint prefix on research; BLOCKS_POSTED_SENTINEL respected; in_channel visibility; heartbeat wrapping |
| `_handle_capture` | 10 | All 3 input-kind detection paths × (success + 2 failure modes) + edge cases (empty input, oversized text >5000 chars, permalink to private channel without scope) |
| Error & sanitization | 5 | Bot-not-in-channel fallback; token redaction in error messages; structured log line shape; missing-args usage card; sanitization across all 3 handlers |

### 8.2 Mocking boundaries

| Boundary | How mocked |
|---|---|
| Slack `app.command()` | `_RecordingApp` pattern (records handlers in a dict) |
| `services.agent.run` | `patch("listeners.slash_commands.agent_run")` |
| `services.notion_kb.kms_record_slack_thread` | `patch` directly |
| `services.web_fetch.fetch` | `patch` directly |
| `client.chat_postMessage` | `MagicMock` returning `{"ts": "1.0"}` |
| `client.conversations.history` | `MagicMock` returning `{"messages": [{"text": "...", "user": "U1", "ts": "..."}]}` |

### 8.3 Three load-bearing tests (sketches)

**ack-first invariant**
```python
def test_dispatcher_calls_ack_before_any_chat_postMessage():
    call_log = []
    ack = MagicMock(side_effect=lambda: call_log.append("ack"))
    client = MagicMock()
    client.chat_postMessage.side_effect = lambda **kw: (
        call_log.append("postMessage") or {"ts": "1.0"}
    )
    # ... invoke handler ...
    assert call_log[0] == "ack"
```

**research-hint-prefix**
```python
def test_research_prefixes_hint_to_user_text():
    with patch("listeners.slash_commands.agent_run") as agent:
        # ... invoke /김비서 research BEMS 동향 ...
    assert agent.call_args.kwargs["user_text"] == "/김비서 research BEMS 동향"
```

**permalink fallback ladder**
```python
def test_capture_permalink_failure_falls_through_to_url_kind():
    client = MagicMock()
    client.conversations.history.side_effect = SlackApiError(
        "missing_scope", {"error": "missing_scope"}
    )
    with patch("listeners.slash_commands.web_fetch.fetch",
               return_value={"content": "fetched"}) as fetch:
        # ... invoke /김비서 capture <permalink-shaped-url> ...
    fetch.assert_called_once()   # fell through to URL kind
```

### 8.4 Integration smoke (manual)

Documented in this spec, executed by the human after manifest reinstall:

1. `/김비서` in autocomplete shows the command.
2. `/김비서 ask kimbiseo이 뭐야` → ack bubble + threaded answer within ~10s.
3. `/김비서 research BEMS 시장 동향` → ack bubble + 5 progress updates + KMS page URL within ~3-5 min.
4. `/김비서 capture https://en.wikipedia.org/wiki/Korea` → "캡처 중" then "✅ KMS에 저장 완료" with Notion link.
5. `/김비서 capture <slack-permalink>` → KMS page with original author as participant.

### 8.5 Acceptance metrics

| Metric | Target |
|---|---|
| Full test suite | passes (479 + ~25 new ≈ 504) |
| All 5 manual smoke steps | green |
| `outcome=error` log lines on smoke | 0 |

### 8.6 Out of test scope

| Skipped | Why |
|---|---|
| Live Slack API in CI | Rate-limited + credentials shouldn't be in CI |
| Real Anthropic calls in unit tests | `agent.run` mocked; W7's own tests cover the live path |
| Real Notion writes | Mocked; `tests/integration/test_flywheel_e2e.py` already covers live KMS |
| Slack manifest validation | Manifest lives in api.slack.com, not in repo |

## 9. Out of scope (explicitly deferred)

| Item | Why deferred |
|---|---|
| Phase 3 message shortcut (`김비서: capture this`) | Phase 2 must ship + see ≥1 week of usage first |
| Phase 3 Workflow Builder steps | Same gate |
| Slack ephemeral / DM crossover for slash answers | D2 picked all-in-channel; per-command flag is YAGNI |
| Profile-per-subcommand system prompts | D3 picked hybrid; no per-subcommand profile needed |
| Slack manifest as code (auto-sync from a YAML in repo) | Real tool to consider for Phase 3; out of scope here |
| Migration from Socket Mode to HTTP transport | Documented in [CLAUDE.md](../../../CLAUDE.md); Phase D-ish |

## 10. Open questions

None at spec-write time. All four foundational design questions answered in §2.

## 11. Changelog

- **2026-05-19**: Spec written and approved. Brainstorm questions Q1-Q4 answered. Hand-off to writing-plans skill for implementation plan.
