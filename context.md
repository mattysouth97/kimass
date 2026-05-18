# kimbiseo (김비서) — Context

A Korean-first Slack bot for TheKIE 디지털플랫폼센터 (Digital Platform Center). Acts as an in-house AI assistant for the energy-management business — xEMS (BEMS/FEMS/REMS), ZEB/CxEMS, IoT 게이트웨이, Lucia 블록체인 MRV 플랫폼, and Korean government procurement workflows.

The bot operates in two modes selected by env var. Legacy mode handles knowledge work against Notion + 나라장터. RFP mode adds an autonomous proposal-drafting pipeline that turns a Korean RFP file into a `.hwpx` draft inside ~30 minutes.

---

## 0. Architectural North Star — Agentic Framework (8 Workflows)

As of 2026-05-18, kimbiseo's architecture is aligned to the **Agentic Framework — 8 Workflows** (L0 Intake → L1 Strategy → L2 Generation fan-out → L3 Cross-Verification gates → L4 Assembly + Human Approval). The canonical reference is [.omc/specs/agentic-framework-8-workflows.md](.omc/specs/agentic-framework-8-workflows.md); the phased adoption plan is [.omc/plans/agentic-framework-adoption.md](.omc/plans/agentic-framework-adoption.md).

**Workflow ID → current implementation status:**

| ID | Workflow | Status |
|---|---|---|
| **W1** | RFP Proposal Writing | Dormant (env-gated; resurrection in Phase D after flywheel pause) |
| **W2** | Competitor & Product Analysis | Not yet built; deferred until W7 ships |
| **W3** | Market Research & Trend Analysis | Not yet built; deferred until W7 ships |
| **W4** | Project FRD & Figma Design | Dormant; greenfield rebuild if needed |
| **W5** | Business Model Canvas Creation | Not built (deferred — no use case) |
| **W6** | Patent Registration | Not built (deferred — no use case) |
| **W7** | Deep Research on Topic | **Live** as `services/deep_research.py`; L0–L4 refactor scheduled for Phase C |
| **W8** | Customer Feedback Analysis | Not built (deferred — no use case) |

