# 김비서 (Kimbiseo) — Product Redefinition: Research Flywheel

> ⚠ **Partially superseded.** A KMS-integration revision dated 2026-05-16 (same day, later) overrides sections of this spec — see [2026-05-16b-kimbiseo-kms-integration-revision.md](2026-05-16b-kimbiseo-kms-integration-revision.md). Specifically: Q2 (Notion shape), Q3 (curation), Q5 (answer behavior), §3.4 (Notion KB shape), §4.1-§4.3 (modules), §5 (data flows). Tasks 1-4 of the implementation plan remain valid; Tasks 5-8 are rewritten in the revision and in the plan doc.

**Spec date:** 2026-05-16
**Status:** Approved (auto-approved via session-level authorization 2026-05-16); partially revised — see banner above
**Project root:** `c:\Users\Nam\Slack-App_v2\`
**Predecessor specs:**
- [2026-05-11-kimbiseo-notion-design.md](2026-05-11-kimbiseo-notion-design.md) — Notion CRUD foundation (still authoritative for layer boundaries, env-var hygiene, deployment migration path)
- [2026-05-13-kimbiseo-kb-capture-design.md](2026-05-13-kimbiseo-kb-capture-design.md) — **SUPERSEDED** by this spec. The May 13 spec assumed multi-user team workflows (Friday DM cycles, scheduled jobs, approval Block Kit UX). Subsequent product redefinition established: scale is solo-now-team-eventually; reactive-only (no scheduler); autonomous curation (no per-write approval). Code already shipped from May 13 (e.g., `notion_query_projects`) is retained where it serves the new product.
**Next step:** Invoke `superpowers:writing-plans` to produce the implementation plan for Phase 1.

---

## 1. Purpose

Redefine kimbiseo from an RFP-proposal-generation tool — which failed for the only user on every measurable axis (token-cap, wall-clock, surface fit, output quality, ceremony — diagnostic recorded in the project's auto-memory `project_kimbiseo_rfp_pipeline_broken.md`) — into a **research flywheel**: a Slack-native AI assistant that grows a structured Notion knowledge base through autonomous capture and curation, answers from that KB first with citations, and supports multiple Slack interaction surfaces to enable eventual team adoption.

The product's central purpose, in one sentence (verbatim from user's stated intent):

> **"Populate Notion and grow the DB source that the AI references."**

Success metric for Phase 1 is not per-task quality but **flywheel velocity**: does each use of the bot demonstrably make the next use better? If after a week of real usage, dossiers are not accumulating and KB-first answers are not citing prior dossiers, the flywheel has failed and Phases 2-3 do not ship.

---

## 2. Locked decisions (input to design)

These eight decisions were resolved through brainstorming on 2026-05-16. They are inputs to this design, not open questions.

| # | Decision | Value | Rationale |
|---|---|---|---|
| Q1 | User base | Option 3 — Solo now, team-eventually | Honest middle: optimize for one user today; preserve architectural doors for TheKIE Digital Platform Center colleagues |
| Q2 | Notion artifact shape | C + D — two databases (Capture Log + Topic Dossiers), markdown-flexible content | Capture log is cheap to write (no decision overhead); dossiers are canonical-reference (compound value) |
| Q3 | Curation mechanism | Autonomous | Bot decides log-only vs. dossier-update without user-per-write approval; reduces ceremony |
| Q4 | Workflow trigger | Request-driven | No ambient capture; no scheduled jobs; user-initiated only. Honors prior reactive-only design lockdown |
| Q5 | Answer behavior | KB-first, cite always | The flywheel's load-bearing commitment. Without KB-first reference, dossiers don't compound in value |
| Q6 | Interaction surfaces | All five — S1 DM, S2 @mention, S3 slash commands, S4 message shortcuts, S5 Workflow Builder | Phased: S1+S2 are Phase 1 (already shipped); S3 is Phase 2; S4+S5 are Phase 3 |
| Q7 | Deep research shape | DR-B — multi-step loop with progress updates | Honors token-cap and wall-clock physics; ~3-5 min steerable mid-flight; no black-box waits |
| Q8 | Output formatting | F-C hybrid — Block Kit cards for high-value moments, mrkdwn for conversational | Bot decides per-response based on content shape, not surface |

**Scope:**
- **Cut:** Marketing-materials AI generation (deferred to a separate future spec)
- **Dormant:** RFP (autonomous + writer modes) and Figma/Design agent kept env-gated for potential future team use; not actively maintained in Phase 1

**Implementation approach:** Approach 3 — phased rollout (Phase 1: flywheel core / Phase 2: slash commands / Phase 3: shortcuts + workflow builder) with a **mandatory 3-5 day usage pause** between Phase 1 and Phase 2.

---

## 3. Architecture

### 3.1 Module layout (deltas to current repo)

```
services/
├── notion.py              [MODIFY: thin wrappers stay; new two-DB methods added]
├── notion_kb.py           [MODIFY: extend to manage Capture Log + Topic Dossiers]
├── curator.py             [NEW: autonomous log-vs-dossier decision, ~haiku-tier]
├── deep_research.py       [NEW: DR-B multi-step loop with progress callbacks]
├── response_blocks.py     [NEW: F-C hybrid Block Kit + mrkdwn composer]
├── projects.py            [KEEP: existing notion_query_projects support]
├── agent.py               [MODIFY: strip router; single profile; progress-callback plumbing]
├── web_search.py          [KEEP]
├── thread_state.py        [KEEP: existing protocol + adapters]
├── sqlite_thread_state.py [KEEP]

