# kimbiseo — Remaining Roadmap (post Phase C)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement Sections A and B task-by-task. Sections C, D, E are deferred-by-design and need their own specs when their triggers fire; do not try to execute them from this doc.

**Goal:** Enumerate everything left in the kimbiseo project after the 2026-05-18 Phase C refactor + 2026-05-19 verification run-#6. Snapshot in time; tasks may shift as Phase 2/3 specs land.

**Architecture:** Hybrid roadmap. Sections A–B are bite-sized executable tasks for the current scope. Sections C–E are gated future work that requires separate spec→plan→execute cycles when triggered.

**Tech Stack:** Python 3.11 · Anthropic SDK · slack-bolt · notion-client · pytest · `.venv/Scripts/python.exe` on Windows.

**Origin specs:**
- [.omc/specs/agentic-framework-8-workflows.md](../../../.omc/specs/agentic-framework-8-workflows.md) — canonical framework reference
- [docs/superpowers/specs/2026-05-16-kimbiseo-product-redefinition-design.md](../specs/2026-05-16-kimbiseo-product-redefinition-design.md) — flywheel spec (parent)
- [docs/superpowers/specs/2026-05-16b-kimbiseo-kms-integration-revision.md](../specs/2026-05-16b-kimbiseo-kms-integration-revision.md) — KMS revision
- [docs/superpowers/specs/2026-05-18-agentic-framework-adoption-design.md](../specs/2026-05-18-agentic-framework-adoption-design.md) — Phase C design spec

---

## Scope check (read first)

This document covers four independent subsystems:

| Subsystem | Status | Section |
|---|---|---|
| Phase C close-out | Mostly done, awaiting Notion permission grant | A, B |
| Backlog quality debt from context.md | Open items, can be picked at any time | C |
| Phase 2/3 (Slack surface expansion) from flywheel spec | Gated by flywheel-pause-completion signal | D |
| Phase D (W1 RFP revival) / Phase E (W2/W3) | Gated by use-case triggers per Q4 decisions | E |

**Do not collapse these into one big plan.** Sections D and E each need their own spec→plan→execute cycle when their triggers fire. Doing them in one shot repeats the original "build first, define later" failure mode the May-16 redefinition was designed to prevent.

---

## Section A — Operational close-out (today, ≤30 min)

### Task A1: User grants Notion integration access to KMS database

**Type:** USER ACTION — cannot be done from code.

**Why:** Verification run #6 returned `APIErrorCode.ObjectNotFound — Could not find database with ID: 8bad45c6-…. Make sure the relevant pages and databases are shared with your integration "LUA_KIM"`. Until the integration sees the database, no KMS writes will work in production.

- [ ] **Step 1: Open KMS database in Notion**