The framework is the lens we plan in. The Phase-1 flywheel (research-via-Slack → raw-write to Notion KMS) is W7's MVP. New work is described against the framework's workflow IDs and L0–L4 layer names; existing modules carry framework-slot tags in [.omc/plans/agentic-framework-adoption.md §2](.omc/plans/agentic-framework-adoption.md#2-current-state-mapping-every-existing-module--framework-slot).

---

## Required tasks

The full set of things kimbiseo is expected to do, grouped by capability area. Each task maps to one or more tools registered in [prompts/tools.py](prompts/tools.py).

### 1. Conversational assistant (always on)

- Respond in Korean by default; switch to English when the user writes English.
- Maintain TheKIE-domain literacy (EMS/BEMS/REMS/FEMS, Lucia MRV, 정부 정책·조달, 한국 에너지 시장).
- Never hallucinate — say "모릅니다" rather than guess.
- Ask 1 clarifying question via [`ask_user_question`](prompts/tools.py) when intent is ambiguous, before calling any other tool. One question at a time.
- Be concise. Business-tone, formal Korean (`-습니다` style).

### 2. Notion knowledge access — schema-agnostic (always on)

The bot reads and writes against the user's Notion workspace organically, adapting to whatever shape each database has. There is no rigid project schema — schema-agnostic discovery was an explicit design lockdown (see commit `6b5345e`).

- Search across pages + databases ([`notion_search`](services/notion.py)).
- Read a Notion page as Markdown, including `freshness_note` for stale pages ([`notion_read_page`](services/notion.py)).
- Query any database row by `data_source_id` or `database_id`, returning every property rendered to plain values ([`notion_query_database`](services/notion.py)). Filters and sorts pass through as raw Notion API objects.
- Update any page's properties, with property types auto-detected from the data source schema; unknown properties silently skip ([`notion_update_page_properties`](services/notion.py)).
- Create new pages under a parent ([`notion_create_page`](services/notion.py)).
- Append Markdown content to existing pages ([`notion_append_blocks`](services/notion.py)).
- Archive (soft-delete) any page via [`notion_archive_page`](services/notion.py): sets `archived=True` via the Notion API. No hard-delete exists; pages are recoverable in Notion UI within 30 days. Use when the user requests 삭제, 아카이브, 보관, or 제거.
- Delegate deep external research to Manus via [`delegate_to_manus`](services/manus.py): for competitor discovery (경쟁사 발굴) or government task search (정부 과제 검색) that would otherwise require a long web_search chain, the planning agent triggers a Manus task. Manus writes results back to Notion; kimbiseo retrieves them with `notion_query_database`.
- Cite the source page URL + `last_edited_time` on every Notion-derived response. Surface stale-page warnings (`freshness_note`) verbatim.

### 3. 나라장터 입찰공고 검색 (always on)

- Search [`g2b_search_bids`](services/g2b.py) for energy-sector bids. Defaults to `[EMS, BEMS, FEMS, REMS]` when the user gives no keywords. Maps natural language to `days_back`: "오늘"→1, "이번 주"→7, "이번 달"→30.
- Return ≤10 results sorted by deadline; summarize each with 공고명, 발주기관, 분류, 마감일시, 입찰방식, URL.
- If 0 results: tell the user honestly and offer to widen `days_back`.

### 4. RFP-to-HWPX 제안서 초안 생성 (RFP mode only)

Activated by `KIMBISEO_ENABLE_RFP_MODE=1` + mandatory deck/refs paths. Adds 5 new tools and a 9-step orchestrator.

Triggered when: user uploads `.hwp` or `.hwpx` to the Assistant DM, OR pastes a long Korean text with deadline markers (`마감`, `제출 기한`, `2026년…`), AND the message contains 제안서 / RFP / 입찰 / 공고 / 사업기획 keywords.

The bot's required behavior under RFP mode:

- Ingest the RFP file via [`extract_rfp`](services/rfp_extract.py) — handles three `source_kind` branches (`hwp_path`, `hwpx_path`, `raw_text`), normalizes Korean date formats, splits on common section headings. Path traversal is blocked at `tempfile.gettempdir()`.
- Ask the user 2-3 clarifying questions BEFORE drafting:
  1. 발주처 또는 사업명
  2. 제출 기한
  3. 예상 예산 또는 입찰 금액
- Route source gathering across internal and external sources:
  - 내부: `notion_search`, `notion_query_database`, [`slack_search_history`](services/slack_history.py) (NFC-normalized Korean + English search across allowlisted channels)
  - 외부: [`web_search`](services/web_search.py) (Anthropic + Exa fallback, ko-KR locale), `g2b_search_bids`
- Compose the draft via [`compose_hwpx_draft`](services/propose_pipeline.py) — a 9-step in-process orchestration (intake validation → RFP extractor → outline → capability mapping → draft expansion → citation lint → markdown→HWPX). Phase-gated by [`RunBudget`](services/run_budget.py) at 480/900/300 s caps for research/draft/compose; Korean fallback messages when a phase overruns.
- Validate the produced HWPX via [`hwpx_runner._validate_hwpx_output`](services/hwpx_runner.py) (size >4096 bytes, ZIP magic `PK\x03\x04`, first ZIP entry `mimetype` == `application/hwp+zip`) AND `hwpx_runner.validate` BEFORE upload. Corrupt drafts never reach the user.
- Upload the `.hwpx` back to the same Slack thread via [`upload_hwpx_to_thread`](services/slack_upload.py) with a 50 MB warn / 1 GB hard size limit. Sanitize Slack API errors to strip tokens.
- Best-effort backup to Notion via [`notion_kb.record_draft`](services/notion_kb.py) under `KIMBISEO_DRAFTS_PARENT_PAGE_ID` (optional; skip with Korean log warning if unset). Backup failures NEVER propagate — the HWPX is already in the user's hands.

### 5. Operational safety properties (cross-cutting)

These are non-functional requirements the bot must uphold every call:

- **No silent fallback in RFP mode.** Missing `KIMBISEO_COMPANY_DECK_PATH` → `ProposePipelineNeedsInputError(["company_deck_path"])` (user-recoverable via `ask_user_question`). Missing `KIMBISEO_PROPOSE_REFERENCES_DIR` → `RuntimeError` with Korean message (misconfiguration; bot refuses to draft).
- **Raising stubs over silent None.** Channel-aware tools (`upload_hwpx_to_thread`, `slack_search_history`) raise `RuntimeError("requires channel_id in ctx")` on the first call if dispatch was built without a channel — surfaces wiring bugs at the tool call, not deep inside the Slack SDK.
- **Secret hygiene.** Tool error strings are run through [`services.agent._sanitize_tool_error`](services/agent.py) which redacts URLs and known token prefixes (`xoxb-`, `xapp-`, `ntn_`, `sk-ant-`, `secret_`) before returning to the agent loop. The same pattern is applied in [`notion_kb._sanitize_error`](services/notion_kb.py).
- **Bounded inputs.** Slack file downloads in [`listeners/assistant.py`](listeners/assistant.py) cap at 50 MB, allowlist `files.slack.com`, and stream chunk-by-chunk with mid-transfer abort.
- **Wall-clock cap.** Every RFP run is bounded by `RunBudget` at 30 minutes total (480+900+300 s phase caps); the compose phase can fall back to a partial draft with a Korean status message rather than hard-fail.

### 6. Reactive-only operation

The bot only responds to:
- `@app.event("app_mention")` — channel mentions (`@김비서 …`)
- Slack Bolt Assistant DM (`assistant_thread_started`, `user_message`)
- `@app.event("file_shared")` and `message:file_share` — file uploads inside the Assistant DM

There is no scheduler, no cron, no proactive Friday cycle, no scheduled digests. This is an explicit design lockdown (removed in commit `6b5345e`).

---

## Boundaries — what kimbiseo deliberately does NOT do

The deep-interview spec resolved these as Non-Goals; future contributors should respect them unless the user explicitly relitigates:

- **No rigid project schema.** Notion access must remain organic; do not reintroduce the deleted 12-property project tracker.
- **No scheduled / proactive messaging.** Bot must be DM'd or mentioned to act.
- **Output formats: HWPX (default), HWP (extension rename), DOCX (via python-docx). No PDF support.** Delegate HWPX/HWP generation to `hwpx-core` skill via the [`hwpx_runner`](services/hwpx_runner.py) seam; do not reimplement HWP generation.
- **No multi-RFP batch mode.** One RFP per pipeline invocation.
- **No automated draft revision rounds.** User reviews + iterates manually after the first `.hwpx` lands.
- **Scale ≤10 users.** Internal tool at TheKIE DX; no multi-tenant assumptions, no per-user quotas.

---

## Multi-agent routing

Since commit `5dcaec5` (Plan 1, 2026-05-13), kimbiseo is a router that selects one of two agent profiles per turn:

- **Planning agent** ([prompts/agents/planning_agent.py](prompts/agents/planning_agent.py)): wraps the existing SYSTEM_PROMPT_KR + 10 legacy tools + (RFP mode tools if env-gated). Handles Notion, g2b, RFP, marketing campaigns, competitor research (via `delegate_to_manus`), 정부 과제 search (also via Manus).
- **Design agent** ([prompts/agents/design_agent.py](prompts/agents/design_agent.py)): stub for Figma + design KB work. Currently carries only `ask_user_question` and a Korean placeholder system prompt explaining that design tools are coming.

The router ([services/agent_router.py::classify](services/agent_router.py)) uses keyword heuristics — Korean+English design vocabulary (Figma, 디자인, 로고, UI, UX, 와이어프레임, 시안...) routes to Design; everything else defaults to Planning.

Design tools (Figma API, design KB queries) will be added in a follow-up plan.

---

## Activation

Legacy mode (default — 8 tools): just run the bot. Required env vars are `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `ANTHROPIC_API_KEY`, `NOTION_API_KEY`.

RFP mode (13 tools): add to `.env`:
```
KIMBISEO_ENABLE_RFP_MODE=1
KIMBISEO_COMPANY_DECK_PATH=<absolute path to TheKIE 회사소개 PPTX>
KIMBISEO_PROPOSE_REFERENCES_DIR=c:\Users\Nam\tas\skill\propose\references
HWPX_CORE_SKILL_DIR=c:\Users\Nam\.claude\skills\hwpx-core
# Optional
KIMBISEO_DRAFTS_PARENT_PAGE_ID=<Notion page ID for draft backups>
EXA_API_KEY=<for web_search fallback>
```

Required Slack OAuth scopes: `channels:history`, `groups:history`, `im:history`, `files:read`, `files:write`. Adding scopes requires reinstalling the app to the workspace.

Manual 3-step verification: see [docs/rfp_hwp_runbook.md](docs/rfp_hwp_runbook.md).

## Output formats

The compose pipeline supports three output formats via the `format`
parameter on `compose_hwpx_draft`:

- `format="hwpx"` (default) — produces a true HWPX file
- `format="hwp"` — produces HWPX content but uploads with a .hwp
  extension; modern Hancom Office opens both seamlessly. Useful when
  recipients expect the older extension. Set
  `KIMBISEO_OUTPUT_EXTENSION=.hwp` to make this the default extension
  for all uploads.
- `format="docx"` — produces a Microsoft Word file via python-docx.
  Recipients without Hancom Office (e.g. partners using Microsoft 365)
  open this natively.

---

## Tool inventory (current)

| Mode | Tool | Description |
| --- | --- | --- |
| Always | `notion_search` | Find pages/DBs by query |
| Always | `notion_read_page` | Read page as Markdown + freshness note |
| Always | `notion_create_page` | New page under parent |
| Always | `notion_append_blocks` | Append Markdown to existing page |
| Always | `notion_query_database` | Schema-agnostic row read |
| Always | `notion_update_page_properties` | Schema-agnostic property write |
| Always | `g2b_search_bids` | 나라장터 입찰공고 search |
| Always | `ask_user_question` | Pause for clarification |
| Always | `notion_archive_page` | Soft-delete (archive) any Notion page; closes 데이터 삭제 gap |
| Always | `delegate_to_manus` | Trigger Manus task for deep competitor / 정부 과제 research; results land in Notion |
| RFP mode | `extract_rfp` | Parse HWP/HWPX/text RFP |
| RFP mode | `compose_hwpx_draft` | Run the 9-step orchestrator |
| RFP mode | `upload_hwpx_to_thread` | Validated HWPX upload |
| RFP mode | `web_search` | Anthropic + Exa fallback |
| RFP mode | `slack_search_history` | NFC-normalized history search |

Schema-name vs underlying-function-name aliases (`compose_hwpx_draft` → `compose_hwp_draft`, etc.) are bridged at the dispatch layer in [`services/agent.py::_build_dispatch`](services/agent.py).

---

## Provenance

- Deep-interview spec: `.omc/specs/deep-interview-kimbiseo-rfp-to-hwp-pipeline.md` (16.5% ambiguity, locked).
- Consensus plan: `.omc/plans/ralplan-kimbiseo-rfp-hwp.md` (12 tasks across 3 waves; Planner/Architect/Critic approved).
- Implementation commits: `cb9c346` (T1) through `bcc0225` (Phase 4 fix-up), 15 commits total on `main`.
- Test suite: 284 passed + 3 skipped (hwpx-core CLI smoke skips when `HWPX_CORE_SKILL_DIR` unset).
- Architectural lockdowns: see `feedback_schema_agnostic_notion_preference` in the autopilot memory layer.

## Known deferred quality work

Tracked in memory under `kimbiseo-rfp-hwp-pipeline-shipped`. Not blocking but worth picking up:

1. Prompt-injection containment marker on tool_result content (Slack history / web search results reach Claude as data; no `[UNTRUSTED CONTENT]` wrapper today).
2. `services/web_search.py:118-120` — `encrypted_content` used as opaque snippet fallback.
3. HWPX page-number `header.xml` injection — currently emitted as text inside divider paragraphs (`services/hwpx_runner.py::_build_page_number_header_xml` raises `NotImplementedError`); a true `<hh:masterPage>` field is a follow-up to the Phase 5 ProposalDocument pipeline.