├── agent_router.py        [DELETE]
├── manus.py               [DELETE]
├── claude_code_delegate.py[DELETE]
├── slack_history.py       [DELETE]

(RFP-dormant — kept env-gated, not loaded by default)
├── propose_pipeline.py    [DORMANT]
├── proposal_*.py          [DORMANT]
├── hwpx_runner.py         [DORMANT]
├── chart_render.py        [DORMANT]
├── pdf_writer.py          [DORMANT]
├── docx_writer.py         [DORMANT]
├── rfp_extract.py         [DORMANT]
├── run_budget.py          [DORMANT]
├── slack_upload.py        [KEEP: used by dormant RFP; not Phase-1 path]

listeners/
├── assistant.py           [MODIFY: route new tool-call types; emit response_blocks]
├── questions.py           [KEEP: existing button handlers + Other modal]
├── slash_commands.py      [NEW: Phase 2 — S3]
├── shortcuts.py           [NEW: Phase 3 — S4]
├── workflow_builder.py    [NEW: Phase 3 — S5]

prompts/
├── tools.py               [MODIFY: slim to KB+research+g2b+ask; add deep_research, capture_event, update_dossier]
├── system_kr.py           [MODIFY: collapse to single profile; add KB-first rule; add Block Kit decision rule]
├── question_blocks.py     [KEEP: existing question UI]
├── agents/                [DELETE: planning_agent.py, design_agent.py, competitor_agent.py]

