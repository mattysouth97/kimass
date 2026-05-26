# Slack-App_v2 — Overview

> The repository directory is named **`Slack-App_v2`**, but the product itself is **kimbiseo (김비서)** — "Kim the Secretary." This document is a 5-minute orientation. For depth, see [README.md](README.md) (run instructions), [context.md](context.md) (canonical product scope), and [CLAUDE.md](CLAUDE.md) (AI-agent instructions).

---

## 1. What it is

**kimbiseo** is a Korean-first Slack bot that acts as an in-house AI assistant for **TheKIE 디지털플랫폼센터** (Digital Platform Center). TheKIE's business is energy management — BEMS/FEMS/REMS (building/factory/residential energy-management systems), ZEB/CxEMS, IoT gateways, the Lucia blockchain MRV platform, and Korean government procurement (조달청 / 나라장터).

The bot lives inside Slack and responds **reactively only** — it never proactively pings users. There is no scheduler, no cron, no Friday digest. Users either `@mention` it in a channel or open a 1:1 Assistant DM.

At a high level it is three things glued together:

1. A **Slack Bolt app** (Socket Mode in dev; the entrypoint at [app.py](app.py) is a thin 60-line wrapper around the Bolt `App` and listener registration).
2. A **multi-agent loop** ([services/agent.py](services/agent.py)) that calls **Anthropic Claude** with a Korean system prompt and a set of tools, looping until Claude emits `end_turn` or hits the iteration cap.
3. A toolbelt of integrations: **Notion** (knowledge base CRUD), **나라장터 g2b** (bid search), **Anthropic + Exa web search**, **Figma REST + MCP** (design read/write), **Manus** (delegated deep research), and a **HWPX proposal-writing pipeline** built on bundled skills.

---

## 2. What it does (capability surface)

| Mode | Activation | Tools | Purpose |
|---|---|---|---|
| **Legacy (default)** | just run the bot | 10 tools — Notion (6) + g2b + ask_user_question + Manus delegation + Notion archive | Day-to-day knowledge work: search Notion, query/update DBs, read/append pages, look up bids, delegate competitor research |
| **RFP mode** | `KIMBISEO_ENABLE_RFP_MODE=1` (+ deck path) | 10 legacy + 5 RFP tools | Autonomous ~30-min draft of a Korean public-RFP proposal as a `.hwpx` file |
| **RFP Writer mode** | `KIMBISEO_ENABLE_RFP_WRITER_MODE=1` | Opus-4.7 interactive writer | 5–10 turn collaborative Korean RFP writing |

The two RFP modes are **mutually exclusive** — [prompts/tools.py](prompts/tools.py) raises `RuntimeError` at import time if both flags are set.

### The flagship workflow — RFP → HWPX

When a user drops a `.hwp` / `.hwpx` file into the Assistant DM (or pastes a long Korean RFP text with deadline markers), RFP mode triggers a 9-step orchestrator in [services/propose_pipeline.py](services/propose_pipeline.py):

```
intake → RFP extract → outline → capability map → draft expansion →
citation lint → markdown→HWPX → validate → upload to thread
```

Wall-clock-bounded by `RunBudget` at 480 / 900 / 300 seconds for research / draft / compose phases (30 min total). Validates the HWPX (ZIP magic `PK\x03\x04`, `mimetype` entry == `application/hwp+zip`, size > 4 KB) before upload — corrupt drafts never reach the user.

---

## 3. Architecture — the framework lens

As of 2026-05-18 the architecture is being re-aligned to the **Agentic Framework — 8 Workflows** (L0 Intake → L1 Strategy → L2 Generation fan-out → L3 Cross-Verification gates → L4 Assembly + Human Approval). The canonical spec is [.omc/specs/agentic-framework-8-workflows.md](.omc/specs/agentic-framework-8-workflows.md); the phased adoption plan is [.omc/plans/agentic-framework-adoption.md](.omc/plans/agentic-framework-adoption.md).