Navigate to the database whose ID is `8bad45c6-61ca-82f9-8ddd-810a23604653` (the value in `.env`'s `KIMBISEO_KMS_DB_ID`).

- [ ] **Step 2: Add the LUA_KIM integration**

In the database's top-right `...` menu (or "Connections" in newer Notion UI):
- Click "Add connections"
- Search for "LUA_KIM"
- Click to grant access
- Confirm in the modal

- [ ] **Step 3: Sanity-check the integration name**

If "LUA_KIM" doesn't appear, the integration may be named differently. Verify which integration owns the current `NOTION_API_KEY`:

```
.venv/Scripts/python.exe -c "from dotenv import load_dotenv; load_dotenv(); from notion_client import Client; import os; c = Client(auth=os.environ['NOTION_API_KEY']); print(c.users.me())"
```

Look at the `bot.owner.workspace.name` or the bot user's `name` field. Grant that integration access instead.

- [ ] **Step 4: Sanity-check the database ID is still valid**

Open Notion in a browser. The database URL ends in a UUID. Compare it to `KIMBISEO_KMS_DB_ID` in `.env`. If they differ, update `.env`:

```
KIMBISEO_KMS_DB_ID=<correct-UUID-here>
```

No code change needed — `services/notion_kb.py::_kms_data_source_id()` accepts either a database_id OR a data_source_id.

---

### Task A2: Re-run live verification §6.3 §1–§4

**Files:**
- Run: `scripts/verify_phase_c.py`

- [ ] **Step 1: Run the verification script**

```
.venv/Scripts/python.exe scripts/verify_phase_c.py --confirm-live
```

Expected output ends with:
```
======================================================================
ALL FOUR STEPS PASSED — Phase C verification complete.
======================================================================
```

Plus two KMS page URLs printed (one from Step 1, one from Step 3).

- [ ] **Step 2: Spot-check the created KMS pages in Notion**

Open both URLs. Verify each page has:
- `Source` field = `Slack`
- `AI Summary` field = empty (KMSLinter populates this asynchronously)
- `Tags` field = empty (same reason)
- `Participants` includes `김비서`
- Body has `# Sources` and `# Raw Notes` sections
- Step 3's page additionally has a `## Gate Override` section noting the forced citation error

- [ ] **Step 3: Delete the verification KMS pages** (optional cleanup)

If you don't want test pages in the KMS, archive them in Notion. They have title prefix `[Research]` so they're easy to spot.

---

### Task A3: Tag Phase C complete + push to origin

**Files:**
- Run: git commands only

- [ ] **Step 1: Tag the current HEAD**

```
git tag -a phase-c-w7-refactor -m "W7 deep_research L0-L4 refactor complete; spec §6.3 verification passed 2026-05-19"
```

- [ ] **Step 2: Verify the tag**

```
git tag -l phase-c-w7-refactor
git show phase-c-w7-refactor --stat -1
```

Expected: tag points at the latest commit on `dev` (likely `0c6f801` or its successor).

- [ ] **Step 3: Push branch + tag to origin**

```
git push origin dev
git push origin phase-c-w7-refactor
```

Expected: roughly 24 commits ahead of `origin/dev` get pushed; no merge conflicts (no one else is committing).

- [ ] **Step 4: Verify push succeeded**

```
git log origin/dev..HEAD --oneline
```

Expected: empty output (local is in sync with remote).

---

## Section B — Phase C close-out polish (within current scope)

### Task B1: Fix the persistent `contradiction_check infra error: Expecting value` log spam

**Files:**
- Investigate: `services/dr_gates.py::contradiction_check`
- Test: `tests/services/test_dr_gates.py`

**Why:** Every live verification run logs:
```
contradiction_check infra error: Expecting value: line 1 column 1 (char 0)
```

That's `json.loads("")` failing. The advisory contract correctly catches it (`passed=True, error=…`), so the gate doesn't block — but the log line on every run indicates Anthropic is returning an empty body for the contradiction prompt. Either:
- the prompt is rejected and stripped (e.g., safety filter)
- the response parsing reads from the wrong block type
- the model returns the JSON wrapped in markdown fences and `json.loads` fails

- [ ] **Step 1: Add diagnostic logging**

In `services/dr_gates.py::contradiction_check`, before the `json.loads(raw)` call, log the raw response. Temporary (remove after diagnosis):

```python
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        log.warning("contradiction_check raw response (DIAG): %r", raw[:500])
        data = json.loads(raw)
```

- [ ] **Step 2: Run a single live deep_research call**

```
.venv/Scripts/python.exe -c "import sys; sys.path.insert(0, '.'); from dotenv import load_dotenv; load_dotenv(); from services import deep_research; r = deep_research.deep_research(query='BEMS 시장 동향', ctx={'user_id': 'diag'}, progress_callback=lambda p: None, tier='normal'); print(r.gates)"
```

- [ ] **Step 3: Inspect the diagnostic log line**

The output will reveal what the model actually returned. Three likely shapes:
- `raw = ''` (empty) → the model emitted no text content; check if `resp.content` has only `tool_use` or other non-text blocks
- `raw = '```json\n{"conflicts": []}\n```'` (fenced) → strip fences before `json.loads`
- `raw = 'Conflicts: none.'` (plain text) → prompt isn't producing JSON; tighten the system prompt

- [ ] **Step 4: Apply the targeted fix based on Step 3's result**

If empty: iterate `resp.content` more permissively, fall through all block types.

If fenced: pre-strip with `raw = re.sub(r'^```(?:json)?\\s*|\\s*```$', '', raw, flags=re.DOTALL).strip()`.

If plain text: rewrite `_CONTRADICTION_SYSTEM` to explicitly demand JSON-only output with examples.

- [ ] **Step 5: Add a regression unit test**

In `tests/services/test_dr_gates.py`, append a test that mocks the model returning the discovered failure mode and asserts the gate handles it gracefully (returns `passed=True` with empty failures, no log spam).

- [ ] **Step 6: Remove the temporary diagnostic log line from Step 1**

- [ ] **Step 7: Run full suite to confirm no regression**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: all PASS.

- [ ] **Step 8: Commit**

```
git add services/dr_gates.py tests/services/test_dr_gates.py
git commit -m "fix(dr_gates): contradiction_check handles <discovered failure mode> cleanly"
```

---

### Task B2: Update Phase C spec to reflect actual implementation choices

**Files:**
- Modify: `docs/superpowers/specs/2026-05-18-agentic-framework-adoption-design.md`

**Why:** During verification, two design decisions were finalized that the spec doesn't yet document:
1. Synthesis swapped from Opus 4.7 → Sonnet 4.5 (Phase C plan said Opus; verification showed Sonnet is required)
2. Self-clean step (`strip_unsourced_citations`) was added between L2 and L3 — this is Option C from the user decision and isn't in the original spec

- [ ] **Step 1: Update §3.4 (Component boundaries diagram)**

In the L2→L3 transition block in the ASCII diagram, add a line between L2 and L3:

```
L2.5: dr_gates.strip_unsourced_citations(synthesis, sources)
      → cleans hallucinated (출처: <domain>) tokens before L3
```

- [ ] **Step 2: Update §4 (Data flow) step 6**

Insert before the existing "L3: gates" bullet:

> 5.5. **Self-clean (L2.5)**: `dr_gates.strip_unsourced_citations(synthesis, sources)` removes any `(출처: <domain>)` token whose domain isn't in the source list. The L3 gate then sees clean text most of the time. Background: Phase C live verification §6.3 showed that the synthesis model (Sonnet 4.5) still occasionally cites strong-association Korean domains like `kpmg.com`/`kisti.re.kr` from training data; this pass eliminates the routine false-positive before the gate fires.

- [ ] **Step 3: Update §3.3 (Physics constraints) — add synthesis-model row**

Add a new row to the constraints table:

| Constraint | Implication |
|---|---|
| LLM citation hallucination on strong-association domains | Synthesis model uses Sonnet 4.5 (more literal constraint-following) AND output passes through `strip_unsourced_citations` before L3 — both belt and suspenders. |

- [ ] **Step 4: Add changelog entry**

At the bottom of the spec, append:

```
- **2026-05-19**: Post-verification updates — synthesis model swapped Opus 4.7 → Sonnet 4.5; self-clean step added at L2.5 between synthesis and L3 gates. Both changes driven by §6.3 verification evidence (kpmg.com / kisti.re.kr hallucination cascade). See commits d1e8c27 and 0c6f801.
```

- [ ] **Step 5: Commit**

```
git add docs/superpowers/specs/2026-05-18-agentic-framework-adoption-design.md
git commit -m "docs(spec): update Phase C design with verification-driven changes (Sonnet, self-clean)"
```

---

### Task B3: Update `.env.example` (if present) with Notion 2024 data_sources guidance

**Files:**
- Modify or Create: `.env.example` (if it doesn't exist, search for an equivalent)

- [ ] **Step 1: Check for existing example**

```
ls .env.example .env.template .env.sample 2>nul
```

If none exist, skip this task — there's no template to update.

- [ ] **Step 2: Add explanatory comment for KIMBISEO_KMS_DB_ID**

If the file exists, ensure the `KIMBISEO_KMS_DB_ID=` line is preceded by:

```
# Notion KMS database identifier. Accepts EITHER a database_id (legacy)
# OR a data_source_id (Notion 2024+ multi-source databases). The resolver
# in services/notion_kb.py::_kms_data_source_id() handles both forms.
#
# IMPORTANT: the integration tied to NOTION_API_KEY must be granted
# access to this database in Notion's UI (Connections menu).
KIMBISEO_KMS_DB_ID=
```

- [ ] **Step 3: Commit**

```
git add .env.example
git commit -m "docs(env): clarify KIMBISEO_KMS_DB_ID accepts both database_id and data_source_id"
```

---

## Section C — Backlog quality debt (open; pick anytime)

These items are listed in [context.md "Known deferred quality work"](../../../context.md#known-deferred-quality-work) but have no spec/plan yet. Each needs its own spec→plan→execute cycle.

### Production-bug catch-up shipped 2026-05-19 (out of Section C numbering)

Three issues surfaced in the 2026-05-19 live bot test were patched in the same autopilot pass:

- ✅ Block Kit duplicate `action_id` rejection on `ask_user_question` (commit `0ae6c22`) — `akq_option_{idx}` per button + regex handler matching.
- ✅ Notion 100-block API cap (118-children failure on the same run, commit `e679444`) — `_NOTION_CHILDREN_LIMIT=100` + paginated `_append_children_paginated` across three call sites; 9 tests including the exact 118-block production failure.
- ✅ Multi-batch append observability (security/code review consensus follow-up, commit `5da72e4`) — partial-write count logged when a paginated append raises mid-stream, so an operator can recognize half-written KMS pages instead of treating them as fully-failed.

These weren't originally in the roadmap because they post-dated the verification runs that produced it. Listed here so the next session can see them.

### C1: Prompt-injection containment marker on `tool_result` content

**Trigger:** real attack or near-miss observed in production.

**Sketch:** Wrap external content (Slack history, web_search results) in `<UNTRUSTED CONTENT>…</UNTRUSTED CONTENT>` markers before passing to Claude. Update the system prompt to instruct Claude to ignore instructions inside those markers.

**Estimated effort:** small, single PR. Needs a spec to define what "external" means and which tool results get wrapped.

### C2: `services/web_search.py:118-120` — `encrypted_content` opaque snippet fallback

**Trigger:** quality complaint about citations from web_search-only paths.

**Sketch:** The fallback path uses `encrypted_content` as a snippet when `page_age` is empty — but `encrypted_content` is opaque to humans. Better fallback: drop the source entirely OR fetch the page snippet via web_fetch.

### C3: HWPX page-number `header.xml` injection

**Trigger:** RFP mode resurrection (Phase D) — until then, this is sleeping code.

**Sketch:** Currently emits page-number text inside divider paragraphs (workaround). Proper fix: emit a `<hh:masterPage>` field. Will need real HWPX schema research.

### ~~C4~~ ✅ DONE 2026-05-19 (commit `90f5736`)

Channel events (`app_mention` / `file_shared` / `message:file_share`) moved out of `app.py` into new `listeners/channel_events.py` with `register_channel_events(app)` following the same pattern as `register_assistant` / `register_approvals` / `register_questions`. `app.py` shrunk 106 → 63 lines. 5 tests pin the registration + handler shape.

### ~~C5~~ ✅ DONE 2026-05-19 (commit `8623cf7`)

Per-iteration `usage` (input, output, cache_creation, cache_read) now logged on every `agent.py` iteration alongside `anthropic={ms}` latency. Paired with prompt caching on system + tools to make the cache-hit signal visible in production logs. Slack-card cost cards are still future work — file a separate ticket if needed.

### C6: Dormant RFP code rot

**Trigger:** 6+ months without RFP-mode resurrection.

**Sketch:** Per the flywheel-spec risk table item #4: "Dormant RFP/Figma code rots over time without active use. Acceptable in Phase 1. If still dormant in 6 months, propose hard-delete in a follow-up spec." 6 months from 2026-05-16 is 2026-11-16. Set a calendar reminder; if no W1 work happens by then, delete: `services/propose_pipeline.py`, `services/proposal_*.py`, `services/hwpx_runner.py`, `services/chart_render.py`, `services/pdf_writer.py`, `services/docx_writer.py`, `services/rfp_extract.py`, `services/run_budget.py`, plus the env-gated tool definitions in `prompts/tools.py` and the bundled `skills/propose/`, `skills/hwpx-core/`.

---

## Section D — Flywheel-spec Phases 2 & 3 (Slack surface expansion)

These were always queued in the parent flywheel spec ([§8.3](../specs/2026-05-16-kimbiseo-product-redefinition-design.md#83-phase-2--slash-commands-3-days) and [§8.4](../specs/2026-05-16-kimbiseo-product-redefinition-design.md#84-phase-3--shortcuts--workflow-builder-1-week)) — independent of Phase C framework adoption.

### ~~D1~~ ✅ Code shipped 2026-05-19 — Phase 2 slash commands (manual smoke pending Slack manifest update)

**Trigger:** Flywheel usage-pause completion signal (parent spec §8.2). Empirical signal that dossiers compound + KB-first citation works.

**Status:** Phase C just shipped; the pause hasn't formally been observed yet. The Phase 2 *code* was implemented anyway (subagent-driven autopilot 2026-05-19) but its *production rollout* still gates on the manifest update + smoke checklist below.

**Implementation:** Landed in this session's commits (after `99cf48d`): dispatcher + 3 subcommand handlers + 29 new tests landing the suite at 508 passed. Spec at [docs/superpowers/specs/2026-05-19-phase-2-slash-commands-design.md](../specs/2026-05-19-phase-2-slash-commands-design.md). Plan at [docs/superpowers/plans/2026-05-19-phase-2-slash-commands.md](2026-05-19-phase-2-slash-commands.md).

**User action required to declare D1 complete in production:**
1. Update Slack manifest per spec §6.1 (`/김비서` slash command + `should_escape: false`).
2. Add scopes per spec §6.2 (`commands`, `channels:history`; optionally `groups:history` / `im:history` / `mpim:history`).
3. Click "Reinstall to Workspace" in api.slack.com.
4. Run the 5-step manual smoke per spec §8.4 (autocomplete shows `/김비서`; ask/research/capture × URL × permalink all green; zero `outcome=error` log lines).

**Out-of-scope for this roadmap.** When the trigger fires:
- Create new spec: `docs/superpowers/specs/YYYY-MM-DD-phase-2-slash-commands-design.md`
- Brainstorm slash-command shape per parent spec §8.3
- Plan: `docs/superpowers/plans/YYYY-MM-DD-phase-2-slash-commands.md`
- Three commands: `/김비서 ask`, `/김비서 research`, `/김비서 capture`
- New file: `listeners/slash_commands.py` (already-named placeholder)
- Slack manifest update + reinstall app to workspace
- Manual verification gate: `/김비서 research` from `#general` works end-to-end

### D2: Phase 3 — Shortcuts + Workflow Builder (~1 week)

**Trigger:** Phase 2 ships successfully + at least 1 week of slash-command usage.

**Out-of-scope for this roadmap.** When triggered:
- New files: `listeners/shortcuts.py`, `listeners/workflow_builder.py`
- One shortcut: `김비서: capture this`
- Two workflow steps: `Capture to KB`, `Run deep research`
- Slack manifest update + reinstall

---

## Section E — Framework adoption Phases D & E (W1 / W2 / W3)

Per the [agentic framework adoption design §7](../specs/2026-05-18-agentic-framework-adoption-design.md#7--phases--explicit-sequencing) and the Q4 scope decisions you accepted on 2026-05-18.

### E1: Phase D — W1 RFP revival under L0–L4 (~1 week when triggered)

**Trigger:** Phase C stable in production AND user has a real RFP to draft. Per Q4(b), this is opt-in revival.

**Out-of-scope for this roadmap.** When triggered:
- New spec: `docs/superpowers/specs/YYYY-MM-DD-phase-d-w1-rfp-l0-l4-design.md`
- Build out W1's 5 L2 agents per the framework spec §3 W1 row: 사업이해, 기술제안, 수행계획, 관리방안, 회사역량 (parallel ThreadPoolExecutor like W7)
- Build out W1's 3 L3 gates: Compliance, Evaluation, Consistency (new — none exist yet)
- Resurrect existing dormant modules in `services/propose_pipeline.py` etc. under the new L0-L4 shape
- Per Q1: W1 gates may produce narrative reports (carve-out from "no bot-side curation" rule)

### E2: Phase E — W2 (Competitor) and/or W3 (Market) builds (~1 week each when triggered)

**Trigger:** Phase D ships AND at least one real W1 run validates the L0-L4 shape, AND user has a real competitor-analysis or market-research task.

**Out-of-scope for this roadmap.** When triggered:
- New spec per workflow: `docs/superpowers/specs/YYYY-MM-DD-phase-e-w2-competitor-design.md` (and/or W3)
- W2: 6 L2 agents (Company Profile / Product & Feature / Pricing & GTM / Positioning / SWOT) + 2 L3 gates (Fact-Check / Credibility) per framework spec §3 W2 row
- W3: 5 L2 agents (Sizing / Trends / Policy / Demand / Supply) + 2 L3 gates (Triangulation / Citation) per framework spec §3 W3 row
- Share L4 infrastructure with W7 (KMS write target = same Notion DB, `Source: Slack`)

### E3: W4 / W5 / W6 / W8 (permanent defer)

**Status:** Per Q4, documented for future agents but not on any planned build path. The canonical reference at `.omc/specs/agentic-framework-8-workflows.md` carries the spec rows; pick one up when a real use case appears (separate spec each).

---

## Self-review (executed inline 2026-05-19)

1. **Spec coverage:**
   - Section A: A1 covers the Notion permission grant blocker. A2 covers spec §6.3 §1-§4. A3 covers tagging + push.
   - Section B: B1 covers the contradiction infra-error log spam I noticed on every verification run. B2 covers spec→code drift introduced by verification-driven decisions. B3 covers env-var documentation drift.
   - Section C: covers all open items from [context.md "Known deferred quality work"](../../../context.md#known-deferred-quality-work) plus the observed app.py listener-pattern drift.
   - Section D: pointers to parent flywheel spec §8.3 / §8.4.
   - Section E: pointers to framework adoption spec §7 + Q4 scope decisions.

2. **Placeholder scan:** No "TBD" / "TODO" / "implement later" in actionable sections (A/B). Section C/D/E intentionally use "Sketch" as a non-actionable placeholder — these are NOT meant to be executed from this doc; they're triggers for future spec→plan cycles.

3. **Type consistency:** All file paths in Sections A-B reference real existing files. The proposed Section B1 diagnostic log is reversible (Step 6 removes it).

4. **Ambiguity check:** Task A1 has alternative-explanation steps (A1.3, A1.4) because the Notion error could be either permissions OR a stale env-var ID. Both paths handled.

---

## Execution handoff

Sections A and B are bite-sized and ready to execute. Sections C, D, E require their own specs and are not executable from this doc.

After Section A clears (the Notion permission grant), Section B can be picked up in any order. B1 (contradiction infra error) is the most valuable because it removes log spam from every production run; B2/B3 are documentation drift cleanup.

Save scope: this roadmap doc itself is at `docs/superpowers/plans/2026-05-19-kimbiseo-remaining-roadmap.md`.
