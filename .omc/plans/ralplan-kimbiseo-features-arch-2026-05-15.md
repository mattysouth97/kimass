# Ralplan — Feature list, parallel-session closure, QA/arch/simplification (2026-05-15)

**Status:** Consensus-approved (v3). Architect APPROVE + Critic APPROVE in iteration 1 of 5.
**Mode:** Short (deliberate-mode triggers not present).
**Source request:** `/ralplan "I think we should finish Feature list brainstorming first; scheduler can stop for now; parallel session 33695b9a should be finished ASAP; after these are done conduct qa testing, architecture imprrovement, and potential simplification of code and structure"`

---

## ADR

- **Decision:** Option B-amended (Soft-parallel with epistemic provenance). Three phases: α (brainstorm) → β (33695b9a closure, gated by quiescence) → γ (QA + arch audit + simplification triage) → γ.4 user gate.
- **Drivers:** (1) user-stated order; (2) risk of clobbering parallel-session work (148–163 staged files of theirs); (3) need for stable baseline before quality audit.
- **Alternatives considered:**
  - **A — Hard-serialize, idle wait.** Strengths: zero risk of acting on a moving target, simplest mental model. Rejected only because B-amended's epistemic-provenance tags neutralize the moving-target risk while preserving bandwidth. *If those tags prove insufficient at γ.4 review, A remains the safe fallback.*
  - **C — Stop entirely and document for later.** Rejected: wastes available cycles in this session.
- **Why chosen:** Only option that satisfies user-stated order *and* "ASAP" on 33695b9a *and* productive bandwidth use simultaneously. Audits remain valid post-merge because they explicitly target the staged tree (post-β projection).
- **Consequences:** Plan outputs are *diagnostic documents*, not executed changes. Real code changes happen only after the γ.4 gate, scoped via a follow-up ralplan-execute cycle.
- **Follow-ups:** After γ.4 user-approved action set, a new ralplan-execute cycle scopes the execution.

---

## Principles (5)

1. Sequencing matters: docs → wrap → quality.
2. Coordinate around shared state, don't fight it.
3. Quality work needs a stable baseline.
4. "Potential" simplification = exploratory, not commitment.
5. Make decisions visible (epistemic provenance tags on every finding).

## Decision drivers (3)

1. Risk of clobbering parallel-session work (148–163 staged files).
2. Lane separation (this session = text/decisions; parallel session = code).
3. Sunk-cost on the cancelled swarm — sequential only.

---

## Phase α — Brainstorming completion

**Scope:** Complete the parked feature-list brainstorming with the "hybrid: current + gaps" format (already chosen).

**Steps:**
1. Present 2–3 layout structures (by-capability-area / by-Five-Levers / by-layer); recommend by-capability-area (mirrors `context.md`).
2. After user picks: present feature list section-by-section, approve incrementally.
3. Write design doc to `docs/superpowers/specs/2026-05-15-kimbiseo-features-design.md`.
4. Self-review (placeholders, contradictions, scope, ambiguity).
5. Ask user to review the written spec.

**Time-box:** 25 min wall-clock.
**Scope cap:** Each of 6 capability areas (Conversational, Notion KB, g2b, RFP/Proposal, Multi-agent Routing, Operational Safety) has 3–5 features with current-state + known-gap notation. After that, doc is "complete enough."

**Acceptance:** Spec file exists at the target path, user signed off (or doc explicitly states "awaiting user review").

---

## Phase β — 33695b9a closure handoff

### β.0 — Quiescence gate (BLOCKS β.1 start)

**Three checks, in order. Check (a) is LOAD-BEARING; (b) and (c) are corroborating, not authoritative.**

a) **User confirms** 33695b9a Claude Code window is closed OR terminated via `taskkill /f /im claude.exe` filtered by PID, OR via Task Manager. *This is the authoritative check — the others can be defeated by a paused-mid-call parallel session whose pause window aligns with our sample window.*
b) Quiescence test: `git status --short | wc -l` snapshot, wait 30 s, re-snapshot → counts MUST match (corroborating evidence of zero in-flight writes).
c) `app.py` check: confirm no `python.exe` process running `app.py` (already verified — bot stopped earlier via `TaskStop bqlgrjlar`).

If any check fails, β.1 does not start. Surface failure to user.

### β.1 — Closure checklist (executed at the parallel session)

1. First action — capture truth: `git status --short > .omc/research/preclose-snapshot-2026-05-15.txt` then `wc -l` the file.
2. Group the listed files into focused commits (target groupings: scheduler/approvals, projects KB, Phase 1 proposal-quality, swarm artifacts, .omc session artifacts, deploy follow-ups, other).
3. Per group: `git add <pathspec>` + `git commit -m "..."` — NO `--amend`, NO `-a`, NO `-u`.
4. Hard rules: don't sweep `.omc/state` into feature commits; don't amend the deploy commit `bfb3a98`; don't push without user nod.

**Time-box:** 30-min wait after publishing the checklist. If 33695b9a doesn't close in that window, γ.4 gate offers (a) wait (b) cherry-pick (c) hard-reset.

**Acceptance:** Closure checklist presented inline; user confirms parallel session executed it (or chose a fallback option).

---

## Phase γ — Audits (read-only, concurrent with β-wait)

### γ.1 — QA baseline (differential)

Run pytest **twice**:
1. **Staged tree:** `.venv/Scripts/python.exe -m pytest -q > .omc/research/qa-staged.txt 2>&1`
2. **HEAD only:** `git stash --keep-index --include-untracked && .venv/Scripts/python.exe -m pytest -q > .omc/research/qa-head.txt 2>&1 && git stash pop`