**Current workflow status:**

| ID | Workflow | Status |
|---|---|---|
| W1 | RFP Proposal Writing | Dormant (env-gated; resurrection in Phase D) |
| W2 | Competitor & Product Analysis | Not built (deferred until W7 ships) |
| W3 | Market Research & Trend Analysis | Not built (deferred until W7 ships) |
| W4 | Project FRD & Figma Design | Dormant; greenfield rebuild if needed |
| W5 | Business Model Canvas | Not built |
| W6 | Patent Registration | Not built |
| **W7** | **Deep Research on Topic** | **Live** ([services/deep_research.py](services/deep_research.py)) — Phase-1 flywheel |
| W8 | Customer Feedback Analysis | Not built |

The live W7 module is the **Phase-1 flywheel**: research-via-Slack → raw-write to a Notion KMS. All other workflows are dormant; treat this overview accordingly when planning new work.

### Agent loop — single profile (Phase-1 flywheel)

A keyword-based router with separate planning / design / competitor agent profiles existed previously (commit `5dcaec5`) but was **deleted in the Phase-1 flywheel refactor**. The kill is enforced by [tests/services/test_router_removed.py](tests/services/test_router_removed.py), which asserts that `services.agent_router` does not import and that `agent.py` contains no references to `agent_router`, `classify(`, `planning_agent`, or `design_agent`.

Today there is **one agent** — the loop in [services/agent.py::run](services/agent.py) — using a single Korean system prompt assembled from sections in [prompts/system_kr.py](prompts/system_kr.py) and a single tool list from [prompts/tools.py](prompts/tools.py) that grows / shrinks at module-import time based on the RFP mode env vars. Model selection happens via `_select_model()`: Opus 4.7 in RFP Writer mode, Sonnet 4.5 otherwise.

The legacy `## Architecture` section in [CLAUDE.md](CLAUDE.md) still describes the deleted router and is being phased out — treat the framework-aligned description here as authoritative.

---

## 4. Code map

