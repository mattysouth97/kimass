# kimbiseo — Claude Code Project Memory

Korean Slack bot. See [context.md](context.md) for user-facing scope; this file is for Claude Code sessions.

## Architecture (framework alignment)

Kimbiseo's architectural North Star is the **Agentic Framework — 8 Workflows** (L0 Intake → L1 Strategy → L2 Generation fan-out → L3 Cross-Verification gates → L4 Assembly + Human Approval). When planning new work, describe it against framework workflow IDs (W1–W8) and L0–L4 layer names.

- Canonical reference: [.omc/specs/agentic-framework-8-workflows.md](.omc/specs/agentic-framework-8-workflows.md)
- Adoption plan: [.omc/plans/agentic-framework-adoption.md](.omc/plans/agentic-framework-adoption.md)
- Existing module → framework slot map: [adoption plan §2](.omc/plans/agentic-framework-adoption.md#2-current-state-mapping-every-existing-module--framework-slot)

Current live workflow: **W7 (Deep Research)** as `services/deep_research.py` (Phase-1 flywheel). All other workflows are dormant or deferred; see [context.md §0](context.md#0-architectural-north-star--agentic-framework-8-workflows) for the full status table.

Architecture conflicts to be resolved before any L0–L4 refactor lands (see [adoption plan §1](.omc/plans/agentic-framework-adoption.md#1-conflict-map--framework-vs-current-product) and §6):

1. **L3 gate synthesis vs. "no bot-side curation"** — *Resolved 2026-05-20.* L3 gates ([services/dr_gates.py](services/dr_gates.py)) are **advisory**: they run and record findings but NEVER block the L4 KMS write. A failed gate (contradiction / unsourced citation) is recorded into the KMS page as a `⚠️ 검증 경고` section, preserving the divergence as evidence rather than curating it out — upholding the flywheel "raw-write" principle. See `deep_research()` L4 in [services/deep_research.py](services/deep_research.py). (The conflict-map in [adoption plan §1](.omc/plans/agentic-framework-adoption.md) still describes the old blocking design — sync when next editing it.)
2. **LangGraph vs. Anthropic tool-loop** — the framework names LangGraph; kimbiseo uses an Anthropic-SDK tool-call loop. Default: defer LangGraph until ≥2 workflows need fan-in/fan-out.
3. **Per-call output-token budget** — every L2 agent must respect the ~8K output cap; long documents are section-streamed by L4, never emitted by one agent.

Note: the legacy `## Architecture` section below describes a pre-flywheel router that was deleted in [docs/superpowers/specs/2026-05-16-kimbiseo-product-redefinition-design.md §3.5](docs/superpowers/specs/2026-05-16-kimbiseo-product-redefinition-design.md). Treat the framework references above as authoritative; the legacy section is being phased out.

## Commands

```bash
# Test (full suite, what CI would run)
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5

# Run bot in Socket Mode (foreground)
.venv/Scripts/python.exe app.py

# Test one file
.venv/Scripts/python.exe -m pytest tests/services/test_notion_archive.py -v
```

Always use `.venv/Scripts/python.exe` (Windows). The project ships `requirements.txt`; no Poetry/Pipfile.

## Mode env-vars

Single knob: `KIMBISEO_PROPOSAL_MODE` — takes one of three values:

- `"off"` (default) — core/notion/g2b/research tools; no proposal capability
- `"autonomous"` — 30-min `.hwp` draft mode, ≤2 clarifying Qs
- `"interactive"` — 5-10 turn Korean RFP Writer (Opus 4.7)

The legacy `KIMBISEO_ENABLE_RFP_MODE=1` and `KIMBISEO_ENABLE_RFP_WRITER_MODE=1` vars are still accepted as a fallback — `config.py` maps them to the equivalent `proposal_mode` value. The old mutex (RuntimeError at import) has been removed.

## Architecture

- **Router**: [services/agent_router.py](services/agent_router.py) — keyword classifier picks Planning / Design / Competitor profile per turn (priority: design → competitor → planning; Korean+English keywords)
- **Profiles**: [prompts/agents/planning_agent.py](prompts/agents/planning_agent.py), [prompts/agents/design_agent.py](prompts/agents/design_agent.py), [prompts/agents/competitor_agent.py](prompts/agents/competitor_agent.py) — each carries `{name, system_prompt, tools}`
- **Agent loop**: [services/agent.py::run](services/agent.py) — `_build_dispatch(ctx)` closure builder; `ask_user_question` short-circuits; `_call_anthropic` upgrades to `client.beta.messages.create` (header `anthropic-beta: mcp-client-2025-04-04`) when design profile + `FIGMA_MCP_TOKEN` set, then graceful-falls-back to standard endpoint on MCP auth failure (one-time per process)
- **Capability registry**: [prompts/capabilities/registry.py](prompts/capabilities/registry.py) — at startup, composes the system prompt and tool list from per-capability modules under `prompts/capabilities/` (`core`, `notion`, `g2b`, `research`, `proposal`, `figma`); active capabilities are selected by `Config.proposal_mode`.
- **System prompt**: [prompts/system_kr.py](prompts/system_kr.py) — pure-docstring shim; actual assembly is done by the capability registry.
- **Project KB**: [services/projects.py](services/projects.py) — `create_project_page` auto-runs after every successful `compose_hwp_draft`; `query_projects` exposed as `notion_query_projects` tool for retrieving past project context. Gated on `NOTION_PROJECTS_DB_ID` env var (no-op when unset).
- **Figma write delegation**: [services/claude_code_delegate.py](services/claude_code_delegate.py) — spawns `claude --print --output-format json` subprocess to perform Figma writes via the user's Claude Code MCP auth (avoids needing a separate Figma MCP OAuth token). Gated on `KIMBISEO_ENABLE_CC_DELEGATE=1`.

## Proposal output quality — implemented (Phases 1-5)

[.omc/plans/proposal-quality-upgrade.md](.omc/plans/proposal-quality-upgrade.md) — Gold-Standard upgrade for RFP→proposal output: `[src: ...]` tokens stripped from client copy, formal Korean public-RFP structure (표지/제출문/목차/Chapter 01–03 dividers), 정형 표·조직도·간트차트 blocks, `n → Ÿ → -` bullet hierarchy, `- N -` page numbers. **Consult before changing proposal composition/formatting** — affected modules below.

Pipeline shape (step 8 of `compose_hwp_draft`):
1. [services/proposal_finalize.py](services/proposal_finalize.py) — strips `[src: ...]` tokens and rewrites `(... · TBD)` markers; raises `ProposalFinalizeError` on unresolved P0 TBDs (예산/가격/규모).
2. [services/proposal_data.py](services/proposal_data.py) — loads `config/{company,clients,schedule_template}.yaml` into dataclasses; renders 정형 표 (일반현황 / 경영상태 / 투입인력 / 유사용역 실적 / 간트차트).
3. [services/proposal_document.py](services/proposal_document.py) — `build_document()` assembles a format-agnostic `ProposalDocument` (cover, 제출문, TOC, 3 chapters, footer). LLM markdown routes to chapters via `<!-- ch:N -->` HTML comment tags; untagged content lands in Ch03.
4. [services/chart_render.py](services/chart_render.py) — Pillow-drawn 조직도 / 과업 수행조직도 PNGs (~800px) using `services.fonts.resolve_korean_fonts()` for Hangul glyphs.
5. Writers — `pdf_writer.build_document`, `docx_writer.build_document`, `hwpx_runner.build_document` consume `ProposalDocument` directly. The HWPX writer has a *hybrid* path with partial-build fallback (body-only) when the structural subprocess chain fails. Page-number `header.xml` is deferred — current HWPX emits page-number text in divider paragraphs only.

Config dir resolution: [config/](config/) by default, overridable via `KIMBISEO_PROPOSAL_CONFIG_DIR`. Missing fields degrade to `[확인 필요]` with a warning instead of crashing.

E2E coverage: [tests/integration/test_proposal_quality_e2e.py](tests/integration/test_proposal_quality_e2e.py) — pdf/docx/hwpx each round-trip through real writers and assert §4 DoD (no `[src:`, no `TBD`, Korean encoding intact, Malgun Gothic font, format-valid).

## Conventions

- **No `importlib.reload(services.propose_pipeline)` in tests.** It changes `ProposePipelineNeedsInputError` class identity → breaks `pytest.raises(...)` in other test files. Use `monkeypatch.setattr(pp, "REFERENCES_DIR", ...)` instead. See commit `cb13542` for the precedent.
- **Schema↔function contract**: every tool schema's `required` field names MUST match the underlying service function's parameter names. Tests in [tests/test_tools.py](tests/test_tools.py) `test_*_schema_matches_function_signature` enforce this. Adding a tool without a contract test invites `TypeError` on first real Claude call.
- **Raising stubs over silent None**: channel-aware tools (`upload_hwpx_to_thread`, `slack_search_history`) wire `_raising_stub` when `ctx["channel_id"]` is None. Don't pass None into the Slack SDK.
- **Tool error sanitization**: [services/agent.py](services/agent.py) `_sanitize_tool_error` redacts URLs + token prefixes (`xoxb-`, `xapp-`, `ntn_`, `sk-ant-`, `secret_`) before returning to the agent loop. Apply the same pattern if you bypass `_execute_tool`.
- **Slack mrkdwn, not standard markdown**: use `*bold*` (single asterisk), `<url|text>` for links, NO markdown tables. Already documented in `prompts/system_kr.py::_SLACK_FORMATTING_SECTION`.

## Test-pollution discipline

When changing module-level constants from env vars (e.g. `propose_pipeline.REFERENCES_DIR`, `prompts.tools.NOTION_TOOLS`), tests must use `monkeypatch.setattr` on the module attribute, NOT `importlib.reload`. Reload changes exception class identity and breaks downstream `pytest.raises`.

For `prompts.tools` reload tests (env-gated tool inventory), `importlib.reload` IS OK because the module doesn't define exception classes.

## Path validation

`services/rfp_extract.py::_validate_intake_path` rejects any file path outside `tempfile.gettempdir()`. The file_intake handler downloads to `tempfile.mkdtemp()` so the paths align. If you add another file-input path, route it through `_validate_intake_path` first.

## Bundled skills

The bot's two runtime skill dependencies (propose + hwpx-core) are
bundled at [skills/propose/](skills/propose/) and [skills/hwpx-core/](skills/hwpx-core/).
The default values of `KIMBISEO_PROPOSE_REFERENCES_DIR` and
`HWPX_CORE_SKILL_DIR` are computed from `Path(__file__).resolve().parent.parent / "skills"`
so the bot works on any host without env var setup. Override the env
vars only when running against a different skill version (e.g. testing
an updated propose/).

Do NOT commit changes to bundled skill files casually — those are
vendored from upstream skill repos. If you must edit, note the upstream
hash in the commit message.

## File intake (Slack DM uploads)

[listeners/assistant.py](listeners/assistant.py) `handle_user_message` handles three payload shapes:

| Payload | Behavior |
|---|---|
| Files only (no text) | Cache in `THREAD_FILE_CACHE`, send Korean ack, return (no `agent_run`) |
| Files + text | Cache + brief ack + `agent_run` with cached-file note injected |
| Text only | If `THREAD_FILE_CACHE` has an entry for thread, inject `_format_uploaded_file_note` before `agent_run` |

Without these branches, file+text in one message would silently drop the text (see commit `e56ea12`).

## Thread state

Per-thread state (conversation history + cached file) lives in
[services/thread_state.py](services/thread_state.py) behind the
`ThreadStateStore` Protocol. Two adapters ship:

- **`InMemoryThreadStateStore`** — default for local dev and tests; fast, volatile.
- **`SqliteThreadStateStore`** ([services/sqlite_thread_state.py](services/sqlite_thread_state.py)) — durable; selected automatically when `KIMBISEO_THREAD_STATE_DB_PATH` env var is set (production / Fly.io). WAL mode is enabled defensively in case a second process is ever attached to the same DB.

`_make_store()` at [services/thread_state.py](services/thread_state.py) picks the adapter at module import. Tests construct their own stores explicitly; the singleton path is production-only.

`MAX_HISTORY` (currently 100) is enforced inside `set_history` —
callers do NOT slice. The file cache has no eviction; it overwrites
on each upload.

Anthropic SDK Block objects (`TextBlock`, `ToolUseBlock` etc.) inside `content` are converted to dicts via `.model_dump()` before JSON-encoding. Deserialized dicts feed back into Anthropic API calls without further conversion.

`THREAD_HISTORY` and `THREAD_FILE_CACHE` (the previous module-level
dicts) were removed in the ThreadStateStore migration. Don't reintroduce
them — go through the store.

## Deployment

Production deploy targets Fly.io (Singapore region). All deploy artifacts at repo root:
- [Dockerfile](Dockerfile) — `python:3.11-slim`, UTF-8 env, includes `pyhwp` for binary HWP intake
- [fly.toml](fly.toml) — single VM, persistent volume at `/data`, `[env]` block sets `KIMBISEO_THREAD_STATE_DB_PATH` to point at `/data/kimbiseo_thread_state.db`
- [.dockerignore](.dockerignore) — strips `.venv`, `.omc/`, `.env*`, `tests/`, `docs/`
- [DEPLOY.md](DEPLOY.md) — 6-command bootstrap (fly launch + volume create + secrets + deploy)

`refs/company_deck.pdf` is baked into the image (RFP pipeline needs it). The file lives at `/app/refs/` inside the container; gitignore excludes `refs/`.

`fly secrets set` for all sensitive env vars. Skip `FIGMA_MCP_TOKEN` on Fly (currently invalid token; graceful-fallback engages anyway). Skip `KIMBISEO_ENABLE_CC_DELEGATE` on Fly (the `claude` CLI isn't in the container — set to `0` via `fly.toml` `[env]`).

## Env vars (full reference)

| Var | Required? | Effect |
|---|---|---|
| `SLACK_BOT_TOKEN` / `SLACK_APP_TOKEN` / `ANTHROPIC_API_KEY` / `NOTION_API_KEY` | always | App.py fail-fasts at startup if any is missing |
| `KIMBISEO_PROPOSAL_MODE` | optional, default `"off"` | `"off"` / `"autonomous"` / `"interactive"` — selects active capability set; legacy `KIMBISEO_ENABLE_RFP_MODE=1` / `KIMBISEO_ENABLE_RFP_WRITER_MODE=1` still accepted as fallback (mapped by `config.py`) |
| `KIMBISEO_COMPANY_DECK_PATH` | required when KIMBISEO_PROPOSAL_MODE=autonomous | Absolute path to TheKIE PPTX/PDF deck |
| `KIMBISEO_OUTPUT_EXTENSION` | optional, default `.hwp` | Slack upload extension on the compose output |
| `KIMBISEO_THREAD_STATE_DB_PATH` | optional | Set on Fly → durable SQLite STORE; unset → in-memory |
| `KIMBISEO_ENABLE_NOTION_KB_BACKUP=1` | optional, default off | After every draft, write a backup page to `KIMBISEO_DRAFTS_PARENT_PAGE_ID` |
| `KIMBISEO_DRAFTS_PARENT_PAGE_ID` | needed when KB backup on | Notion page ID that receives draft backups |
| `NOTION_PROJECTS_DB_ID` | optional | Database ID for the 프로젝트 KB; when set, every draft auto-creates a row |
| `NOTION_PROJECTS_PARENT_PAGE_ID` | used by `scripts/setup_projects_db.py` | Parent page under which the bootstrap script creates the 프로젝트 DB |
| `KIMBISEO_PROPOSAL_CONFIG_DIR` | optional, default `<repo_root>/config/` | Override config dir for `proposal_data` (company.yaml, clients.yaml, schedule_template.yaml) — used to switch TheKIE-side data without touching the bundled config |
| `FIGMA_ACCESS_TOKEN` | optional | Enables `figma_get_*` REST read tools |
| `FIGMA_MCP_TOKEN` | optional | Enables beta MCP write path; currently broken (token rejected) → graceful fallback to REST |
| `FIGMA_MCP_URL` | optional, default `https://mcp.figma.com/mcp` | Override for self-hosted / beta MCP |
| `KIMBISEO_ENABLE_CC_DELEGATE=1` | optional, default off | Exposes `delegate_to_claude_code` tool to design agent |
| `KIMBISEO_CLAUDE_BINARY` | optional | Absolute path to `claude` CLI; falls back to PATH lookup |
| `DATA_GO_KR_API_KEY` | optional | 조달청 g2b API |
| `EXA_API_KEY` | optional | `web_search` fallback when Anthropic native search fails |

## Bot restart matters (still mostly true)

The default in-memory `STORE` is volatile across process restarts. When `KIMBISEO_THREAD_STATE_DB_PATH` is set, conversation history + cached files survive restarts.


<!-- nx configuration start-->
<!-- Leave the start & end comments to automatically receive updates. -->

## General Guidelines for working with Nx

- For navigating/exploring the workspace, invoke the `nx-workspace` skill first - it has patterns for querying projects, targets, and dependencies
- When running tasks (for example build, lint, test, e2e, etc.), always prefer running the task through `nx` (i.e. `nx run`, `nx run-many`, `nx affected`) instead of using the underlying tooling directly
- Prefix nx commands with the workspace's package manager (e.g., `pnpm nx build`, `npm exec nx test`) - avoids using globally installed CLI
- You have access to the Nx MCP server and its tools, use them to help the user
- For Nx plugin best practices, check `node_modules/@nx/<plugin>/PLUGIN.md`. Not all plugins have this file - proceed without it if unavailable.
- NEVER guess CLI flags - always check nx_docs or `--help` first when unsure

## Scaffolding & Generators

- For scaffolding tasks (creating apps, libs, project structure, setup), ALWAYS invoke the `nx-generate` skill FIRST before exploring or calling MCP tools

## When to use nx_docs

- USE for: advanced config options, unfamiliar flags, migration guides, plugin configuration, edge cases
- DON'T USE for: basic generator syntax (`nx g @nx/react:app`), standard commands, things you already know
- The `nx-generate` skill handles generator discovery internally - don't call nx_docs just to look up generator syntax


<!-- nx configuration end-->