Diff the two; classify failures: **pre-existing** (in HEAD) vs. **parallel-introduced** (only in staged). Document any anomalies + the `importlib.reload` pollution caveat from CLAUDE.md.

**Acceptance:** Both files exist; classification table in `.omc/research/qa-baseline-2026-05-15.md`.

### γ.2 — Architecture audit refresh

**Read target:** Staged worktree (post-β projection). Output header MUST declare: *"This audit analyzes the post-β codebase. If β failed to close in 30 min, see γ.4 fallback. Audit was last run at HH:MM against `git diff --cached` snapshot at that time."* If β failed, fall back to HEAD-only with "known-stale" annotation.

**Source list:** `git diff --cached --name-only | grep -E '\.py$|\.yaml$' | head -50`. Each file gets a one-line verdict: **still-relevant** / **partially-addressed** / **superseded** / **out-of-scope**.

**Required coverage** (per Architect's evidence of 20+ touched files): refactored `services/agent.py`, `services/agent_router.py`, `prompts/system_kr.py`, `app.py`, `prompts/tools.py`, `listeners/assistant.py`; new modules `docx_writer.py`, `pdf_writer.py`, `figma.py`, `job_queue.py`, `projects.py`, `claude_code_delegate.py`, `proposal_finalize.py`, `scheduler.py`.

Re-evaluate the 7 deepening opportunities (compose orchestrator, tool layer, notion seam, run-control, web_search seam, slack upload triplication, JobQueue wiring) against this expanded footprint. Each opportunity's verdict cites supporting file-verdicts.

**Acceptance:** `.omc/research/arch-audit-refresh-2026-05-15.md` exists with verdict-per-file table + 7-opportunity re-eval.

### γ.3 — Simplification triage

**Source list:** `git diff --cached --name-only | grep '^services/' | grep -v 'test_'`. Each non-test file under `services/` gets ≥1 verdict: **delete** / **keep** / **refactor** with a one-line evidence pointer (e.g., "lines X-Y unused per `grep -r`").

**Acceptance:** `.omc/research/simplification-2026-05-15.md` exists with verdict-per-file list.

### γ.4 — User-decision gate

Present γ.1+γ.2+γ.3 findings as a consolidated list. User picks an action set. Subsequent execution = *new* plan, out of scope here.

**If β failed at the 30-min timeout, γ.4 also offers:**
- (a) Keep waiting (loop)
- (b) Cherry-pick selectively from staged work using `git diff --cached --name-only` groupings
- (c) Hard-reset and rebuild from the design doc + cherry-picked Phase 1 artifacts (`proposal_finalize.py` + tests + wiring at `propose_pipeline.py:880`)

**Acceptance:** User reviewed γ outputs, picked action set, agreed to spawn next plan.

---

## What's deliberately NOT in this plan

- Implementing any fix (γ outputs are *findings*; execution is a separate plan).
- The scheduler doc-vs-code drift (user deferred explicitly).
- Restarting the swarm.
- Touching 33695b9a's working state directly from this session.

---

## Risks & mitigations

| Risk | Mitigation |
|---|---|
| α's spec references uncommitted code that gets rewritten by 33695b9a | Cite only committed code + documented plans; flag uncommitted state as "WIP per parallel session" inline in the doc |
| β.1 paste-able checklist doesn't actually trigger the other session | Format as literal user-prompt blocks; user pastes verbatim; 30-min time-box surfaces failure |
| γ.2 rediscovers things already addressed by 33695b9a | Bounded rework cost vs. idle cost; accept |
| γ.1 pytest pollutes state (`importlib.reload`) | Run once each side; restart venv if anomalies appear; document in γ.1 output |
| 25-min α time-box vs. ~30 atomic claims is tight (~50 s/claim) | Architect-rated minor; γ.4 absorbs if α extends |
| Option-A steelman becomes path-of-least-resistance at γ.4 | Acceptable cost for transparency; user makes informed call |
| β.0's quiescence test fooled by paused-mid-call parallel session | Check (a) — user confirmation — is load-bearing; (b)/(c) corroborating only |

---

## Acceptance criteria summary

- **α:** `docs/superpowers/specs/2026-05-15-kimbiseo-features-design.md` exists; user signed off
- **β.0:** Three checks documented in writing; user confirms check (a); checks (b)+(c) passed
- **β.1:** `.omc/research/preclose-snapshot-2026-05-15.txt` exists; closure checklist presented inline; user paste-actioned
- **γ.1:** `.omc/research/qa-baseline-2026-05-15.md` exists with differential classification
- **γ.2:** `.omc/research/arch-audit-refresh-2026-05-15.md` exists with verdict-per-file table + 7-opportunity re-eval
- **γ.3:** `.omc/research/simplification-2026-05-15.md` exists with verdict-per-file list
- **γ.4:** User reviewed γ outputs, picked action set, agreed to spawn next plan

---

## Provenance

- **Planner:** team-lead session `aa6f9d1a-1ecb-469f-ad16-76b203f5fa6e` (the assistant running this conversation)
- **Architect:** `oh-my-claudecode:architect` (Opus, read-only) — agent ID `aa936f5104f99e0fe`
- **Critic:** `oh-my-claudecode:critic` (Opus, read-only) — agent ID `a3d3d79b985fd4bed`
- **Iterations:** 1 of 5 (Architect REQUEST_CHANGES → 3 items folded into v2 → Critic ITERATE → 5 items folded into v3 → Architect APPROVE → Critic APPROVE)
- **Mode:** Short (no deliberate-mode triggers — no auth/security/migration/destruction/compliance/PII/public-API)