```
.
├── app.py                       Bolt App entrypoint (Socket Mode, ~60 LOC)
├── listeners/                   Slack event → service.agent.run() adapters
│   ├── assistant.py             Assistant DM handler (file uploads, text, file+text)
│   ├── approvals.py             Interactive approval-button callbacks
│   ├── questions.py             ask_user_question response handler
│   ├── channel_events.py        @app_mention + channel events
│   └── slash_commands.py        /command handlers (untracked — Phase 2 WIP)
│
├── services/                    Business logic, all Slack-agnostic
│   ├── agent.py                 The Claude tool-call loop (single profile)
│   ├── notion.py + notion_kb.py Notion read/write + KB backup
│   ├── g2b.py                   조달청 나라장터 bid search
│   ├── web_search.py            Anthropic native + Exa fallback (ko-KR)
│   ├── web_fetch.py             URL fetcher with sanitization
│   ├── figma.py                 Figma REST + MCP (beta) bridge
│   ├── deep_research.py         W7 live workflow
│   ├── dr_gates.py              W7 L3 verification gates
│   ├── rfp_extract.py           HWP/HWPX/PDF/text RFP intake
│   ├── propose_pipeline.py      9-step RFP→HWPX orchestrator
│   ├── proposal_data.py         YAML configs → dataclasses (company/clients/schedule)
│   ├── proposal_document.py     Format-agnostic ProposalDocument assembler
│   ├── proposal_finalize.py     Strip [src:…] tokens, resolve TBDs
│   ├── pdf_writer.py            PDF output (fpdf2 + CJK font)
│   ├── docx_writer.py           DOCX output (python-docx)
│   ├── hwpx_runner.py           HWPX subprocess writer (hwpx-core skill)
│   ├── chart_render.py          Pillow PNGs (조직도, 간트차트)
│   ├── fonts.py                 Korean font resolver (Malgun Gothic etc.)
│   ├── run_budget.py            Phase-gated wall-clock cap
│   ├── run_context.py           Per-turn ctx (channel_id, thread_ts, user_id)
│   ├── thread_state.py          ThreadStateStore Protocol (in-mem default)
│   ├── sqlite_thread_state.py   Durable SQLite adapter (Fly.io prod)
│   ├── projects.py              Auto-creates 프로젝트 KB rows after drafts
│   ├── slack_upload.py          HWPX upload w/ 50 MB warn / 1 GB hard cap
│   ├── slack_feedback.py        Heartbeat updates during long runs
│   ├── question_blocks.py       Block Kit for ask_user_question
│   ├── response_blocks.py       Block Kit for structured responses
│   ├── payload_builder.py       Block Kit helpers
│   └── claude_code_delegate.py  Subprocess `claude --print` for Figma writes
│
├── prompts/
│   ├── system_kr.py             Korean system prompt (composed sections)
│   ├── tools.py                 Anthropic tool JSON schemas (env-gated)
│   └── korean_rfp_methodology.md
│
├── skills/                      Vendored skill bundles (do not edit casually)
│   ├── propose/                 Korean RFP proposal-writing skill
│   └── hwpx-core/               HWPX XML authoring + ZIP surgery
│
├── config/                      YAML configs for proposal data
│   ├── company.yaml             TheKIE 일반현황 / 경영상태 / 투입인력
│   ├── clients.yaml             유사용역 실적
│   └── schedule_template.yaml   간트차트 template
│
├── tests/                       pytest suite (~284 tests, 3 skipped)
│   ├── services/                Unit tests per service
│   ├── listeners/               Slack handler tests
│   └── integration/             E2E (pdf/docx/hwpx round-trip)
│
├── refs/                        Vendored references (company_deck.pdf etc.) — gitignored
├── docs/                        Specs, runbooks, plans, roadmap (superpowers/)
├── .omc/                        oh-my-claudecode workspace (specs, plans, swarm, state)
├── Dockerfile + fly.toml        Production deploy artifacts (Fly.io Singapore)
└── DEPLOY.md                    6-command bootstrap
```

`★ Insight ─────────────────────────────────────`
- The listener/service split is strict: listeners are *thin adapters* that convert Slack events into `services.agent.run()` calls. Every piece of business logic — even Slack-output formatting via Block Kit builders — lives under `services/`. This is what makes the agent loop unit-testable without booting Bolt.
- `prompts/tools.py` is **env-gated at import time**: setting `KIMBISEO_ENABLE_RFP_MODE=1` mutates the exported `NOTION_TOOLS` list. That's why the project's test discipline forbids `importlib.reload()` on modules with exception classes — reload changes class identity and breaks `pytest.raises` elsewhere (see commit `cb13542`).
- `services/thread_state.py` defines a `ThreadStateStore` Protocol with two adapters: in-memory (dev/tests, volatile) and SQLite (Fly.io prod, durable). The adapter is selected at module import based on whether `KIMBISEO_THREAD_STATE_DB_PATH` is set. This is a clean inversion-of-control pattern — the same `STORE` symbol means different things in different environments without any caller knowing.
`─────────────────────────────────────────────────`

---

## 5. Tech stack

| Layer | Choice |
|---|---|
| Language / Runtime | Python 3.11+ (always `.venv/Scripts/python.exe` on Windows) |
| Slack | `slack-bolt` + `slack-sdk` (Socket Mode in dev, HTTP-ready for prod) |
| LLM | Anthropic Claude — `claude-sonnet-4-5` (default), `claude-opus-4-7` (RFP Writer mode) |
| Knowledge base | Notion API via `notion-client` |
| Web search | Anthropic native + Exa (`exa-py`) fallback |
| Document I/O | `python-hwpx`, `pyhwp`, `python-docx`, `python-pptx`, `pypdfium2`, `fpdf2`, `Pillow`, `lxml` |
| Storage | SQLite (durable thread state on Fly.io) |
| Deploy | Fly.io (Singapore region), `python:3.11-slim` Docker image, persistent volume at `/data` |
| Dev tooling | `pytest`, `python-dotenv`, oh-my-claudecode (`.omc/`) |

