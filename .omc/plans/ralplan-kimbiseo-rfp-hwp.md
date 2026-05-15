# Ralplan: Kimbiseo RFP → `.hwpx` Pipeline (v3 — deliberate consensus mode)

**Authoritative spec:** [`c:/Users/Nam/Desktop/Slack-App/.omc/specs/deep-interview-kimbiseo-rfp-to-hwp-pipeline.md`](../specs/deep-interview-kimbiseo-rfp-to-hwp-pipeline.md) (ambiguity 16.5%, PASSED)
**Predecessor:** schema-agnostic refactor at commit `6b5345e` (74 tests passing)
**Mode:** ralplan DELIBERATE (retroactively engaged in iteration 2 — architectural pivot meets the bar)
**Iteration:** 3 of N (v2 reviewed; Critic verdict ITERATE with 4 MUST + 2 SHOULD; all closed below)

> **v3 surgical fixes per Critic iter 2 (6 focused edits, no restructure):** (1) Task 4b moved from Wave 1 to Wave 2 — its `Dependencies: Tasks 1, 2, 4` made the prior Wave-1 labeling a dependency cycle. Wave 2 is now `{Task 4b, Task 5}`. (2) New env var `KIMBISEO_PROPOSE_REFERENCES_DIR` added to Task 11 runbook and Task 4b ACs, replacing hard-coded `c:\Users\Nam\tas\skill\propose\references\` paths; startup validation raises `RuntimeError` with Korean message when missing. (3) Task 9 channel_id lookup reversed to `payload.get("channel") or context.get("channel_id")` with a code comment explaining why payload is primary in Slack Bolt assistant context. (4) Task 4's verified CLI surface now lists `md_parser.py` with its real argv (Option X — adding a `md_parser(...)` public-API wrapper in `hwpx_runner.py`, not bypassing via raw subprocess). (5) Line 169 prose reworded — `app.py:64` extraction is Task 9's work, not an existing-state claim. (6) Task 7 tool-count prose rewritten as a single clean statement (no mid-paragraph self-correction).

> **v1→v2 architectural pivot.** v1 specified a `services/skill_runner.py` that shelled out to `claude --skill <name> --command <cmd> --workdir <dir> --json '{...}'`. The Architect probed the installed Claude Code CLI and **that flag set does not exist**. `propose` is a documented procedure (9 steps, interactive `AskUserQuestion` mid-flow), not a CLI entrypoint. The runner would have failed on day one. v2 pivots to **Option C: in-process orchestration of `propose`'s procedure via Anthropic API + direct subprocess invocation of `hwpx-core`'s real `scripts/*.py`**. The HWP-build seam is preserved (real CLI exists). The `propose` flow is reimplemented as a Python pipeline in the bot.

> **Output format clarification.** `hwpx-core`'s Critical Rule #1 states `.hwp` (binary) is NOT supported — only `.hwpx`. The spec's "deliver `.hwp`" criterion is satisfied by `.hwpx`, which 한컴오피스 opens natively. v2 uses `.hwpx` end-to-end; this is reflected in Task 8 acceptance criteria and the runbook.

---

## RALPLAN-DR Summary

### Principles

1. **Reuse real artifacts, not fictional CLIs.** `hwpx-core/scripts/*.py` exist on disk and are subprocess-callable today (verified at `c:\Users\Nam\.claude\skills\hwpx-core\scripts\`). `propose`'s scripts (`extract_pptx.py`, `extract_hwp.py`, `extract_pdf.py`, `citation_lint.py`) also exist at `c:\Users\Nam\tas\skill\propose\scripts\`. v2 calls these directly. v2 does NOT shell out to a hypothetical `claude --skill` flag.
2. **Schema-agnostic stays schema-agnostic.** Notion reads/writes remain free-form (per `feedback_schema_agnostic_notion_preference`). No rigid KB schema. No new Notion DBs required to run.
3. **Claude routes, Python dispatches.** Source-routing (internal vs external; which Korean public DB) stays with the agent loop's tool selection. Deterministic Python only does transport, parsing, and the linter.
4. **One ask short-circuit only.** Disambiguation reuses the existing `ask_user_question` tool short-circuit in [services/agent.py:86-102](../../services/agent.py#L86-L102). `propose`'s "gap-filling intake" step (its step 4) maps to this same short-circuit — we do NOT invent a second pause mechanism.
5. **Wall-clock budget is a feature.** The 30-min target (spec §Acceptance) is enforced by an explicit `RunBudget` object passed through `ctx`, with hard caps per phase: research ≤ 8 min, draft ≤ 15 min, compose ≤ 5 min. Exceeding a phase triggers the documented **draft-without-references fallback** (defined under Decision Drivers below). This is a concrete code artifact, not a wish.

### Decision Drivers

1. **Skill-invocation mechanism risk (RESOLVED by Architect probe).** The probe confirmed `claude --skill / --command / --workdir / --json` flags do NOT exist on the installed binary. `propose` is an interactive procedure. `hwpx-core` is a set of subprocess-callable Python scripts. The decision: subprocess `hwpx-core` directly; reimplement `propose`'s flow in-process.
2. **30-min wall-clock feasibility.** Research-heavy pipelines (web + Korean public DB + Notion + Slack history) easily exceed budget if serialized. The architecture parallelizes internal + external research at the agent-loop level and enforces caps via `RunBudget`.
3. **Test isolation.** Adding ~6 new tools without breaking the 74-test mock-based suite. Each new tool needs the same `@patch`-friendly seam the existing 7 tools have.
4. **`RunBudget` discipline (new driver — promoted from a Risk-#2 mitigation in v1).** Wall-clock SLA is a primary requirement (spec §Acceptance row 9). v2 elevates `RunBudget` from "mitigation prose" to a first-class code artifact at `services/run_budget.py`, threaded through `ctx` and enforced at tool-dispatch boundaries. **Concrete fallback:** when `compose_phase` budget is exceeded, the bot skips `propose`'s steps 5 (capability mapping) + 6 (outline approval) and goes directly from step 4 (gap-fill) → step 7 (draft) with `evidence=[]` and posts the Korean message *"⏱ 시간 예산 초과 — 회사 자료 매칭 없이 초안만 생성합니다. 본문 보강은 수동으로 진행해 주세요."* before invoking `hwpx-core`.

### Viable Options (re-derived from Principles 1, 3, 5 + Drivers 1, 4)

| | Option A (v1) — `claude --skill` subprocess | Option B — direct function-import | **Option C (recommended)** — in-process `propose` flow + `hwpx-core` subprocess |
|---|---|---|---|
| Approach | Shell `claude --skill propose --command ...` per call | Import `propose` / `hwpx-core` Python entry points into `services/` | Reimplement `propose`'s 9-step procedure in `services/propose_pipeline.py` via Anthropic API; subprocess ONLY `hwpx-core/scripts/build_hwpx.py` |
| Skill CLI surface required | `claude --skill`, `--command`, `--workdir`, `--json` (Architect: **DO NOT EXIST**) | None (Python imports) | Only `python "$SKILL_DIR/scripts/build_hwpx.py" --header ... --section ... --output ...` (verified at hwpx-core/SKILL.md §Workflow 1) |
| Cold-start tax | 5-15 s per skill call (with a real CLI; moot since CLI doesn't exist) | 0 s | ~0.5 s for `hwpx-core` subprocess (Python startup) |
| Interactive `AskUserQuestion` handling | Subprocess would stall (per `propose`/SKILL.md step 4) | Works if reimplemented | Works — reuses existing bot short-circuit at [services/agent.py:86-102](../../services/agent.py#L86-L102) |
| `propose` step 4 (gap-filling) | Stalls — no stdin channel | Works | **Native fit** — already the bot's main loop pattern |
| `propose` step 8 (citation lint, exit 1 → 1 retry) | Indirect — depends on CLI | Works | Direct — subprocess `citation_lint.py` (verified script exists) |
| Output discipline | `.hwp` (claimed; not actually deliverable — `propose` MVP exports DOCX) | Mixed | `.hwpx` (consistent with `hwpx-core` Critical Rule #1; `propose`'s `export_docx.py` not used) |
| Anthropic API cost | Low (skill runs in subprocess) | Low | **Higher** — extractor + outliner + drafter are separate API calls (see Risk #11) |
| Bot LOC delta | ~150 | ~400 (plus skill refactor) | **~450** |
| Test mocking | Mock `subprocess.run` (but the subprocess never works) | Mock function imports | Mock `anthropic.Anthropic.messages.create` (already done in 74 tests) + `subprocess.run` (single new boundary) |
| Schema-agnostic Notion preserved | Yes | At risk (transitive dep churn) | Yes |

**Recommended Option: C (in-process `propose` flow + `hwpx-core` subprocess only)**

Re-derivation:
- **Principle 1 (real artifacts):** Option A relies on a CLI that doesn't exist (verified). Option B requires `propose`'s scripts to be importable, but they're CLI scripts under `c:\Users\Nam\tas\skill\propose\scripts\` and import-coupling adds dep churn risk to a schema-agnostic bot. Option C uses what actually exists.
- **Principle 3 (Claude routes, Python dispatches):** Option C keeps the agent loop in charge of source-routing; `propose_pipeline.py` is just a tool the agent calls. Option A's subprocess opacity would hide the routing decisions inside an opaque shell call.
- **Principle 5 (budget is a feature):** Option C lets `RunBudget` enforce per-phase caps because every Anthropic call is in-process. Option A can't enforce mid-skill; Option B can but at higher coupling cost.
- **Driver 1 (skill-invocation, RESOLVED):** Architect probe invalidated Option A. Option B requires upstream skill refactoring (out of scope). Option C is the only one that works against today's installed surfaces.
- **Driver 4 (RunBudget):** Only Option C lets us insert budget gates between extractor → outliner → drafter — the exact phases that vary in cost.

**Honest cost.** Option C costs ~450 LOC (vs. ~150 for v1) and 3-5 additional Anthropic API calls per RFP. The benefit: it actually works against the current installed surface, surfaces budget enforcement, and inherits the bot's existing `ask_user_question` short-circuit verbatim. The cost is acceptable; the alternative is shipping broken.

**Why Options A and B are invalidated, not merely worse.** Option A: CLI surface does not exist (Architect probe). Option B: `propose`'s scripts are CLI tools, not importable libraries; making them importable requires upstream skill refactor (out of scope per spec §Non-Goals row 6 — though see ADR §Alternatives for the distinction between "replacing `hwpx-core`" and "reimplementing `propose`'s documented procedure").

---

## ADR

### Decision

Orchestrate the Korean RFP→`.hwpx` pipeline by extending the existing Anthropic agent loop with 6 new tools (web search, Slack history, RFP extraction, propose pipeline, hwpx build, Slack upload) and a `RunBudget` context object. `propose`'s 9-step procedure is reimplemented in-process at `services/propose_pipeline.py` via `anthropic.Anthropic.messages.create` calls plus subprocess invocations of `propose`'s extractor/linter scripts. `hwpx-core`'s real `scripts/build_hwpx.py` + `validate.py` + `page_guard.py` are invoked as subprocesses through a thin `services/hwpx_runner.py` wrapper. Output format is `.hwpx` (per `hwpx-core` Critical Rule #1).

### Drivers

- Minimize coupling between the Slack bot and the `propose`/`hwpx-core` skills' internals. (Only `hwpx-core`'s CLI scripts cross the subprocess boundary; `propose`'s flow is reimplemented, not imported.)
- Preserve the existing schema-agnostic Notion contract and the `ask_user_question` short-circuit pattern.
- Stay under the 30-min wall-clock budget via parallelized research and the `RunBudget` enforcement object.
- Keep the 74-test mock-based suite green; every new tool must be patchable from `tests/services/`.

### Alternatives considered

- **Option A — `claude --skill` subprocess (v1 plan).** **Rejected — empirically invalidated.** The Architect probed `claude --help` on the installed Claude Code binary and confirmed `--skill`, `--command`, `--workdir`, `--json` flags do not exist. v1 was built on a fictional CLI surface. Furthermore, `propose/SKILL.md` documents an interactive `AskUserQuestion` step (its step 4) that would stall any non-interactive subprocess. v1 shipped broken; v2 pivots.
- **Option B — direct function-import.** Rejected. `propose`'s scripts (`c:\Users\Nam\tas\skill\propose\scripts\*.py`) are CLI tools with `argparse` entrypoints, not importable libraries. Refactoring them into importable functions is upstream skill work that's out of scope. The dependency-churn risk to the schema-agnostic Notion stack is real (lxml / python-docx version pins).
- **Reimplementing `hwpx-core`'s HWP/XML build pipeline in `services/`.** **Rejected by spec §Non-Goals row 6** ("NOT a replacement for `propose` / `hwpx-core`"). v2 does NOT touch `hwpx-core`'s XML builder. Note: the Non-Goal forbids replacing `hwpx-core` (the XML builder, which is a sophisticated artifact). It does NOT forbid reimplementing `propose`'s documented procedure — `propose`'s SKILL.md is a 9-step orchestration recipe, not a library, and the spec's §Acceptance criteria mandate Claude-driven flow (RFP extraction + clarifying questions + research + composition). v2 honors the Non-Goal at the `hwpx-core` boundary precisely; the `propose`-reimplementation distinction is documented here so future Architect re-reviews don't flag this as a Non-Goal violation.
- **HTTP microservice for skill invocation.** Rejected — adds deploy/operate burden for a ≤10-user internal tool.
- **Defer external sources to v2 (i.e., a v0 with internal-only).** Rejected in spec round 6 — external sources are essential to the <30 min target.

### Why chosen

Option C is the only option that (a) compiles against today's installed surfaces, (b) inherits the existing `ask_user_question` short-circuit without invention, (c) gives `RunBudget` real enforcement points (between API calls), and (d) keeps `hwpx-core` untouched as the §Non-Goals row 6 requires. The ~300 LOC overhead vs. v1 is the price of reality.

### Consequences

**Positive:**
- The plan compiles. Day-one v2 implementation does not depend on fictional flags.
- `propose`'s gap-filling step maps natively onto the bot's existing `ask_user_question` short-circuit.
- `RunBudget` is enforceable at every Anthropic-call boundary because the flow is in-process.
- The single subprocess boundary (`hwpx-core`) is well-understood and testable via `subprocess.run` mocks.
- `hwpx-core` can evolve independently — bot only depends on three CLI flag shapes (`build_hwpx.py`, `validate.py`, `page_guard.py`).

**Negative:**
- ~3-5 additional Anthropic API calls per RFP (extractor / outliner / drafter / linter retry / final synthesis). Token cost increase ~$0.10-$0.30 per draft at current `claude-sonnet-4-5` pricing. Documented in Risk #11.
- The `propose` procedure is now duplicated (canonical in `c:\Users\Nam\tas\skill\propose\SKILL.md`; reimplementation in `services/propose_pipeline.py`). Drift risk if upstream `propose` evolves. Mitigation: pin `propose_pipeline.py` to the procedure as documented at the commit of v2 landing; add a docstring header citing the source SKILL.md path so future maintainers know to re-sync.
- `.hwpx` (not `.hwp`) is the deliverable. 한컴오피스 opens both, but the spec said `.hwp`. Documented as a benign clarification in the runbook.

### Follow-ups (deferred)

- Cross-thread memory (already deferred per `project_kimbiseo_memory_layer_design_deferred`).
- Additional Korean public DB adapters beyond data.go.kr (KISTEP / NIA / 정부24) — add when concrete need surfaces.
- Streaming progress updates from `hwpx-core` subprocess back to Slack (currently single Korean status ping).
- v2 PPTX / DOCX output formats (explicit Non-Goal for v1 per spec §Non-Goals row 4).
- True `propose`-skill sync (a separate skill upgrade that exposes its prompts as a package so bot can import instead of reimplement).

---

## Pre-Mortem (deliberate-mode required section)

Three failure scenarios named upfront, with how the v2 plan addresses each:

### Scenario 1: Fictional skill CLI strikes again

**Failure mode:** Executor agent starts implementing Task 4 (`hwpx_runner.py`) and discovers an `hwpx-core` script CLI flag has subtly shifted (e.g., `--header` → `--header-path`), or the `$SKILL_DIR` resolution doesn't work from the bot's working directory.

**How v2 addresses it:**
- Task 4 AC requires resolving `HWPX_CORE_SKILL_DIR` via env var with explicit fallback to a `Glob`-equivalent search (the SKILL.md documents this exact fallback pattern). Implementation reads `os.environ.get("HWPX_CORE_SKILL_DIR")` first.
- Task 4 includes a **real-CLI smoke test** (`tests/services/test_hwpx_runner_smoke.py`) gated by `pytest.importorskip`-style check: if `HWPX_CORE_SKILL_DIR` is unset or the script is missing, the test is skipped — but if the env var IS set in CI, the test runs `python "$SKILL_DIR/scripts/build_hwpx.py" --template base --output /tmp/smoke.hwpx` end-to-end and asserts the file exists and `validate.py` exits 0.
- Test-mode mocks intercept `subprocess.run` so unit tests never depend on the real script.

### Scenario 2: `propose`'s interactive intake stalls the bot

**Failure mode:** `propose_pipeline.py` reaches step 4 (gap-filling) with 3 missing fields. The pipeline returns to the agent loop expecting `ask_user_question` short-circuit semantics, but the per-call `ctx` doesn't propagate through, so the bot either (a) hangs waiting for a response that's not threaded back, or (b) silently proceeds with `pricing=None` and produces a bizarre draft.

**How v2 addresses it:**
- Task 4b (`propose_pipeline.py`) does NOT call `ask_user_question` directly. Instead, when it detects missing required fields (`pricing`, `team`, `differentiators`, `win_themes` per `propose/SKILL.md` step 4), it raises a typed `ProposePipelineNeedsInputError(missing_fields=[...])`. The agent-loop dispatch catches this and translates it into an `ask_user_question` tool result that gets emitted in the same Anthropic turn — meaning the existing short-circuit at [services/agent.py:86-102](../../services/agent.py#L86-L102) handles it verbatim, no second mechanism.
- Task 7 AC explicitly tests this: `tests/services/test_propose_pipeline.py::test_missing_field_surfaces_ask_user_question` asserts the exception is raised when `pricing` is missing AND the exception payload contains the 4 missing field names.
- Task 9 AC asserts `ctx` propagation: `_build_dispatch(ctx)` raises `RuntimeError("channel_id not threaded through ctx")` when a tool that needs `channel_id` is called without one, instead of silently using `None` (matches Critic required change #7 — raising stub, not backward-compat shim).

### Scenario 3: `hwpx-core` output validation fails (corrupt/empty `.hwpx`)

**Failure mode:** `hwpx_runner.build(...)` returns a path. `validate.py` exits 0. But the file is 200 bytes (a stub) or has the wrong MIME, or 한컴오피스 fails to open it. The bot uploads garbage to Slack. The user opens it, sees an error dialog, loses trust.

**How v2 addresses it:**
- Task 4 AC defines a **3-layer validation gate** between `hwpx_runner.build()` and the Slack upload:
  1. **Size check:** file must be > 4096 bytes (an empty HWPX with just `mimetype` is ~2 KB; a real draft is ≥ 10 KB).
  2. **Magic bytes:** file is a ZIP (starts with `PK\x03\x04`); first ZIP entry is exactly `mimetype` with content `application/hwp+zip` (per `hwpx-core` Critical Rule #3).
  3. **`validate.py` exit code 0** (already a `hwpx-core` requirement).
- All three must pass. If any fails, the bot does NOT upload — it posts the Korean error *"❌ HWPX 생성 검증 실패: <reason>. 원본 텍스트를 다시 점검해 주세요."* and includes the validate.py stderr tail.
- Task 8 (Slack upload) AC requires `validate_hwpx_output(path) -> None | raises HwpxValidationError` is called immediately before `files_upload_v2`.
- Integration test (Task 10) covers the failure branch: a fixture `tests/integration/fixtures/corrupt_hwpx.bin` (256 bytes of zeros) triggers the failure path and asserts no `files_upload_v2` call is made.

### Pre-Mortem-derived test cases

| Scenario | Test file | Test name |
|---|---|---|
| 1 | `tests/services/test_hwpx_runner_smoke.py` | `test_real_build_hwpx_smoke_skipped_if_skill_missing` |
| 1 | `tests/services/test_hwpx_runner.py` | `test_build_argv_uses_skill_dir_env` |
| 2 | `tests/services/test_propose_pipeline.py` | `test_missing_field_surfaces_ask_user_question` |
| 2 | `tests/services/test_propose_pipeline.py` | `test_ctx_propagates_or_raises` |
| 3 | `tests/services/test_hwpx_runner.py` | `test_validation_gate_rejects_short_file` |
| 3 | `tests/services/test_hwpx_runner.py` | `test_validation_gate_rejects_wrong_magic_bytes` |
| 3 | `tests/integration/test_rfp_to_hwp_e2e.py` | `test_corrupt_hwpx_blocks_slack_upload` |

---

## Implementation Plan (Task Graph)

**Conventions:** All paths absolute from the repo root `c:/Users/Nam/Desktop/Slack-App/`. New files use existing module layout. Tests follow the mock-based pattern already established in [tests/conftest.py](../../tests/conftest.py).

**Verified file/line references (Architect file-reference check applied):**
- `services/agent.py:46` — `run(user_text, thread_ts)` signature (Task 9 ctx target). VERIFIED.
- `services/agent.py:113-121` — actual **7-entry** `_TOOL_DISPATCH` (v1 said 8; v2 corrected). VERIFIED.
- `prompts/tools.py:12` — `NOTION_TOOLS` list with 8 schemas total (7 callable tools + `ask_user_question`). VERIFIED.
- `listeners/assistant.py:38` — `agent_run(user_text=..., thread_ts=...)` call site (needs `channel_id` from `context.get("channel_id")` per Slack Bolt assistant payload). VERIFIED.
- `app.py:64` — `app_mention` call site exists; Task 9 will add `channel_id = event.get("channel")` extraction at this call site (not present in current code).
- `tests/test_tools.py:8-17` — assertion of the 8-element name set (must update to add 6 new names). VERIFIED.
- `c:/Users/Nam/.claude/skills/hwpx-core/SKILL.md` — confirmed real subprocess scripts at `c:/Users/Nam/.claude/skills/hwpx-core/scripts/` with documented argv. VERIFIED.
- `c:/Users/Nam/.claude/skills/propose/SKILL.md` — confirmed 9-step interactive procedure; scripts at `c:/Users/Nam/tas/skill/propose/scripts/`; MVP exports DOCX (not HWP). VERIFIED.

### Wave 1 — Independent infrastructure (parallelizable)

#### Task 1: `services/web_search.py` — Anthropic web_search tool wrapper

**Files:**
- Create: `services/web_search.py`
- Create: `tests/services/test_web_search.py`

**Description:** Wrap Anthropic's server-side web search. Normalize records to `{title, url, snippet, fetched_at}`. Korean queries supported (UTF-8 in/out). Includes an Exa SDK fallback pinned from day one (per Critic required change #13 and Architect SHOULD #10).

**Dependencies:** none — Wave 1

**Acceptance criteria:**
- [ ] `web_search(query: str, max_results: int = 8, locale: str = "ko-KR") -> list[dict]` returns at most `max_results` records.
- [ ] Records have stable keys `{title, url, snippet, fetched_at}` — empty string for missing fields, never None.
- [ ] Korean query string round-trips correctly (no mojibake).
- [ ] **Step 0 of implementation:** verify the current Anthropic web_search tool name and schema via `mcp__plugin_context7_context7__resolve-library-id "anthropic"` + `query-docs`. Do NOT commit a hardcoded `"web_search_20250305"` schema name to the AC or the implementation. The first PR commit message lists the verified schema name.
- [ ] Exa fallback wired from day one: if `os.environ.get("EXA_API_KEY")` is set AND the Anthropic call fails (rate limit / 5xx), fall back to `exa_py.Exa(...).search_and_contents(...)`. Tests cover both branches.
- [ ] On both backends failing, raises `RuntimeError` with sanitized message (no API key in traceback), following the [services/g2b.py:75-100](../../services/g2b.py#L75-L100) pattern.
- [ ] Test mocks `anthropic.Anthropic.messages.create` AND `exa_py.Exa`; asserts the tool schema is verified at runtime, not hardcoded.

**Implementation outline:**
```python
# services/web_search.py
def web_search(query, max_results=8, locale="ko-KR"):
    try:
        return _anthropic_web_search(query, max_results, locale)
    except (RateLimitError, APIError):
        if os.environ.get("EXA_API_KEY"):
            return _exa_fallback(query, max_results, locale)
        raise RuntimeError("web_search failed and EXA_API_KEY unset")
```

**Risks / notes:** v1 hardcoded `web_search_20250305` in the AC. v2 removes that — schema name comes from a runtime context7 verification step. The Exa fallback being day-one (not "future iteration") closes Architect SHOULD #10.

---

#### Task 2: `services/slack_history.py` — Slack thread/channel history retrieval

**Files:**
- Create: `services/slack_history.py`
- Create: `tests/services/test_slack_history.py`

**Description:** Wrap `conversations.history` + `conversations.replies` from `slack_sdk.WebClient`. Expose `search_thread_history(query, channel_id=None, days_back=90, limit=30)` with substring/NFC-normalized Korean+English match. No `search.messages` (requires user token we don't have).

**Dependencies:** none — Wave 1

**Acceptance criteria:**
- [ ] Function: `search_thread_history(query: str, channel_id: str | None = None, days_back: int = 90, limit: int = 30) -> list[dict]`.
- [ ] Records keys: `{ts, channel, user, text, permalink, thread_ts}`.
- [ ] When `channel_id` is None, iterates over channels the bot is a member of.
- [ ] Korean substring match is case-insensitive and Unicode-normalized (NFC).
- [ ] On `SlackApiError`, raises `RuntimeError` with sanitized message.
- [ ] Tests use `@patch("slack_sdk.WebClient")` and verify pagination + day-window cursor logic.

**Implementation outline:** (unchanged from v1)

**Risks / notes:** Bot needs `channels:history`, `groups:history`, `im:history` scopes — document in the runbook (Task 11).

---

#### Task 3: `services/run_budget.py` — wall-clock budget object (NEW, promoted from v1 Risk-#2 mitigation per Critic required change #5)

**Files:**
- Create: `services/run_budget.py`
- Create: `tests/services/test_run_budget.py`

**Description:** Concrete code artifact (not prose) enforcing the 30-min spec budget. Per-phase caps. Raises a typed exception when exceeded so the agent loop can branch to the documented fallback.

**Dependencies:** none — Wave 1

**Acceptance criteria:**
- [ ] Module defines `RunBudget` dataclass:
  ```python
  @dataclass
  class RunBudget:
      research_s: int = 480   #  8 min
      draft_s: int = 900      # 15 min
      compose_s: int = 300    #  5 min
      _started_at: float = field(default_factory=time.perf_counter)
      _phase_started: dict[str, float] = field(default_factory=dict)

      def start(self, phase: str) -> None: ...
      def check(self, phase: str) -> None:  # raises BudgetExceededError(phase, elapsed_s)
      def elapsed_total_s(self) -> float: ...
  ```
- [ ] `BudgetExceededError(RuntimeError)` subclass with attributes `phase`, `elapsed_s`, `cap_s`.
- [ ] Threaded through `ctx` in Task 9; enforcement points (concrete file:line citations to be added in the executor's commit):
  - `services/propose_pipeline.py` — call `ctx["budget"].check("research")` before each web_search / notion_query_database / slack_history_search tool dispatch.
  - `services/propose_pipeline.py` — call `ctx["budget"].check("draft")` before the drafter Anthropic call.
  - `services/hwpx_runner.py` — call `ctx["budget"].check("compose")` before `subprocess.run(["python", build_hwpx.py, ...])`.
- [ ] **Fallback behavior** on `BudgetExceededError` raised in `compose` phase: bot skips `propose`'s step 5 (capability mapping) + step 6 (outline approval); goes directly from step 4 → step 7 with `evidence=[]`; posts Korean message *"⏱ 시간 예산 초과 — 회사 자료 매칭 없이 초안만 생성합니다. 본문 보강은 수동으로 진행해 주세요."* via `say()`; then proceeds to `hwpx_runner.build(...)` and `slack_upload`.
- [ ] **Fallback behavior** on `BudgetExceededError` raised in `research` phase: skips remaining external searches; goes straight to draft with whatever context was collected; posts *"⏱ 외부 검색 시간 초과 — 내부 자료만으로 초안을 진행합니다."*.
- [ ] Tests cover: each phase's `check()` raises after its cap is exceeded; the fallback branch's Korean string is asserted verbatim; `elapsed_total_s()` works.

**Implementation outline:**
```python
# services/run_budget.py
class BudgetExceededError(RuntimeError):
    def __init__(self, phase: str, elapsed_s: float, cap_s: float):
        super().__init__(f"{phase} budget exceeded: {elapsed_s:.0f}s > {cap_s}s")
        self.phase = phase; self.elapsed_s = elapsed_s; self.cap_s = cap_s

@dataclass
class RunBudget:
    research_s: int = 480
    draft_s: int = 900
    compose_s: int = 300
    _phase_started: dict = field(default_factory=dict)

    def start(self, phase: str):
        self._phase_started[phase] = time.perf_counter()

    def check(self, phase: str):
        started = self._phase_started.get(phase) or time.perf_counter()
        elapsed = time.perf_counter() - started
        cap = getattr(self, f"{phase}_s")
        if elapsed > cap:
            raise BudgetExceededError(phase, elapsed, cap)
```

**Risks / notes:** This is now a concrete code artifact, not a wish (Critic required change #5 closed). Tests are independent of the rest of the pipeline.

---

#### Task 4: `services/hwpx_runner.py` — subprocess wrapper for `hwpx-core`'s real scripts (RENAMED from `skill_runner.py`, SCOPED DOWN per Critic required change #3)

**Files:**
- Create: `services/hwpx_runner.py`
- Create: `tests/services/test_hwpx_runner.py`
- Create: `tests/services/test_hwpx_runner_smoke.py` (skipped if `HWPX_CORE_SKILL_DIR` unset)

**Description:** Single seam for invoking `hwpx-core`'s real subprocess-callable Python scripts. **Does NOT touch `propose`** — `propose`'s flow lives in Task 4b. Wraps `subprocess.run`, captures stderr separately, applies a timeout, validates the output, and handles temp-directory lifecycle.

**Verified CLI surface (against `c:/Users/Nam/.claude/skills/hwpx-core/SKILL.md`):**
- `python "$SKILL_DIR/scripts/build_hwpx.py" --header <path> --section <path> --output <path>` (SKILL.md §Workflow 1, "기본 사용법" + "레퍼런스 기반 빌드")
- `python "$SKILL_DIR/scripts/build_hwpx.py" --template <base|gonmun|report|minutes|proposal> --section <path> --output <path>` (same)
- `python "$SKILL_DIR/scripts/validate.py" <path>` (SKILL.md §Workflow 4)
- `python "$SKILL_DIR/scripts/page_guard.py" --reference <path> --output <path>` (SKILL.md §Workflow 5 step 6)
- `python "$SKILL_DIR/scripts/text_extract.py" <path>` (used by `extract_rfp` Task 5; SKILL.md §Workflow 3)
- `python "$SKILL_DIR/scripts/md_parser.py" <markdown_path> <out_parsed.json>` (SKILL.md §Workflow 7 step 2 — Markdown → parsed JSON for downstream `xml_writer`). **v3 addition (MUST-4 / Option X chosen):** wrapped in `hwpx_runner.md_parser(...)` public-API rather than invoked via raw subprocess from `propose_pipeline.py`, preserving the single-seam discipline.
- `python "$SKILL_DIR/scripts/xml_writer.py" --input <parsed.json> --style-config <styles.json> --output <fragment.xml>` (SKILL.md §Workflow 7 step 3)

**Dependencies:** none — Wave 1

**Acceptance criteria:**
- [ ] Module-level constant `SKILL_DIR = Path(os.environ.get("HWPX_CORE_SKILL_DIR", _glob_fallback()))` where `_glob_fallback()` searches the user's claude install path (`c:/Users/Nam/.claude/skills/hwpx-core/` is the verified default).
- [ ] Public functions:
  - `build(template: str, section_xml_path: Path, output_path: Path, *, header_xml_path: Path | None = None, timeout_s: int = 300) -> Path`
  - `validate(hwpx_path: Path, *, strict: bool = False, timeout_s: int = 60) -> None`  (raises `HwpxValidationError` on non-zero exit)
  - `page_guard(reference: Path, output: Path, *, timeout_s: int = 60) -> None`
  - `text_extract(hwpx_path: Path, *, format: Literal["plain","markdown"] = "plain", timeout_s: int = 60) -> str`
  - **`md_parser(md_path: Path, out_parsed_json_path: Path, *, timeout_s: int = 60) -> Path`** (v3 addition per MUST-4 Option X — wraps `python "$SKILL_DIR/scripts/md_parser.py" <md_path> <out_parsed_json_path>`; returns the JSON path; raises `HwpxValidationError(stage="md_parser")` on non-zero exit)
  - **`xml_writer(parsed_json_path: Path, output_xml_path: Path, *, style_config_path: Path | None = None, timeout_s: int = 60) -> Path`** (v3: promotes the inline subprocess pattern to a public wrapper for symmetry with `md_parser`; `propose_pipeline` step 9 now chains `md_parser(...)` → `xml_writer(...)` → `build(...)` through the single `hwpx_runner` seam)
- [ ] `HwpxValidationError(RuntimeError)` exception with `{stage, exit_code, stderr_tail}` attrs.
- [ ] On non-zero exit code: raises `HwpxValidationError`. On timeout: raises `HwpxValidationError(stage="timeout")`.
- [ ] **Validation gate** (Pre-Mortem Scenario 3) lives here as `_validate_hwpx_output(path: Path) -> None`:
  - File size > 4096 bytes.
  - First 4 bytes are `PK\x03\x04` (ZIP magic).
  - First ZIP entry name == `mimetype`, content == `application/hwp+zip` (per `hwpx-core` Critical Rule #3).
- [ ] `build(...)` calls `_validate_hwpx_output(output_path)` AND `validate(output_path)` AND `page_guard(reference=..., output=output_path)` (when a reference was provided) before returning the path.
- [ ] Tests mock `subprocess.run`, verify argv shape (including `--header` / `--section` / `--output` / `--template`), working directory, timeout propagation.
- [ ] Smoke test in `test_hwpx_runner_smoke.py` runs the real `build_hwpx.py --template base --output /tmp/smoke.hwpx`; skipped via `pytest.skip` when `HWPX_CORE_SKILL_DIR` unset OR the script missing.

**Implementation outline:**
```python
# services/hwpx_runner.py
class HwpxValidationError(RuntimeError): ...

SKILL_DIR = Path(os.environ.get("HWPX_CORE_SKILL_DIR") or _glob_skill_dir())

def build(template, section_xml_path, output_path, *, header_xml_path=None, timeout_s=300):
    argv = ["python", str(SKILL_DIR / "scripts" / "build_hwpx.py"),
            "--template", template, "--section", str(section_xml_path),
            "--output", str(output_path)]
    if header_xml_path:
        argv += ["--header", str(header_xml_path)]
    _run(argv, timeout_s, stage="build")
    _validate_hwpx_output(output_path)
    validate(output_path)
    return output_path

def _validate_hwpx_output(path):
    if path.stat().st_size < 4096: raise HwpxValidationError("size", ...)
    with open(path, "rb") as f:
        if f.read(4) != b"PK\x03\x04": raise HwpxValidationError("zip_magic", ...)
    with zipfile.ZipFile(path) as zf:
        first = zf.infolist()[0]
        if first.filename != "mimetype": raise HwpxValidationError("mimetype_first", ...)
        if zf.read("mimetype").strip() != b"application/hwp+zip":
            raise HwpxValidationError("mimetype_content", ...)
```

**Risks / notes:** Risk #1 from v1 ("CLI surface differs from what `skill_runner.py` assumes") is now closed — argv is verified against the real `SKILL.md`. The remaining risk shifts to drift if `hwpx-core` evolves; mitigated by the smoke test.

---

#### Task 4b: (moved to Wave 2 — see below)

> **v3 relocation note:** Task 4b was mis-labeled Wave 1 in v2 despite declaring `Dependencies: Tasks 1, 2, 4`. Tasks 1, 2, 4 are all Wave 1, so 4b cannot also be Wave 1 — that would be a dependency cycle masked by labeling. The full Task 4b section now lives under `### Wave 2 — Tools that expose Wave 1 to Claude` (after Task 5, before Task 7). The Wave 2 ordering is: **{Task 4b, Task 5, Task 7, Task 8}**.

**Description:** Reimplement `propose/SKILL.md`'s 9-step procedure in-process via `anthropic.Anthropic.messages.create` calls. Subprocess only the extractor/linter scripts that already exist as standalone Python tools at `$KIMBISEO_PROPOSE_REFERENCES_DIR/../scripts/`. Hands the final draft Markdown off to `hwpx_runner.build(...)` (Task 4).

**(Full Task 4b body relocated to Wave 2 below. See `### Wave 2 — Tools that expose Wave 1 to Claude` for ACs, verified subprocess surface, implementation outline, and risks.)**

---

#### Task 5: `services/rfp_extract.py` — RFP file/text ingestion (RENAMED from v1's `hwp_ingest.py`, restructured to NOT depend on Task 4 internals — Critic required change #11)

**Files:**
- Create: `services/rfp_extract.py`
- Create: `tests/services/test_rfp_extract.py`

**Description:** Accept a path to a downloaded `.hwp`/`.hwpx` file or a raw Korean text string. Use `hwpx_runner.text_extract(...)` (Task 4) for HWPX; subprocess `propose/scripts/extract_hwp.py` for `.hwp`. Output: `{full_text, sections: [{title, content}...], detected_fields: {deadline?, agency?, scope?, evaluation?, budget?}}`.

**Dependencies:** Task 4 (hwpx_runner) — moved from Wave 1 to **Wave 2** per Critic required change #11. v1 buried this dependency.

**Acceptance criteria:**
- [ ] Function: `extract_rfp(source: str | bytes, source_kind: Literal["hwp_path", "hwpx_path", "raw_text"]) -> dict`.
- [ ] Return: `{"full_text": str, "sections": [...], "detected_fields": {...}}`.
- [ ] `detected_fields`: Korean regex/heuristics for deadline (`마감`, `제출기한`, `YYYY-MM-DD`, `YYYY.MM.DD`, `YYYY년 MM월 DD일`), 발주기관, 사업규모/예산, 평가항목.
- [ ] When `source_kind == "raw_text"`: skips both hwpx_runner and propose's extractor; only runs heuristic field detection.
- [ ] When `source_kind == "hwpx_path"`: subprocess `hwpx_runner.text_extract(path, format="plain")` (verified script `text_extract.py`).
- [ ] When `source_kind == "hwp_path"`: subprocess `propose/scripts/extract_hwp.py` (verified script; on exit 2 returns `{"requires_manual_paste": True}`).
- [ ] Tests mock both `services.hwpx_runner.text_extract` AND `subprocess.run`; cover all three branches; cover all three Korean date formats.

**Risks / notes:** Field detection is best-effort. Agent loop is tolerant of empty fields — that's handled by `propose_pipeline.py`'s gap-filling step 4.

---

#### Task 6: Slack file event handler — RFP upload intake

(Unchanged from v1; verified to be Wave 1.)

**Files:**
- Modify: `listeners/assistant.py` (add `payload.get("files")` handling in `handle_user_message`)
- Modify: `app.py` (register `@app.event("file_shared")` and `@app.event("message", subtype="file_share")`)
- Create: `tests/listeners/test_file_intake.py`

**Acceptance criteria:** (same as v1 — already passes Critic review)

---

### Wave 2 — Tools that expose Wave 1 to Claude

> **v3 wave-membership note:** Wave 2 contains **{Task 4b, Task 5, Task 7, Task 8}**. Task 4b was relocated here from a mis-labeled Wave 1 slot (it depends on Tasks 1, 2, 4 — all Wave 1 — so it must be Wave 2). Task 5 also lives in Wave 2 (depends on Task 4); it is documented above in the v2 file ordering for narrative continuity but is logically a Wave 2 task per the dependency graph.

#### Task 4b: `services/propose_pipeline.py` — in-process implementation of `propose`'s 9-step flow (Wave 2; depends on Tasks 1, 2, 4)

**Files:**
- Create: `services/propose_pipeline.py`
- Create: `tests/services/test_propose_pipeline.py`
- Read-only reference: `$KIMBISEO_PROPOSE_REFERENCES_DIR/*.md` (extractor / outline / draft / citation prompts; default `c:\Users\Nam\tas\skill\propose\references\` on dev machine; injected via `KIMBISEO_PROPOSE_REFERENCES_DIR` env var per Task 11 runbook — **NOT hard-coded**).

**Verified subprocess surface (against `c:/Users/Nam/.claude/skills/propose/SKILL.md`):**
- `python "$PROPOSE_SCRIPTS_DIR/extract_pptx.py" <deck.pptx> <out.json>` where `PROPOSE_SCRIPTS_DIR = Path(os.environ["KIMBISEO_PROPOSE_REFERENCES_DIR"]).parent / "scripts"` (SKILL.md §step 2)
- `python "$PROPOSE_SCRIPTS_DIR/extract_hwp.py" <tender.hwp> <out.json>` (SKILL.md §step 2; falls back to manual paste on exit 2)
- `python "$PROPOSE_SCRIPTS_DIR/extract_pdf.py" <ref.pdf> <out.json>` (SKILL.md §step 2; ocr_fallback_triggered)
- `python "$PROPOSE_SCRIPTS_DIR/citation_lint.py" <proposal.md>` (SKILL.md §step 8; exit 1 → one targeted retry)
- **NOT used:** `export_docx.py` (SKILL.md MVP exports DOCX; bot routes to `hwpx_runner` instead for HWPX output per spec §Acceptance row 7).

**Dependencies:** Tasks 1, 2, 4 (web_search for external refs; slack_history for context; hwpx_runner for final compose + section-XML generation via `md_parser` / `xml_writer`)

**Acceptance criteria:**
- [ ] Public function: `compose_hwp_draft(intake: dict, *, ctx: dict) -> dict`. `intake` keys: `rfp_path` OR `rfp_text`, optional `company_deck_path`, optional `references: list[str]`, optional `extra_context`. Returns `{"hwpx_path": str, "summary_md": str, "unsourced_ratio": float, "phase_timings_ms": dict}`.
- [ ] **References dir resolution (MUST, v3 change):** at module import, read `REFERENCES_DIR = Path(os.environ.get("KIMBISEO_PROPOSE_REFERENCES_DIR", r"c:\Users\Nam\tas\skill\propose\references"))`. If RFP mode is enabled (`KIMBISEO_ENABLE_RFP_MODE=1`) AND `REFERENCES_DIR` does not exist OR is not readable, raise `RuntimeError("KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다: <path>. .env 또는 환경 변수를 확인하세요.")` — same Korean-message pattern used for `KIMBISEO_COMPANY_DECK_PATH`. **NO hard-coded absolute references-dir paths anywhere in this module.**
- [ ] **Step 1 (intake):** validates that `company_deck_path` is set when `KIMBISEO_ENABLE_RFP_MODE=1` (per Critic required change #6); raises `ProposePipelineNeedsInputError(missing_fields=["company_deck_path"])` if not.
- [ ] **Step 2 (parsers in parallel):** if `intake["rfp_path"]` is `.hwp` or `.hwpx`, subprocess `extract_hwp.py` resolved via `REFERENCES_DIR.parent / "scripts" / "extract_hwp.py"` (verified script). If `.pptx` deck path provided, subprocess `extract_pptx.py` similarly. PDFs likewise via `extract_pdf.py`. **All three run concurrently** via `concurrent.futures.ThreadPoolExecutor(max_workers=3)`. **On `extract_hwp.py` exit 2:** raise `ProposePipelineNeedsInputError(missing_fields=["rfp_paste_fallback"])` — agent then asks user via `ask_user_question`.
- [ ] **Step 3 (extract RFP structure):** read `REFERENCES_DIR / "rfp-extractor-prompt.md"`. Substitute parsed tender text + heading_candidates. `anthropic.Anthropic.messages.create(model="claude-sonnet-4-5", messages=[{"role":"user","content": <substituted prompt>}], max_tokens=2048)` (single in-process call). Parse JSON response. **If `required_sections` < 3:** fall back to canonical list in `REFERENCES_DIR / "rfp-structure-patterns.md"` AND emit `ProposePipelineNeedsInputError(missing_fields=["confirm_canonical_sections"])`. (Closes Architect SHOULD #7: empty-detection fallback.)
- [ ] **Step 4 (gap-filling):** check required fields per SKILL.md table (`pricing`, `team`, `differentiators`, `win_themes`). For any missing, raise `ProposePipelineNeedsInputError(missing_fields=[...])` — agent loop catches it and emits `ask_user_question` (one per missing field, in Korean). This is the bot's existing short-circuit at [services/agent.py:86-102](../../services/agent.py#L86-L102) — **NO second pause mechanism** (Principle 4).
- [ ] **Step 5 (capability mapping):** follow algorithm in `REFERENCES_DIR / "capability-mapping.md"`. Score deck slides vs. required sections; threshold=2; top 3 per section.
- [ ] **Step 6 (outline):** read `REFERENCES_DIR / "outline-prompt.md"`, substitute, Anthropic call. Surface outline JSON as a Korean table via the agent loop; require explicit approval via `ask_user_question`.
- [ ] **Step 7 (draft):** read `REFERENCES_DIR / "draft-prompt.md"`, substitute approved outline + inputs, Anthropic call (this is the expensive one — gated by `ctx["budget"].check("draft")`). Output: Markdown to `<output_dir>/proposal.md`.
- [ ] **Step 8 (citation lint):** subprocess `python "$PROPOSE_SCRIPTS_DIR/citation_lint.py" <proposal.md>`. If exit==1 AND `unsourced_ratio >= 0.10`, do **one** targeted retry (per SKILL.md): send Claude only the flagged paragraphs + matching evidence rows + the instruction "rewrite only these paragraphs with the required `[src: ...]` tokens; return them keyed by original line_no". Splice back. If retry still fails, surface flagged excerpts to user via Korean message.
- [ ] **Step 9 (HWPX compose, NOT DOCX):** instead of `propose/scripts/export_docx.py`, call `hwpx_runner.build(template="proposal", section_xml_path=..., output_path=...)`. **Section XML is generated from `proposal.md` via the new `hwpx_runner.md_parser(...)` public-API wrapper + `hwpx_runner.xml_writer(...)` wrapper** (both added to Task 4's verified CLI surface in v3 — Option X chosen over raw subprocess to keep the single-seam discipline). Return the `.hwpx` path.
- [ ] `ProposePipelineNeedsInputError(missing_fields: list[str])` is a typed exception, caught by the agent loop and translated into the existing `ask_user_question` short-circuit. Test: `test_missing_field_surfaces_ask_user_question`.
- [ ] All Anthropic calls in this module are mockable via the existing `@patch("anthropic.Anthropic")` test pattern. Test must NOT patch `services.propose_pipeline.compose_hwp_draft` itself (Critic required change #9).
- [ ] All subprocess calls are mockable via `@patch("subprocess.run")`.
- [ ] **References-dir startup validation testable:** `test_missing_references_dir_raises_at_import` patches `os.environ.get("KIMBISEO_PROPOSE_REFERENCES_DIR")` to a non-existent path with `KIMBISEO_ENABLE_RFP_MODE=1`, then asserts the Korean-message `RuntimeError` is raised on first `compose_hwp_draft(...)` invocation.
- [ ] **Citation linter behavior** is testable: `test_citation_lint_retry_path` runs the retry branch with a mocked exit-1 + unsourced_ratio=0.15 fixture and asserts the targeted retry message shape.
- [ ] **`ask_user_question` short-circuit inheritance:** `test_ctx_propagates_or_raises` asserts the `ProposePipelineNeedsInputError → ask_user_question` chain works through the agent loop with a scripted Anthropic mock.

**Implementation outline:**
```python
# services/propose_pipeline.py
REFERENCES_DIR = Path(os.environ.get(
    "KIMBISEO_PROPOSE_REFERENCES_DIR",
    r"c:\Users\Nam\tas\skill\propose\references",
))
PROPOSE_SCRIPTS_DIR = REFERENCES_DIR.parent / "scripts"

class ProposePipelineNeedsInputError(RuntimeError):
    def __init__(self, missing_fields: list[str]):
        super().__init__(f"propose pipeline needs: {missing_fields}")
        self.missing_fields = missing_fields

def _validate_env_or_raise():
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") != "1":
        return
    if not REFERENCES_DIR.is_dir():
        raise RuntimeError(
            f"KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다: "
            f"{REFERENCES_DIR}. .env 또는 환경 변수를 확인하세요."
        )

def compose_hwp_draft(intake, *, ctx):
    _validate_env_or_raise()
    if not os.environ.get("KIMBISEO_COMPANY_DECK_PATH"):
        raise ProposePipelineNeedsInputError(["company_deck_path"])
    ctx["budget"].start("research")
    parsed = _parsers_parallel(intake)              # step 2
    ctx["budget"].check("research")
    rfp = _extract_rfp_structure(parsed["tender"])  # step 3 (reads REFERENCES_DIR / "rfp-extractor-prompt.md")
    if len(rfp["required_sections"]) < 3:
        raise ProposePipelineNeedsInputError(["confirm_canonical_sections"])
    missing = _check_gap_fields(intake)             # step 4
    if missing:
        raise ProposePipelineNeedsInputError(missing)
    ctx["budget"].start("draft")
    outline = _generate_outline(rfp, parsed)        # step 5+6 (reads REFERENCES_DIR / "outline-prompt.md")
    ctx["budget"].check("draft")
    proposal_md = _expand_draft(outline, parsed)    # step 7 (reads REFERENCES_DIR / "draft-prompt.md")
    proposal_md, ratio = _lint_and_retry(proposal_md)  # step 8
    ctx["budget"].start("compose")
    hwpx_path = _compose_hwpx(proposal_md, ctx)     # step 9 — calls hwpx_runner.md_parser + xml_writer + build
    ctx["budget"].check("compose")
    return {"hwpx_path": str(hwpx_path), "summary_md": "...",
            "unsourced_ratio": ratio, "phase_timings_ms": {...}}
```

**Risks / notes:** This task is the largest LOC delta. Drafting from `propose`'s reference prompts ensures behavioral parity. Drift risk vs upstream `propose` documented in Consequences. **v3:** all `references/` paths now flow through `KIMBISEO_PROPOSE_REFERENCES_DIR`; absolute path is the default fallback only.

---

#### Task 7: Expose new tools in `prompts/tools.py` + update `_TOOL_DISPATCH` (REVISED — Critic required change #6 for env var gating)

**Files:**
- Modify: `prompts/tools.py` (append 6 new schemas to `NOTION_TOOLS`)
- Modify: `prompts/system_kr.py` — **structured into RFP / g2b / Notion routing modes that don't collapse** (Architect SHOULD #9)
- Modify: `services/agent.py:113-121` (`_TOOL_DISPATCH` becomes `_build_dispatch(ctx)` in Task 9)
- Modify: `tests/test_tools.py` (update from 8 to 13 names — see Tool Count Changes block in ACs)

**Description:** Register 6 new tool schemas with Korean descriptions. Wire dispatch.

**Dependencies:** Tasks 1-6 (all of Wave 1 + Task 4b)

**Acceptance criteria:**
- [ ] **Tool count changes (clean v3 statement, replaces v2's mid-paragraph recount):**
  - `NOTION_TOOLS`: **8 → 13** (adds 5 new tools: `web_search`, `slack_history_search`, `extract_rfp`, `compose_hwp_draft`, `slack_upload_file`).
  - `_TOOL_DISPATCH` (becomes `_build_dispatch(ctx)` per Task 9): **7 → 12** (same 5 additions; `ask_user_question` remains short-circuited at [services/agent.py:86-102](../../services/agent.py#L86-L102), intentionally NOT in dispatch).
  - `tests/test_tools.py`: update the expected-name set assertion from 8 to 13 names; enumerate the 5 new names explicitly in the test fixture.
- [ ] Each new schema has a Korean `description` ≥ 80 chars explaining intent + when to call.
- [ ] **`KIMBISEO_ENABLE_RFP_MODE=1` env gate (Critic required change #6):** the 5 new tools are registered in `NOTION_TOOLS` only when the env var is set. When unset, `NOTION_TOOLS` stays at 8 (legacy behavior). When set AND `KIMBISEO_COMPANY_DECK_PATH` is NOT set, agent startup logs a Korean ERROR and `agent.run()` raises `RuntimeError("KIMBISEO_COMPANY_DECK_PATH is mandatory when KIMBISEO_ENABLE_RFP_MODE=1")` on first invocation. NO silent fallback.
- [ ] `prompts/system_kr.py` is restructured into three named sub-sections that don't collapse: `## Notion 워크플로우` (legacy), `## g2b 워크플로우` (legacy), `## RFP→HWPX 워크플로우` (new, only when RFP mode enabled).
- [ ] `tests/test_tools.py::test_expected_tools_declared` updated to expect 13 names (or 8 when `KIMBISEO_ENABLE_RFP_MODE` unset — parametrize on the env var).

**Risks / notes:** Total tool count 13 is under the ~15 cognitive ceiling. The env-var gate means the legacy bot is unaffected if a user doesn't opt into RFP mode.

---

#### Task 8: Slack file upload back to thread (REVISED — adds validation gate, Critic required change #8)

**Files:**
- Create: `services/slack_upload.py`
- Create: `tests/services/test_slack_upload.py`

**Description:** Wrap `files_upload_v2` from `slack_sdk.WebClient`. **Validates the `.hwpx` output before uploading.** On validation failure, does NOT upload; raises a Korean error.

**Dependencies:** Task 4 (for `_validate_hwpx_output`)

**Acceptance criteria:**
- [ ] Function: `upload_hwpx_to_thread(channel: str, thread_ts: str, hwpx_path: str | Path, title: str | None = None) -> dict`.
- [ ] **Pre-upload validation gate** (Pre-Mortem Scenario 3): calls `services.hwpx_runner._validate_hwpx_output(path)` AND `services.hwpx_runner.validate(path)`. On failure: does NOT call `files_upload_v2`; raises `HwpxValidationError`.
- [ ] On success: returns `{"ok": bool, "file_id": str, "permalink": str}`.
- [ ] Files > 50 MB log a warning; hard limit 1 GB (Slack).
- [ ] On `SlackApiError`: raises `RuntimeError` with the response error code.
- [ ] Tests:
  - `test_uploads_valid_hwpx` — mock `WebClient.files_upload_v2`, mock validation, assert upload was called.
  - `test_rejects_corrupt_hwpx` — fixture is 256 zero bytes; assert `HwpxValidationError` raised; assert `files_upload_v2` NEVER called.
  - `test_rejects_wrong_magic_bytes` — fixture has correct size but wrong first 4 bytes.

**Risks / notes:** Bot needs `files:write` scope (document in runbook). The validation gate closes Architect SHOULD #8.

---

### Wave 3 — End-to-end orchestration glue

#### Task 9: Per-call `ctx` propagation through the agent loop (REVISED — Critic required change #7, raising stub instead of backward-compat shim)

**Files:**
- Modify: `services/agent.py:46-110` (extend `run()` signature; replace `_TOOL_DISPATCH` with `_build_dispatch(ctx)`)
- Modify: `app.py:64` (pass `channel_id=event.get("channel")`)
- Modify: `listeners/assistant.py:38` (pass `channel_id=context.get("channel_id")`)
- Modify: `tests/services/test_agent_basic.py`, `tests/services/test_agent_loop.py` (update call sites; all 6 existing test files that touch `_TOOL_DISPATCH` updated explicitly)

**Description:** Thread `channel_id` + `RunBudget` through the agent loop via a per-call `ctx` dict. `_TOOL_DISPATCH` becomes a closure builder. **No backward-compat shim** — calling a context-dependent tool without proper `ctx` raises `RuntimeError`, NOT a silent None.

**Dependencies:** Tasks 3 (run_budget), 7 (new tools registered), 8 (slack_upload needs channel_id)

**Acceptance criteria:**
- [ ] `services.agent.run(user_text: str, thread_ts: str, channel_id: str | None = None) -> str`. Backward-compat at call signature level: `channel_id` defaults to None.
- [ ] Inside `run`, construct `ctx = {"thread_ts": thread_ts, "channel_id": channel_id, "budget": RunBudget()}`. Build dispatch via `_build_dispatch(ctx)`.
- [ ] `_build_dispatch(ctx) -> dict[str, Callable]` returns the dispatch dict; tool handlers close over `ctx`.
- [ ] **Raising stub (Critic required change #7):** the module-level `_TOOL_DISPATCH` from v1 is REMOVED. Any test that imports it gets `AttributeError`. A new module-level helper `_raising_stub(name)` returns a callable that raises `RuntimeError(f"channel_id not threaded through ctx; use _build_dispatch(ctx) instead")`. The 6 affected test files (enumerated below) are updated to use `_build_dispatch({...})` explicitly:
  - `tests/services/test_agent_basic.py`
  - `tests/services/test_agent_loop.py`
  - `tests/services/test_agent_short_circuit.py`
  - `tests/services/test_agent_tool_errors.py`
  - `tests/test_tools.py`
  - `tests/integration/test_rfp_to_hwp_e2e.py` (new, Task 10)
- [ ] `app.py:64` and `listeners/assistant.py:38` pass `channel_id` explicitly. App-mention handler: `agent_run(user_text=text, thread_ts=thread_ts, channel_id=event.get("channel"))`. Assistant handler: **`agent_run(user_text=user_text, thread_ts=thread_ts, channel_id=payload.get("channel") or context.get("channel_id"))`** — note the **reversed lookup order from v2** (MUST-3 v3 fix): Slack Bolt's `context` in `assistant_thread_started` / `user_message` events does NOT reliably carry `channel_id`; the channel is on the event `payload`. v2 had this backwards and would have fallen through to `None` on every assistant invocation, triggering the raising stub. A one-line code comment must accompany this line in `listeners/assistant.py`: `# payload is primary; Bolt's assistant `context` lacks channel_id on these events.`
- [ ] Existing tests (the ones that don't touch new tools) all still pass with `channel_id=None`.

**Implementation outline:**
```python
# services/agent.py
def run(user_text, thread_ts, channel_id=None):
    ctx = {"thread_ts": thread_ts, "channel_id": channel_id, "budget": RunBudget()}
    dispatch = _build_dispatch(ctx)
    # ... rest unchanged

def _build_dispatch(ctx):
    if ctx.get("channel_id") is None:
        slack_upload_handler = lambda inp: _raising_stub("slack_upload_file")()
    else:
        slack_upload_handler = lambda inp: slack_upload.upload_hwpx_to_thread(
            channel=ctx["channel_id"], thread_ts=ctx["thread_ts"], **inp)
    return {
        "notion_search":                 lambda inp: notion.search(**inp),
        # ... existing 7 ...
        "web_search":                    lambda inp: web_search.web_search(**inp),
        "slack_history_search":          lambda inp: slack_history.search_thread_history(**inp),
        "extract_rfp":                   lambda inp: rfp_extract.extract_rfp(**inp),
        "compose_hwp_draft":             lambda inp: propose_pipeline.compose_hwp_draft(intake=inp, ctx=ctx),
        "slack_upload_file":             slack_upload_handler,
    }
```

**Risks / notes:** v1's "backward-compat shim with `ctx={}`" idea is rejected — it would have silently propagated `channel_id=None` into `slack_upload`, which fails opaquely inside `WebClient`. Raising-stub semantics surface the bug at the first tool call, not the Slack call.

---

#### Task 10: End-to-end integration test — text RFP → `.hwpx` draft (REVISED — Critic required change #9, mock only at API boundaries)

**Files:**
- Create: `tests/integration/__init__.py`
- Create: `tests/integration/test_rfp_to_hwp_e2e.py`
- Create: `tests/integration/fixtures/sample_rfp.txt` — fixture content specified concretely below

**Description:** Mock only at `anthropic.Anthropic` and `subprocess.run` boundaries. **Do NOT patch `services.propose_pipeline.compose_hwp_draft`** — exercise it for real (Critic required change #9).

**Dependencies:** Tasks 1-9

**`sample_rfp.txt` fixture content (≥3 named sections, 1 deadline marker, 1 budget marker — Critic required change #9):**
```
[과업명] EMS 기반 스마트 빌딩 에너지 관리 플랫폼 구축

1. 사업 개요
   본 사업은 BEMS/FEMS 통합 관리 플랫폼을 구축하여 ...

2. 추진 배경
   에너지 효율 향상 및 탄소 중립 달성을 위해 ...

3. 추진 방안
   클라우드 기반 데이터 수집 + AI 분석 모듈 ...

4. 평가 항목
   기술 평가 70점 / 가격 평가 30점

5. 제출 기한
   2026년 6월 30일 17:00까지

6. 사업 예산
   금액: 350,000,000원 (VAT 포함)
```

**Expected tool call order (concrete, NOT "any reasonable order"):**

1. `extract_rfp({source_kind: "raw_text", source: <fixture>})` — agent reads the RFP.
2. `web_search({query: "스마트 빌딩 EMS 사업 사례", max_results: 5})` — agent gathers external context.
3. `notion_query_database({data_source_id: <env>, filter: ...})` — agent gathers internal KB context (mocked to return 2 fake competitor records).
4. `slack_history_search({query: "EMS 제안서", days_back: 90})` — agent gathers past thread context.
5. `compose_hwp_draft({intake: {...}})` — agent kicks off `propose_pipeline.compose_hwp_draft` (NOT patched). The pipeline calls `anthropic.Anthropic.messages.create` 3 times (extractor, outliner, drafter) — these are all mocked with scripted JSON/Markdown returns. Then it calls `subprocess.run` 4 times: (a) `extract_pptx.py`, (b) `extract_pdf.py`, (c) `citation_lint.py` (mocked to return exit=0 unsourced_ratio=0.05), (d) `hwpx_runner.build`'s `build_hwpx.py` (mocked to return exit=0 + write a fake valid `.hwpx` to the output path — fixture `tests/integration/fixtures/valid_minimal.hwpx`).
6. `slack_upload_file({hwpx_path: <output>, title: "RFP 제안서 초안"})` — agent uploads.
7. Final assistant text turn — bot reports completion.

**Acceptance criteria:**
- [ ] One test `test_full_pipeline_text_rfp` simulates the 7-step flow above; all external boundaries mocked at `anthropic.Anthropic` and `subprocess.run` only; `services.propose_pipeline.compose_hwp_draft` is NOT patched.
- [ ] Test runs in < 5 seconds (relaxed from v1's < 2 s — `propose_pipeline` is now real code).
- [ ] Test asserts the tool call order matches the 7-step expected order above (use a `side_effect` list on the Anthropic mock to script the sequence).
- [ ] `RunBudget` enforcement is asserted: test asserts `ctx["budget"].elapsed_total_s()` is < 30*60 in the happy path; a separate test (`test_full_pipeline_budget_exceeded`) injects a sleep into the mocked drafter to trigger `BudgetExceededError` in the `draft` phase and asserts the fallback Korean message is posted.
- [ ] `test_corrupt_hwpx_blocks_slack_upload` (Pre-Mortem Scenario 3): fixture path points to `tests/integration/fixtures/corrupt_hwpx.bin` (256 zero bytes); asserts `HwpxValidationError` raised AND `WebClient.files_upload_v2` never called.

**Risks / notes:** This is now a true integration test, not a tautological mock chain (Critic required change #9 closed).

---

#### Task 11: System prompt + smoke runbook (REVISED — mandatory env vars, no silent fallback per Critic required change #6)

**Files:**
- Modify: `prompts/system_kr.py` (add `## RFP→HWPX 워크플로우` section per Task 7)
- Create: `docs/rfp_hwp_runbook.md` (manual verification steps for the user)

**Acceptance criteria:**
- [ ] System prompt has a clearly bounded `## RFP→HWPX 워크플로우` section with:
  - When to trigger (heuristic: 제안서/RFP/입찰/공고 + `.hwp`/`.hwpx` upload OR long Korean text with deadline markers).
  - "Ask 2-3 clarifying questions first" rule.
  - Source-routing heuristic (internal: notion_*, slack_history_search; external: web_search, g2b_search_bids).
  - The 9-step pipeline outline (mirrors `propose/SKILL.md`'s flow but routed through the bot's tools).
- [ ] Runbook documents:
  - **Mandatory env vars when `KIMBISEO_ENABLE_RFP_MODE=1`:**
    - `KIMBISEO_COMPANY_DECK_PATH` — path to company PPTX deck.
    - `HWPX_CORE_SKILL_DIR` — path to hwpx-core skill dir (defaults to `c:/Users/Nam/.claude/skills/hwpx-core/`).
    - **`KIMBISEO_PROPOSE_REFERENCES_DIR`** (v3 addition per MUST-2) — path to the `propose` skill's `references/` directory containing `rfp-extractor-prompt.md`, `outline-prompt.md`, `draft-prompt.md`, `capability-mapping.md`, `rfp-structure-patterns.md`. Default on the dev machine: `c:\Users\Nam\tas\skill\propose\references\`. The sibling `scripts/` directory (containing `extract_pptx.py`, `extract_hwp.py`, `extract_pdf.py`, `citation_lint.py`) is resolved as `<KIMBISEO_PROPOSE_REFERENCES_DIR>/../scripts/`. **Startup validation:** if RFP mode is enabled and this path does not exist or is not readable, the bot raises `RuntimeError("KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다: <path>. .env 또는 환경 변수를 확인하세요.")` on first `compose_hwp_draft(...)` invocation — same pattern as `KIMBISEO_COMPANY_DECK_PATH`.
    - `KIMBISEO_DRAFTS_PARENT_PAGE_ID` — Notion parent page for draft records (optional even in RFP mode; if unset, Task 12 write-back is skipped with a Korean log warning).
  - **Optional env vars:** `EXA_API_KEY` (Exa fallback for web_search).
  - **No silent-fallback section** (v1 had one; removed per Critic required change #6): the bot refuses to start RFP mode if mandatory env vars are unset. Documented explicitly: *"`KIMBISEO_COMPANY_DECK_PATH`가 설정되지 않은 상태에서 `KIMBISEO_ENABLE_RFP_MODE=1`을 설정하면 봇은 첫 호출에서 즉시 에러를 발생시킵니다. 회사 자료 없이 진행하려면 RFP 모드를 끄거나, 빈 PPTX 파일이라도 경로를 지정하세요."*
  - **Required Slack scopes:** `channels:history`, `groups:history`, `im:history` (Task 2), `files:read` (Task 6), `files:write` (Task 8).
  - **3-step manual verification:** (1) DM with `.hwpx` attachment, (2) observe HWPX delivery in thread, (3) open in 한컴오피스.
- [ ] `tests/test_tools.py::test_system_prompt_has_rfp_section` parses the system prompt and asserts the section header `## RFP→HWPX 워크플로우` exists when `KIMBISEO_ENABLE_RFP_MODE=1`.

**Dependencies:** Tasks 1-10

---

#### Task 12: Notion KB write-back after draft delivery (UNCHANGED from v1)

**Files:** (same as v1)

**Acceptance criteria:** (same as v1 — `KIMBISEO_DRAFTS_PARENT_PAGE_ID` remains optional per spec §Non-Goals row 3; if unset, skip with a Korean log warning. This is distinct from `KIMBISEO_COMPANY_DECK_PATH` which is mandatory in RFP mode.)

---

## Test Strategy

### Unit tests

Every new module ships with a parallel `tests/services/test_*.py` (or `tests/listeners/test_*.py`) that:
- Mocks ONLY external boundaries: `@patch("anthropic.Anthropic")`, `@patch("slack_sdk.WebClient")`, `@patch("subprocess.run")`.
- Does NOT patch internal pipeline functions like `services.propose_pipeline.compose_hwp_draft` (Critic required change #9).
- Asserts the right method was called with the right argv/payload shape.
- Exercises happy-path + at least one error-path branch per public function.
- Follows the existing `tests/conftest.py` env-var defaults.

Coverage target: every public function in the 6+ new service modules has ≥ 1 happy test + ≥ 1 error test.

### Integration tests

`tests/integration/test_rfp_to_hwp_e2e.py` (Task 10) — three named scenarios:
1. `test_full_pipeline_text_rfp` — happy path; asserts 7-step tool call order.
2. `test_full_pipeline_budget_exceeded` — `RunBudget` fallback path.
3. `test_corrupt_hwpx_blocks_slack_upload` — Pre-Mortem Scenario 3.

### Real-CLI smoke test (NEW per Critic required change #10)

`tests/services/test_hwpx_runner_smoke.py::test_real_build_hwpx_smoke_skipped_if_skill_missing`:
- Uses `pytest.importorskip`-equivalent: `if not (Path(os.environ.get("HWPX_CORE_SKILL_DIR", "")) / "scripts" / "build_hwpx.py").exists(): pytest.skip(...)`.
- When the skill IS installed: runs `python "$SKILL_DIR/scripts/build_hwpx.py" --template base --output <tmpdir>/smoke.hwpx`. Asserts the file exists, is > 4 KB, has ZIP magic, has `mimetype=application/hwp+zip` as the first entry, and `validate.py` exits 0.
- CI: this test is **expected to skip** unless `HWPX_CORE_SKILL_DIR` is set in CI env. The skip is documented in the test docstring.

### Observability tests for `RunBudget` enforcement (deliberate-mode expanded test plan)

`tests/services/test_run_budget.py`:
- `test_budget_check_passes_when_under_cap`
- `test_budget_check_raises_when_over_cap`
- `test_budget_phase_isolation` (research cap doesn't affect draft cap)
- `test_budget_elapsed_total_aggregates_phases`

`tests/integration/test_rfp_to_hwp_e2e.py::test_full_pipeline_budget_exceeded`:
- Injects `time.sleep(20*60)` into the mocked drafter Anthropic call.
- Asserts `BudgetExceededError(phase="draft")` is raised inside `propose_pipeline`.
- Asserts the Korean fallback message is `say()`'d via the Slack mock.
- Asserts `hwpx_runner.build` is still called (with `evidence=[]`).
- Asserts `slack_upload_file` is still called with the (smaller) draft.

### Live verification (manual, via runbook)

(See Task 11 runbook — unchanged in structure from v1, except the env-var section now enforces mandatory vs. optional cleanly.)

---

## Risk Register

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| 1 | `hwpx-core` script CLI flags drift (e.g., `--header` rename, `$SKILL_DIR` resolution failure) | Low (was Med in v1) | High | **Verified absent — v1's `claude --skill` path doesn't exist; v2 pivoted to `hwpx-core/scripts/*.py` which DO exist (verified at `c:/Users/Nam/.claude/skills/hwpx-core/scripts/`).** Real-CLI smoke test in CI when `HWPX_CORE_SKILL_DIR` set. `hwpx_runner.py` is a single-file seam; argv drift = single-file patch. |
| 2 | `propose_pipeline` drafter step exceeds 15-min budget | Med | High | `RunBudget.check("draft")` raises `BudgetExceededError` → documented `compose_phase` fallback (skip capability mapping + outline approval; draft with `evidence=[]`; Korean status message). |
| 3 | Anthropic `web_search` tool naming changes between session and deploy | Low | Med | Step-0 context7 verification before implementation (Task 1 AC). Day-one Exa SDK fallback (Architect SHOULD #10 closed). |
| 4 | `extract_hwp.py` chokes on non-standard `.hwp` v5 files | Med | Med | `propose/scripts/extract_hwp.py` returns exit 2; pipeline raises `ProposePipelineNeedsInputError(["rfp_paste_fallback"])`; agent asks user to paste. `KIMBISEO_COMPANY_DECK_PATH` is **mandatory** when `KIMBISEO_ENABLE_RFP_MODE=1` — no silent fallback (v1's silent-fallback branch removed per Critic required change #6). |
| 5 | Slack file upload size limit (1 GB hard, 50 MB soft warning) | Low | Low | `slack_upload.py` warns above 50 MB. |
| 6 | Per-data-source ACL asymmetry — `data_sources.query` silently missing data | Med | Med | Covered by schema-agnostic refactor (commit `6b5345e`); `notion_query_database` error path surfaces a Korean hint. |
| 7 | Tool handlers receive bad `ctx` (channel_id=None for slack_upload) | Med (was Med in v1, mitigation strategy changed) | Med (was Low; raised because raising stub surfaces it earlier) | **Raising stub (Critic required change #7) — `_build_dispatch(ctx)` raises `RuntimeError("channel_id not threaded through ctx")` at the first tool call, not silently inside Slack SDK.** All 6 affected tests updated explicitly. |
| 8 | Cold-start of `hwpx-core` subprocess accumulates if called multiple times | Low | Med | `compose_hwp_draft` invoked at most once per RFP per system_prompt; agent `MAX_ITERATIONS=8` is a natural cap. |
| 9 | Slack `channels:history` scope addition requires reinstall | Low | Low | Coordinate in one deploy; document in runbook. |
| 10 | Korean web_search results low-quality / English-skewed | Med | Med | Always pass `locale="ko-KR"`; agent can substitute internal sources. |
| 11 | **Anthropic API token budget — Option C makes 3-5 more API calls per RFP** (NEW per Critic required change #12) | Med | Med | Per-RFP cost increase ~$0.10-$0.30 at `claude-sonnet-4-5` pricing (extractor + outliner + drafter + 1 lint retry). Documented in Consequences. Bot logs token usage per phase via the existing `_log.info(f"  iter={iteration} anthropic={anthropic_ms:.0f}ms ...")` line; the runbook adds a "monthly cost ceiling check" item. If usage spikes, the `compose_hwp_draft` tool can be temporarily disabled by setting `KIMBISEO_ENABLE_RFP_MODE=0`. |

---

## Critic Required-Changes Crosswalk (for re-review traceability)

| # | Critic required change | v2 location |
|---|---|---|
| 1 | Replace Option A with Option C in RALPLAN-DR; re-derive | §RALPLAN-DR / Viable Options / Recommended Option |
| 2 | ADR Alternatives: add Option C as chosen; reframe Non-Goals row 6 distinction | §ADR / Alternatives considered |
| 3 | Task 4 → `hwpx_runner.py`, scope to `hwpx-core` only, verify against real CLI | Task 4 (verified subprocess surface section) |
| 4 | NEW Task 4b `propose_pipeline.py` — in-process 9-step flow | Task 4b |
| 5 | `RunBudget` as 4th driver with concrete code artifact + fallback | §Decision Drivers / Task 3 |
| 6 | `KIMBISEO_COMPANY_DECK_PATH` mandatory in RFP mode; remove silent fallback | Task 7 (env gate) / Task 11 (runbook) / Risk #4 |
| 7 | Replace `_TOOL_DISPATCH` shim with raising stub; update 6 tests | Task 9 (raising stub list of 6 affected tests) |
| 8 | `.hwpx` output validation gate before upload | Task 4 (`_validate_hwpx_output`) / Task 8 (gate before upload) |
| 9 | Task 10 — mock only at API boundaries; specify fixture; expected tool call order | Task 10 (fixture content + 7-step expected order) |
| 10 | Real-CLI smoke test for `hwpx-core` | §Test Strategy / `test_hwpx_runner_smoke.py` |
| 11 | Wave ordering — Task 3 (now Task 5 `rfp_extract`) to Wave 2; promote Task 4b to Wave 1 | Task 5 moved to Wave 2; Task 4b is Wave 1 |
| 12 | Rewrite Risk #1; add Risk #11 (Anthropic API budget) | Risk Register |
| 13 | Task 1 — remove hardcoded `web_search_20250305`; verify at runtime | Task 1 AC step 0 |
| 14 | Pre-Mortem (3 scenarios) + pre-mortem-derived test cases | §Pre-Mortem |

---

This plan is ready for Architect re-review (iteration 3).