tests/                     [as-needed deletions + new test files; see §7]
```

### 3.2 Layer responsibilities (carries forward from May 11 spec §3.2)

The May 11 layering principle remains authoritative: each module is unit-testable by stubbing its dependencies; surface swaps (Slack → another transport, Claude → another model) are localized changes. New modules respect the same boundaries:

| New module | Knows about | Does not know about |
|---|---|---|
| `services/notion_kb.py` | `notion-client`, two DB schemas, dossier vs. log semantics | Slack, Anthropic, response composition |
| `services/curator.py` | Anthropic SDK (haiku-tier call), `notion_kb` query/write APIs | Slack, web search, schema details |
| `services/deep_research.py` | `web_search`, `web_fetch`, `curator` (final step), progress-callback protocol | Slack SDK, response composition |
| `services/response_blocks.py` | Slack Block Kit JSON schemas, mrkdwn rules | Anthropic, Notion, business logic |
| `listeners/slash_commands.py` (P2) | Bolt `@app.command`, surface-specific ack pattern | Anthropic, Notion |
| `listeners/shortcuts.py` (P3) | Bolt `@app.shortcut`, message-context capture | Anthropic, Notion |
| `listeners/workflow_builder.py` (P3) | Bolt workflow-step API, step input/output contracts | Anthropic, Notion |

### 3.3 High-level architecture (block diagram)

```
┌─────────────────────────────────────────────────────────────────┐
│                         SLACK SURFACES                          │
│  S1 Assistant DM   S2 @mention   S3 /slash   S4 shortcut   S5 WF│
│  [P1: shipped]     [P1: shipped] [P2: new]   [P3: new]    [P3]  │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
        Surface-specific listener (listeners/*.py)
        normalizes input → common ctx + user_message
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                  AGENT LOOP  (services/agent.py)                │
│   - Single system prompt (no router)                            │
│   - Tool dispatch with sanitized errors                         │
│   - KB-first rule baked into prompt                             │
│   - Progress-callback plumbing for DR-B                         │
└──────────────────────────────┬──────────────────────────────────┘
                               │ tool calls
                ┌──────────────┴──────────────┐
                ▼                              ▼
┌──────────────────────────┐    ┌──────────────────────────────┐
│  NOTION KB LAYER         │    │  RESEARCH ENGINE             │
│  services/notion_kb.py   │    │  services/deep_research.py   │
│  Two databases:          │    │  DR-B 4-round loop:          │
│   1. Capture Log         │    │   1. broad search            │
│   2. Topic Dossiers      │    │   2. narrow + fetch          │
│  ────────────────────    │    │   3. synthesize              │
│  services/curator.py     │    │   4. capture+dossier write   │
│  Autonomous: log vs.     │    │  Progress callbacks → Slack  │
│  update-dossier decision │    │  via response_blocks         │
└──────────────────────────┘    └──────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                  RESPONSE COMPOSER (F-C)                        │
│             services/response_blocks.py  ← NEW                  │
│  Block Kit builders + mrkdwn helpers. System prompt rule:       │
│  structured-content → Block Kit ; chat-ack → mrkdwn             │
└─────────────────────────────────────────────────────────────────┘
```

### 3.4 Notion KB shape

Two databases, both under a configurable workspace parent.

**Database 1: 김비서 Capture Log (event-keyed, immutable)**

| Property | Type | Owner | Notes |
|---|---|---|---|
| 제목 | title | bot | `YYYY-MM-DD HH:MM — <짧은 라벨>` |
| 타입 | select | bot | `web_research` / `dossier_seed` / `user_capture` / `g2b_query` |
| 키워드 | multi_select | bot | Extracted topics for cross-referencing |
| 출처 URL | url | bot | Primary source if web-derived |
| 관련 도시어 | relation → Dossiers | bot | Auto-linked if curator promoted to dossier |
| created_by | rich_text | bot | Slack user_id (B-mode metadata reservation) |
| 시간 | created_time | system | Automatic |

Body: full research output as markdown blocks (synthesis + cited sources).

**Database 2: 김비서 Topic Dossiers (topic-keyed, evolving)**

| Property | Type | Owner | Notes |
|---|---|---|---|
| 토픽명 | title | bot/human | Canonical topic name |
| 분류 | select | bot | `시장 동향` / `경쟁사` / `정책·규제` / `기술` / `사내 역량` / `기타` |
| 키워드 | multi_select | bot | Cross-referencing |
| 신선도 | date | bot | Last dossier update timestamp |
| 누적 캡처 수 | number | bot | Count of related Capture Log entries |
| created_by | rich_text | bot | Slack user_id |

Body: synthesized canonical content. Updated incrementally by curator. Sections by `## 헤딩` for in-place updates (heading-based addressing — borrowed from May 13 spec's body-section pattern).

### 3.5 What's deleted in Phase 1

- `services/agent_router.py` and `prompts/agents/{planning,design,competitor}_agent.py`
- `services/manus.py` + `delegate_to_manus` tool registration
- `services/claude_code_delegate.py` + `delegate_to_claude_code` tool registration
- `services/slack_history.py` + `slack_search_history` tool registration
- `notion_archive_page` tool (not load-bearing; never invoked in observed solo usage)

### 3.6 What's env-gated dormant in Phase 1

- `KIMBISEO_ENABLE_RFP_MODE` and `KIMBISEO_ENABLE_RFP_WRITER_MODE` default to off
- All RFP tools (`extract_rfp`, `compose_hwpx_draft`, `upload_*_to_thread`) only register when env-gated on
- RFP system-prompt sections only inject when env-gated on
- Figma/design-agent code stays but is unreferenced; no Figma env var loaded by default

---

## 4. Components — Phase 1 detail

### 4.1 `services/notion_kb.py` (modified)

Two-DB management. New methods:

```python
def record_capture(event: CaptureEvent) -> CaptureRecord: ...
def find_dossier(topic: str) -> Optional[DossierRecord]: ...
def create_dossier(topic: str, classification: str, initial_content: str) -> DossierRecord: ...
def update_dossier_section(dossier_id: str, heading: str, new_markdown: str) -> None: ...
def append_dossier_section(dossier_id: str, heading: str, markdown: str) -> None: ...
def query_dossiers(filter_text: str, limit: int = 5) -> list[DossierRecord]: ...
def query_log(time_range_days: int = 30, filter_text: Optional[str] = None) -> list[CaptureRecord]: ...
```

Env vars (B-mode reservation: per-purpose, not single shared KB):
- `KIMBISEO_KB_CAPTURE_LOG_DB_ID` (required when Phase 1 ships)
- `KIMBISEO_KB_DOSSIERS_DB_ID` (required when Phase 1 ships)
- Both fail fast at startup with Korean error if missing

### 4.2 `services/curator.py` (new)

Autonomous decision: given a fresh `CaptureEvent`, decide whether to (a) log only, (b) update an existing dossier, or (c) create a new dossier. Implementation pattern:

```python
def curate(event: CaptureEvent, kb: NotionKB) -> CurationResult:
    # 1. Always log first (capture is cheap, irreversible loss is bad)
    log_record = kb.record_capture(event)

    # 2. Ask a small LLM (haiku-tier) to classify:
    #    - which dossier topic, if any, does this map to?
    #    - is the dossier-fit confidence high enough to write?
    #    - is this a NEW topic worth creating a dossier for?
    decision = _classify_with_llm(event, candidate_dossiers=kb.query_dossiers(event.topic_hint))

    # 3. Act on decision; on uncertainty, log-only and surface in response
    match decision.action:
        case "update_existing": kb.update_dossier_section(...)
        case "create_new":       kb.create_dossier(...)
        case "log_only":         pass  # already done in step 1
    return CurationResult(log_record, decision)
```

Decision uncertainty thresholds and prompt template live in `prompts/curator_prompt.py` (new). Fallback on LLM failure: log-only, never crash the parent flow.

### 4.3 `services/deep_research.py` (new)

DR-B 4-round loop. Public function:

```python
def deep_research(
    query: str,
    ctx: dict,
    progress_callback: Callable[[ProgressUpdate], None],
) -> ResearchResult:
    # Round 1: broad web_search
    progress_callback(ProgressUpdate(round=1, of=4, status="초기 조사", detail="..."))
    candidates = web_search.search(query, max_results=12)

    # Round 2: top-source fetch (top 3 by relevance)
    progress_callback(ProgressUpdate(round=2, of=4, status="핵심 소스 심층 조사"))
    fetched = [web_search.fetch(c.url) for c in candidates[:3]]

    # Round 3: synthesis (LLM call; output budgeted to <8K tokens)
    progress_callback(ProgressUpdate(round=3, of=4, status="종합 분석"))
    synthesis = _synthesize(query, candidates, fetched)

    # Round 4: capture + dossier curation
    progress_callback(ProgressUpdate(round=4, of=4, status="캡처 및 도시어 갱신"))
    curation = curator.curate(
        CaptureEvent(type="web_research", query=query, synthesis=synthesis, sources=candidates),
        kb=notion_kb,
    )
    return ResearchResult(synthesis=synthesis, curation=curation, sources=candidates)
```

Progress callbacks fire between rounds, not within. Each callback emits a Block Kit progress-update card via `response_blocks.progress_update_card()` to the originating Slack thread. **Total wall-clock target: 3-5 min.** Partial results from earlier rounds preserved in Capture Log even if later round fails.

### 4.4 `services/response_blocks.py` (new)

F-C hybrid composer. Five composers in Phase 1:

| Composer | Trigger | Output |
|---|---|---|
| `research_result_card(synthesis, curation, sources)` | DR-B completion | Block Kit: header + synthesis sections + citation context block + actions (`[도시어 보기]`, `[추가 조사]`) |
| `dossier_update_card(dossier, change_summary)` | curator updates an existing dossier | Block Kit: section block + dossier-link button |
| `progress_update_card(progress)` | DR-B between rounds | Block Kit: context block + progress text |
| `capture_ack(log_record)` | log-only capture | Block Kit: compact section ("📓 캡처 완료") + log-link button |
| `conversational(text)` | short ack, short answer | mrkdwn string (no blocks) |

System-prompt decision rule (added to `_HEADER` in `prompts/system_kr.py`):

> "구조화된 결과(조사 결과, 도시어 갱신, 진행 상황)는 response_blocks의 Block Kit composer를 호출하세요. 짧은 확인이나 대화식 답변은 mrkdwn으로 직접 작성하세요. 결정 기준: 결과에 인용·링크·액션 버튼이 있으면 Block Kit; 단순 텍스트 답변이면 mrkdwn."

### 4.5 `services/agent.py` (modified)

- Strip router dispatch — delete the `agent_router.classify()` call site and the profile-selection branch
- Single `SYSTEM_PROMPT_KR` (no profile substitution)
- Tool dispatch stays; `_sanitize_tool_error` stays; `_raising_stub` pattern for channel-aware tools stays
- New: progress-callback plumbing — when a tool call returns a `ProgressUpdate`, dispatcher routes it to the Slack thread via `response_blocks` *without* including it in the tool_result for the next agent turn (it's out-of-band UI)

### 4.6 `prompts/tools.py` (modified)

After modification, Phase 1 tool inventory:

| Always-on | Phase 1 KB tools | Research | g2b | RFP-dormant |
|---|---|---|---|---|
| `notion_search` | `kb_record_capture` (new) | `deep_research` (new) | `g2b_search_bids` | `extract_rfp` |
| `notion_read_page` | `kb_find_dossier` (new) | `web_search` | | `compose_hwpx_draft` |
| `notion_create_page` | `kb_update_dossier` (new) | `web_fetch` | | `upload_*_to_thread` |
| `notion_append_blocks` | `kb_query_dossiers` (new) | | | (env-gated off by default) |
| `notion_query_database` | `kb_query_log` (new) | | | |
| `notion_update_page_properties` | `notion_query_projects` (kept) | | | |
| `ask_user_question` | | | | |

Total: 6 always-on + 5 new KB + 3 research + 1 g2b + 4 RFP-dormant = **15 tools** (vs. current 18). Net cut of ~3 active tools, simpler routing, dossier curation gains a coherent surface.

### 4.7 `prompts/system_kr.py` (modified)

- Delete router-specific prompt assembly (no profile substitution)
- Add KB-first rule: *"질문에 답하기 전에 항상 먼저 notion_search 또는 kb_query_dossiers로 기존 도시어를 확인하세요. 도시어에 답이 있으면 도시어를 인용하여 답하세요. 없을 때만 web_search 또는 deep_research를 호출하세요. 답변 끝에 도시어 URL을 항상 인용하세요."*
- Add Block Kit decision rule (verbatim from §4.4)
- Add curator-aware framing: *"deep_research 또는 web_search 호출 후에는 curator가 자동으로 도시어 갱신 여부를 결정합니다. 별도로 호출할 필요 없습니다. 사용자에게는 어떤 도시어가 갱신되었는지 응답에 포함시키세요."*
- Keep `_SLACK_FORMATTING_SECTION` unchanged
- Keep `_FOOTER` (citation rules) unchanged
- RFP/Writer sections only included when their env vars are set

---

## 5. Data flow

Three primary flows for Phase 1. Phases 2-3 add surface-specific entry points; the agent-loop flows themselves are unchanged.

### 5.1 Flow A — Quick question (KB-first answer)

Surfaces: S1 DM, S2 @mention, S3 `/김비서 ask <q>` (Phase 2)

```
1. User: "BEMS 시장 동향?"
2. Listener normalizes → agent.run(text, ctx)
3. Agent (per KB-first rule): calls kb_query_dossiers("BEMS 시장 동향")
4. CASE 4a: dossier found
   - Agent calls notion_read_page(dossier.id)
   - Agent composes answer citing dossier
   - Decision: structured (has citations) → response_blocks.research_result_card(...)
   - Slack reply: Block Kit card with dossier link
5. CASE 4b: no dossier
   - Agent calls web_search(query)
   - Agent composes answer
   - Agent calls kb_record_capture(type="web_research", ...) → curator decides log-only vs. new dossier
   - Decision: structured (has citations + curation) → response_blocks.research_result_card(...)
6. THREAD HISTORY: existing thread_state.set_history(...) — unchanged
```

### 5.2 Flow B — Deep research (DR-B loop)

Surfaces: S1 DM (with deep-research keyword), S2 @mention, S3 `/김비서 research <q>` (Phase 2)

```
1. User: "/김비서 research BEMS 시장 동향" or @mention "BEMS 깊이 조사해줘"
2. Agent calls deep_research(query, ctx, progress_callback)
3. deep_research runs:
   - Round 1: progress_callback → Slack thread sees Block Kit progress card "1/4 초기 조사 완료, 12개 소스 발견"
   - Round 2: progress_callback → "2/4 핵심 3개 소스 심층 조사"
   - Round 3: progress_callback → "3/4 종합 분석"
   - Round 4: curator decides → progress_callback → "4/4 완료, 도시어 '<topic>' 갱신됨"
4. Agent receives ResearchResult → response_blocks.research_result_card(...)
5. Slack reply: full research card with dossier link + [추가 조사] button
6. Total wall-clock: ~3-5 min, partial results preserved on any-round failure
```

### 5.3 Flow C — Direct capture (Phase 3, S4 shortcut)

Surfaces: S4 message shortcut (Phase 3), S3 `/김비서 capture <url|text>` (Phase 2)

```
1. User right-clicks message → "김비서: capture this"  (or /김비서 capture <url>)
2. Shortcut listener pulls message text + permalink
3. Listener calls kb_record_capture(type="user_capture", source=message_text)
4. Curator runs → decides log-only or dossier-update
5. Listener composes response: response_blocks.capture_ack(log_record) or dossier_update_card(...)
6. Slack reply (ephemeral): "📓 캡처 완료" + dossier link if updated
```

---

## 6. Error handling

Three categories; existing `_sanitize_tool_error` and `_raising_stub` patterns preserved.

### 6.1 External-API failures

| Failure | Handling |
|---|---|
| Notion 429 rate limit | Exponential backoff (1s, 2s, 4s; max 3 retries). Surface to user only on final failure with Korean message. |
| Notion 404 (DB/page missing) | Surface as `kb_query failed: 데이터베이스를 찾을 수 없음` (sanitized). Don't crash agent loop. |
| Slack message post failure | Log + retry once. On second failure, abandon (don't try to surface — would loop). |
| `web_search` failure | Anthropic native search → Exa fallback (existing pattern) → empty result + Korean message on full failure. |
| `web_fetch` failure | Skip that source; deep_research continues with remaining sources. |

### 6.2 LLM-related failures

| Failure | Handling |
|---|---|
| DR-B round N LLM call fails | Progress callback emits "N/4 단계 실패" + `[재시도]` / `[부분 결과로 마무리]` buttons. Prior-round results preserved in Capture Log. |
| Curator LLM call fails | Fall back to log-only. Surface in response card: *"⚠ 도시어 자동 분류 실패 — 캡처 로그에만 기록됨"*. |
| Tool token-cap overflow | Existing pattern: chunk + retry once with stricter prompt; on second failure, return partial + warn. |
| `deep_research` exceeds 5-min wall-clock | Soft cap: cancel remaining rounds, return whatever's done, mark Capture Log entry as `incomplete=true`. |

### 6.3 State / config failures

| Failure | Handling |
|---|---|
| Missing `KIMBISEO_KB_CAPTURE_LOG_DB_ID` or `KIMBISEO_KB_DOSSIERS_DB_ID` | Fail fast at startup in `app.py` with Korean error. Bot refuses to start. |
| Missing `SLACK_BOT_TOKEN` / `SLACK_APP_TOKEN` / `ANTHROPIC_API_KEY` / `NOTION_API_KEY` | Existing fail-fast unchanged (May 11 spec §7). |
| Thread state DB unavailable | Existing fall-back to in-memory store (CLAUDE.md `## Thread state` — unchanged). |

### 6.4 Surface-specific (Phases 2-3)

| Surface | Handling |
|---|---|
| S3 slash command Slack 3-second ack | Immediate `respond(text="조사 중입니다…")` then async work then `chat_postMessage` with final card. |
| S4 message shortcut | Same 3-second pattern: immediate `ack()` then async capture work. |
| S5 workflow builder step | Step `complete()` on success; `fail(error_message)` on failure with sanitized message. |

---

## 7. Testing

Existing test discipline preserved (CLAUDE.md `## Conventions`): schema↔function contract tests for every new tool; `monkeypatch.setattr` over `importlib.reload` except for env-gated module-inventory tests; path-traversal protection.

### 7.1 New test files for Phase 1

| File | Coverage |
|---|---|
| `tests/services/test_notion_kb_two_db.py` | Two-DB CRUD; dossier section update via heading-text addressing; capture-log immutability invariant |
| `tests/services/test_curator.py` | Log-only vs. update-dossier vs. create-new-dossier decisions with mocked LLM; uncertainty fallback to log-only; LLM failure → log-only never crashes |
| `tests/services/test_deep_research.py` | 4-round flow with progress-callback assertions; partial-result preservation on mid-round failure; wall-clock soft cap |
| `tests/services/test_response_blocks.py` | Block Kit payload validation per composer; mrkdwn helper output; F-C decision-rule unit tests |
| `tests/integration/test_flywheel_e2e.py` | End-to-end: research → capture log entry → dossier update → next query hits dossier-first answer; verifies the flywheel compounds |
| `tests/test_tools.py` (extended) | Schema↔function contract for new tools: `deep_research`, `kb_record_capture`, `kb_find_dossier`, `kb_update_dossier`, `kb_query_dossiers`, `kb_query_log` |

### 7.2 Tests to delete

- `tests/services/test_agent_router.py` (if exists)
- `tests/services/test_manus.py` (if exists)
- `tests/services/test_slack_history.py` (if exists)
- Any test referencing `delegate_to_claude_code` or `delegate_to_manus`

### 7.3 Tests to keep dormant

All RFP-mode integration tests stay but are skipped unless env-gated:

```python
@pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)
```

Applied to: `tests/integration/test_proposal_quality_e2e.py` and any propose-pipeline tests.

### 7.4 Manual verification (post-Phase-1)

Phase 1 is not "complete" until manual verification confirms:

1. Ask the bot a question about a topic with no existing dossier → answer cites web; capture log entry created.
2. Wait. Ask the SAME question 5 minutes later → bot pulls from the newly-created dossier with KB-first citation.
3. Ask `deep_research` on a new topic → see 4 progress cards in Slack thread; final research card includes dossier link.
4. Wait a day of real usage → check Dossiers DB; count rows; verify they grew.
5. Pick one dossier; ask a related question → confirm KB-first citation works.

If any of (1)-(5) fail, Phase 1 is broken and Phase 2 does not start.

---

## 8. Phases — scope per phase

### 8.1 Phase 1 — Flywheel core (~1 week)

**Deliverables:**
- All §3.5 deletions executed
- All §4 new components built and tested
- All §4 modifications applied
- Notion DBs bootstrapped (Capture Log + Topic Dossiers); env vars set
- Manual verification §7.4 passed

**Surfaces:** S1 (DM) + S2 (channel @mention) — both already shipped, no new listener code

**Ship gate:** flywheel compounds (verification §7.4 (1)→(2) chain works)

### 8.2 Pause — 3-5 days of real usage

**Mandatory before Phase 2.** Use the bot for real research tasks. Observe:
- Are dossiers actually accumulating?
- Are KB-first citations actually firing?
- Where is bot output wrong, slow, or unhelpful?
- Is the flywheel earning its keep, or is it ceremonial?

If the flywheel does not earn its keep, Phase 2 and Phase 3 **do not ship**. Pivot or kill the product instead.

### 8.3 Phase 2 — Slash commands (~3 days)

**Deliverables:**
- `listeners/slash_commands.py` with three commands:
  - `/김비서 ask <q>` → Flow A in any channel
  - `/김비서 research <q>` → Flow B in any channel
  - `/김비서 capture <url|text>` → Flow C
- Slack app manifest updated to register the slash command
- 3-second-ack pattern; all responses come back via `chat_postMessage`
- New tests in `tests/listeners/test_slash_commands.py`

**Ship gate:** can fire `/김비서 research` from `#general` and get correct response.

### 8.4 Phase 3 — Shortcuts + Workflow Builder (~1 week)

**Deliverables:**
- `listeners/shortcuts.py` with one shortcut: `김비서: capture this`
- `listeners/workflow_builder.py` exposing two workflow steps: `Capture to KB`, `Run deep research`
- Slack app manifest updates
- Tests for both

**Ship gate:** can right-click a teammate's message → capture; can build a workflow on `#research-feed` that auto-captures.

---

## 9. What's kept / cut / dormant — explicit table

| Component | Phase 1 status | Reasoning |
|---|---|---|
| Notion CRUD tools (search/read/create/append/update/query) | **Kept** | Foundation, used by KB layer |
| `notion_query_projects` | **Kept** | Already shipped; valuable for past-project context |
| `web_search`, `web_fetch` | **Kept** | Foundation for research |
| `ask_user_question` (incl. button options) | **Kept** | Conversational core; F-C composer extension |
| `g2b_search_bids` | **Kept** | Narrow but real value for energy-sector queries |
| `notion_archive_page` | **Cut** | Never invoked in solo usage |
| Agent router + profiles | **Cut** | Solo + single workflow doesn't need routing |
| `delegate_to_manus` | **Cut** | Replaced by `deep_research` (which doesn't depend on Manus availability) |
| `delegate_to_claude_code` | **Cut** | Was never used in production; Claude Code is for me, not the bot |
| `slack_search_history` | **Cut** | Solo user has no team-history worth mining |
| RFP autonomous mode (`KIMBISEO_ENABLE_RFP_MODE`) | **Dormant** | Code stays env-gated for potential team use; not Phase-1 path |
| RFP writer mode (`KIMBISEO_ENABLE_RFP_WRITER_MODE`) | **Dormant** | Same as above |
| Figma / Design agent | **Dormant** | Stub-only today; kept for potential team use |
| Marketing materials | **Out of scope** | Separate future spec |
| Scheduled jobs (Friday digest etc. from May 13 spec) | **Out of scope** | Explicit reactive-only design lockdown |
| Multi-user features (per-person preferences, RBAC) | **Deferred** | B-mode reservations only: `created_by` metadata, env-gated channel posting flag |

---

## 10. Non-goals (permanent + deferred)

### 10.1 Permanent non-goals

| Item | Why not |
|---|---|
| Fire-and-forget 30-minute pipelines | Token-cap and wall-clock physics rule it out |
| Bot-side dossier rewriting from scratch | Curator only updates incrementally; full rewrites are user-driven |
| Auto-transition of dossier "신선도" without user prompt | Trust failure mode; humans curate canonicality |
| Scheduled jobs / cron / proactive messaging | Reactive-only design lockdown carries forward |
| Multi-tenant / multi-workspace support | Single-workspace until commercial intent emerges |

### 10.2 Deferred to future specs

| Item | Why deferred |
|---|---|
| Marketing-materials AI generation | Separate product surface; not part of flywheel |
| Cross-dossier synthesis ("all decisions about Lucia") | Discovery spec after the KB has volume |
| Per-user permissions / RBAC | When second user actually joins, not before |
| Semantic search over Dossiers | RAG implementation; needs vector index investment |
| Auto-archival of stale dossiers | Hygiene problem doesn't exist yet |
| HTTP transport (Socket Mode → SlackRequestHandler) | May 11 Phase 6 carry-over |
| Redis-backed thread state | May 11 Phase 4 carry-over; SQLite suffices for solo + Fly.io |

---

## 11. Risks / open questions

| # | Risk | Mitigation |
|---|---|---|
| 1 | Curator decisions are wrong (e.g., promotes garbage to dossier; merges unrelated topics) | Per-response surfacing: "도시어 X 갱신됨" with a "되돌리기" button (Phase 2 add). For Phase 1 manual: review dossier diffs in Notion. |
| 2 | DR-B's 4 rounds may be too rigid for some queries (e.g., need 6 rounds for a hard topic) | Phase 1 keeps fixed-4 simple; Phase 2 can add `[추가 조사]` button that runs a focused round. |
| 3 | Heading-text-as-contract for dossier sections breaks if user renames headings | Borrow May 13 spec's warning footer auto-added to dossier pages: *"이 섹션 제목을 수정하면 봇이 갱신하지 못합니다."* |
| 4 | Dormant RFP/Figma code rots over time without active use | Acceptable in Phase 1. If still dormant in 6 months, propose hard-delete in a follow-up spec. |
| 5 | Phase 1 → Phase 2 pause discipline may fail (developer reflex to keep building) | Spec explicitly mandates the pause; verification §7.4 is a hard gate. |
| 6 | The flywheel hypothesis may be false (KB doesn't compound enough to be worth the ceremony) | This is exactly what the Phase 1 ship-and-pause is designed to reveal. Better to find out in week 1 than month 6. |

---

## 12. Migration / dependencies

### 12.1 Notion side (one-time setup)

1. Create two databases in user's Notion workspace:
   - "김비서 Capture Log" with schema from §3.4
   - "김비서 Topic Dossiers" with schema from §3.4
2. Add the `kimbiseo` integration to both with Read+Update+Insert permissions.
3. Copy DB UUIDs into `.env`:
   - `KIMBISEO_KB_CAPTURE_LOG_DB_ID=...`
   - `KIMBISEO_KB_DOSSIERS_DB_ID=...`

A bootstrap script `scripts/setup_kb_dbs.py` (new) automates this — pattern carried over from May 13 spec's `scripts/setup_projects_db.py`.

### 12.2 Slack side

- Phase 1: no manifest changes (S1+S2 already configured).
- Phase 2: add slash command `/김비서` to manifest; reinstall app.
- Phase 3: add `chat:write.customize`, `commands` (if not already), shortcut + workflow-step entries to manifest; reinstall app.

### 12.3 Python deps

Current `requirements.txt` is sufficient for Phase 1 — no new top-level deps needed. (`anthropic`, `slack-bolt`, `notion-client`, `python-dotenv`, `requests`, `pytest` all carry over.)

### 12.4 Deployment

Phase 1 deploys to existing Fly.io setup (Singapore region) unchanged. New env vars added via `fly secrets set`. Existing `Dockerfile`, `fly.toml`, and durability path (SQLite at `/data/`) unchanged.

---

## 13. Changelog

- **2026-05-16**: Initial draft; supersedes May 13 KB-capture spec. Brainstormed across 8 questions + 3 approach options in one session (prior auto-memories `feedback_subtractive_design_before_implementation.md` and `project_kimbiseo_rfp_pipeline_broken.md` capture the diagnostic and user preferences that led here). Auto-approved via session-level authorization. Next step: `superpowers:writing-plans` produces the implementation plan for Phase 1.