No Poetry / Pipfile — the project ships `requirements.txt`.

---

## 6. Operational guarantees (cross-cutting properties)

The codebase enforces these invariants regardless of which workflow runs:

1. **No silent fallback in RFP mode.** Missing required env vars raise typed errors (`ProposePipelineNeedsInputError` for recoverable, `RuntimeError` for misconfiguration). The bot refuses to draft rather than guess.
2. **Raising stubs over silent None.** Channel-aware tools (`upload_hwpx_to_thread`, `slack_search_history`) raise `RuntimeError("requires channel_id in ctx")` instead of passing `None` into the Slack SDK. Surfaces wiring bugs at the boundary.
3. **Secret hygiene.** Every tool error string is run through `_sanitize_tool_error` ([services/agent.py:39](services/agent.py#L39)) which redacts URLs and known token prefixes (`xoxb-`, `xapp-`, `ntn_`, `sk-ant-`, `secret_`) before reaching the agent loop or the user.
4. **Bounded inputs.** Slack file downloads cap at 50 MB, allowlist `files.slack.com`, and stream chunk-by-chunk with mid-transfer abort. RFP intake paths are validated against `tempfile.gettempdir()` to block path traversal.
5. **Wall-clock cap.** RFP runs are bounded by `RunBudget` at 30 minutes total; the compose phase falls back to a partial draft with a Korean status message rather than hard-failing.
6. **Block-object serialization.** Anthropic SDK `TextBlock`/`ToolUseBlock` objects in thread history are converted to dicts via `.model_dump()` before JSON-encoding, so SQLite persistence round-trips cleanly.

---

## 7. Non-goals (explicit lockdowns)

These were settled in the deep-interview spec and the post-flywheel product redefinition. Don't relitigate without user signal:

- **No rigid project schema.** Notion access is organic; the deleted 12-property project tracker stays deleted.
- **No scheduled / proactive messaging.** Bot must be DM'd or mentioned to act.
- **Output formats: HWPX (default), HWP (extension rename), DOCX.** No PDF output for proposals.
- **No multi-RFP batch mode.** One RFP per pipeline invocation.
- **No automated draft revision rounds.** User reviews and iterates manually after the first draft.
- **Scale ≤ 10 users.** Internal tool — no multi-tenant assumptions, no quotas.

---

## 8. Quick start

```powershell
# 1. Activate venv
.\.venv\Scripts\Activate.ps1

# 2. Copy env template and fill required vars
cp .env.example .env
# Required: SLACK_BOT_TOKEN, SLACK_APP_TOKEN, ANTHROPIC_API_KEY, NOTION_API_KEY

# 3. Run
python app.py
# → "🤖 김비서 시작..."

# 4. Test
.venv\Scripts\python.exe -m pytest -q
```

Production deploy: see [DEPLOY.md](DEPLOY.md) — 6-command Fly.io bootstrap.

---

## 9. Where to go next

- **Want to use it?** → [README.md](README.md)
- **Want the product spec?** → [context.md](context.md)
- **Want to develop it?** → [CLAUDE.md](CLAUDE.md) (conventions, test discipline, env vars)
- **Want the architecture vision?** → [.omc/specs/agentic-framework-8-workflows.md](.omc/specs/agentic-framework-8-workflows.md)
- **Want the adoption roadmap?** → [.omc/plans/agentic-framework-adoption.md](.omc/plans/agentic-framework-adoption.md)
- **Want the live W7 deep-research module?** → [services/deep_research.py](services/deep_research.py)
- **Want to deploy?** → [DEPLOY.md](DEPLOY.md)
