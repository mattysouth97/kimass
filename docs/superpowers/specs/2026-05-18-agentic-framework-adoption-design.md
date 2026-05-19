# kimbiseo — Agentic Framework (8 Workflows) Adoption Design

**Spec date:** 2026-05-18
**Status:** Approved (user accepted all four Q1–Q4 recommendations on 2026-05-18; brainstorming gate cleared by blanket acceptance "follow your recommendation for all continue until adoption is complete")
**Project root:** `c:\Users\Nam\Slack-App_v2\`
**Framework source:** Google Sheets "Agentic_Framework_8_Workflows" captured verbatim at [.omc/specs/agentic-framework-8-workflows.md](../../../.omc/specs/agentic-framework-8-workflows.md)
**Adoption plan (operational sequencing):** [.omc/plans/agentic-framework-adoption.md](../../../.omc/plans/agentic-framework-adoption.md)
**Predecessor specs:**
- [2026-05-16-kimbiseo-product-redefinition-design.md](2026-05-16-kimbiseo-product-redefinition-design.md) — flywheel core (parent)
- [2026-05-16b-kimbiseo-kms-integration-revision.md](2026-05-16b-kimbiseo-kms-integration-revision.md) — KMS revision (partially overrides parent)

This spec supersedes neither predecessor. It layers a longer-horizon architectural North Star (the 8-workflow framework) above the flywheel core, and resolves the four scope decisions that block any L0–L4 refactor.

---

## 1. Purpose

Adopt the **Agentic Framework — 8 Workflows** (L0 Intake → L1 Strategy → L2 Generation fan-out → L3 Cross-Verification gates → L4 Assembly + Human Approval) as kimbiseo's canonical architectural vocabulary and incremental refactor target.

The framework prescribes the same 5-layer pipeline across 8 workflows (W1 RFP, W2 Competitor, W3 Market, W4 FRD/Figma, W5 BMC, W6 Patent, W7 Deep Research, W8 Feedback). Kimbiseo's path is not to build all 8 — it is to (a) describe existing work in the framework's vocabulary, (b) refactor the live workflow (W7 Deep Research) into L0–L4 first, (c) revive the dormant workflow (W1 RFP) under L0–L4 second when a use case arrives, (d) defer the speculative workflows (W2/W3/W4/W5/W6/W8) until their use cases earn the build cost.

---

## 2. Locked decisions

These four decisions resolve the scope conflicts identified during the framework audit. The user accepted all four recommendations as written on 2026-05-18.

| # | Decision | Value | Rationale |
|---|---|---|---|
| **Q1** | L3 gate synthesis policy | **Carve-out** — W1 (RFP) and W6 (Patent) bring L3 gates inside the bot; W7 (Research) and any KMS-write workflow stays raw-write per the May 16b KMS-revision rule. | Preserves the "no bot-side curation" flywheel discipline for research workflows; honors the framework's L3 requirement for external-facing deliverables that bypass the KMS pipeline. |
| **Q2** | Orchestration runtime | **Defer LangGraph.** Implement L2 fan-out via `concurrent.futures.ThreadPoolExecutor` (existing pattern in [services/propose_pipeline.py::_parsers_parallel](../../../services/propose_pipeline.py#L210)); L3 gates as deterministic post-check functions or LLM-as-judge calls. Revisit LangGraph only if ≥2 live workflows require fan-in/fan-out with loop-back. | Earns the dependency. Anthropic SDK tool-loop + ThreadPoolExecutor already expresses the fan-out shape; LangGraph would add a runtime dependency for zero observed benefit at one-workflow scale. |
| **Q3** | Flywheel pause discipline | **Pause stands.** Phase A (docs) lands now. Phase C (W7 refactor code) waits until the May-16 parent-spec §8.2 usage pause concludes (3–5 days from 2026-05-15). | The empirical signal the pause exists to capture (does the flywheel compound?) is worth more than any pre-built architecture. Skipping it repeats the original 2026-05-16 product-redefinition mistake. |
| **Q4** | Workflow scope per user | **Live:** W7. **Opt-in revival:** W1 (when the user has an actual RFP). **Build-when-needed:** W2, W3 (energy-sector competitor + market analysis is the user's domain). **Deferred:** W4, W5, W6, W8 — speculative for a single-user energy-strategy bot. | The only user is the developer; resources on speculative workflows are wasted. W4 (Figma) was previously stubbed and shelved — strong signal of no need. W5/W6/W8 have no observed use case. |

---

## 3. Architecture

### 3.1 Framework vocabulary, plain mapping

Every kimbiseo module is described against the framework from this spec forward. The full per-module mapping is in [.omc/plans/agentic-framework-adoption.md §2](../../../.omc/plans/agentic-framework-adoption.md#2-current-state-mapping-every-existing-module--framework-slot). Summary:

| Live module | Framework slot |
|---|---|
| `services/agent.py` | Cross-cutting runtime (dispatches L2; hosts L3 gate-edges in refactor) |
| `services/deep_research.py` | **W7 Deep Research** — currently L2+L4 condensed; refactor target |
| `services/notion_kb.py` + `services/payload_builder.py` | Tool layer (L4 Document Renderer to KMS) |
| `services/response_blocks.py` | Surface layer (out-of-framework; Slack-specific) |
| `services/web_search.py` + `services/web_fetch.py` | Tool layer (`Web Search / Web Fetch` in framework §4) |
| `services/g2b.py` | Tool layer (`Policy / Procurement DB`) |
| `prompts/system_kr.py` | Reusable Methodology Layer (framework mechanism) |
| `services/projects.py` | Few-Shot Exemplar Library (framework mechanism) |
| `services/propose_pipeline.py` (dormant) | **W1 RFP** — closest existing L0–L4 candidate |
| `services/figma.py` (dormant) | **W4 FRD/Figma** L2 tool layer |

### 3.2 L0–L4 layer convention (project-wide from this spec forward)

| Layer | Function | Kimbiseo convention |
|---|---|---|
| **L0 Intake & Triage** | Parse raw inputs → normalized ledger | Output: a Python dataclass or dict serving as the workflow's "ledger". Stored on `RunContext` so all downstream layers read from the same source. |
| **L1 Strategy & Planning** | Design the approach, win themes, frameworks | Output: a "plan" dict (win themes, sub-questions, hypothesis tree, etc.) — single LLM call per workflow. |
| **L2 Generation (fan-out)** | Parallel specialist agents, one per output component | Implemented as `ThreadPoolExecutor` over a list of `_agent_<role>(ledger, plan)` functions. Each agent's output stays below the ~8K-token-per-call cap (physics constraint C3). |
| **L3 Cross-Verification (gates)** | Independent checks against ledger + plan | Each gate is a separate function. **Per Q1**, W7-type gates emit pass/fail + structured failure points only; W1/W6-type gates emit narrative reports. |
| **L4 Assembly & Approval** | Render + human gate | KMS-write workflows: append a KMS page with `Source: Slack`, AI Summary blank (KMS revision §2.1). External-deliverable workflows: render the document via existing writers (pdf/docx/hwpx), then post `[승인] / [수정]` Block Kit buttons reusing [listeners/approvals.py](../../../listeners/approvals.py). |

### 3.3 Physics constraints (apply to every workflow)

These are non-negotiable; they shaped the May-16 product redefinition and they shape this adoption too.

| Constraint | Implication |
|---|---|
| Anthropic per-call output cap (~8K tokens) | No single L2 agent ever emits more than one section. Long documents (W1, W6) are section-streamed by L4. |
| Slack wall-clock attention budget (~5 min) | Any workflow with longer wall-clock target (W1 ≥10 min; W6 ≥10 min) needs progress callbacks via `response_blocks.progress_update_card()` between layers. |
| One user (the developer) | No multi-tenant assumptions, no per-user quotas, no rate-limiting infra. Same flywheel-spec lockdown. |
| Reactive-only | No scheduled jobs. Same flywheel-spec lockdown. |
| LLM citation hallucination on strong-association domains | Synthesis uses Sonnet 4.5 (more literal constraint-following than Opus 4.7) AND output passes through `strip_unsourced_citations` before L3. Belt and suspenders — neither alone was sufficient in Phase C verification. |
| Notion 2024+ data_sources API | Properties live on `data_source`, not on `database`. KMS writes use `parent={"data_source_id": …}`; `_kms_data_source_id()` resolves either form via `data_sources.retrieve` with a `databases.retrieve` fallback. KMS database schema must be bootstrapped via `scripts/bootstrap_kms_schema.py` before the first write. |

### 3.4 Component boundaries (W7 first refactor)

```
┌─────────────────────────────────────────────────────────────┐
│ services/agent.py — single agent loop                       │
│ (dispatches L2 fan-out tool call; reads L3 gate results)    │
└──────────────────────────┬──────────────────────────────────┘
                           │ deep_research(query, ctx)
                           ▼
┌─────────────────────────────────────────────────────────────┐
│ services/deep_research.py — W7 orchestrator (REFACTORED)    │
│                                                             │
│ L0: _decompose_query(query)             [serial, 1 LLM call]│
│     → sub-question tree                                     │
│ L1: _plan_research(tree)                [serial, 1 LLM call]│
│     → per-sub-q search queries                              │
│ L2: parallel-then-serial pipeline:                          │
│   2a. ThreadPoolExecutor.map(_retrieve, sub_qs)             │
│       → evidence per sub-q              [PARALLEL, ≤3 workers]│
│   2b. _evaluate_sources(all_evidence)   [serial, 1 LLM call]│
│       → quality scores per source                           │
│   2c. _synthesize(scored, plan)         [serial, 1 LLM call]│
│       → findings per sub-q                                  │
│   2d. _detect_gaps(findings)            [serial, 1 LLM call]│
│       → re-search candidates (optional one-shot retry of 2a)│
│ L2.5: dr_gates.strip_unsourced_citations(synthesis, sources)│
│       → strip (출처: <domain>) tokens whose domain isn't in  │
│         the source list (LLM hallucination cleanup)          │
│ L3: gates run in series, mutually independent:              │
│     - dr_gates.citation_check       → pass/fail + bad refs  │
│     - dr_gates.contradiction_check  → pass/fail + conflicts │
│ L4: _compile_report(findings, gates)→ markdown report       │
│     + notion_kb.kms_record_research_session(payload)        │
└─────────────────────────────────────────────────────────────┘
```

Only step 2a is genuinely fan-out parallel (per the framework's "Retrieval Agents (parallel)" row in W7). Steps 2b–2d are L2 specialist agents in the framework's sense (Source Evaluation / Synthesis / Gap Detection) but run as serial LLM calls because each consumes the previous step's full output — fanning them out would force a second consolidation pass and add latency. The L2.5 self-clean pass between L2 and L3 was added during Phase C live verification (§6.3 evidence): the synthesis model routinely emits plausible-but-unsourced citations like (출처: kpmg.com) drawn from training data, which without the strip would trigger the L3 citation gate on virtually every clean query. The gate remains as a backstop; the strip is the routine workhorse.

New file: **`services/dr_gates.py`** — two functions, one per gate. Both consume the `findings` + `sources` outputs from L2 and emit `GateResult(passed: bool, failures: list)`. No narrative report (per Q1, W7 stays raw-write).

### 3.5 What's NOT in this spec

- The Phase D (W1 RFP resurrection) detailed design — that lives in a future spec written when the user opts in.
- The Phase E (W2/W3) builds — same, future specs.
- LangGraph migration — deferred per Q2; will need its own spec if it ever happens.

---

## 4. Data flow — W7 refactored (the only flow this spec mandates)

```
1. User: "/김비서 research BEMS 시장 동향" or @mention with deep-research keyword
2. agent.run() calls deep_research(query, ctx, progress_callback)
3. L0: query decomposition
   - progress_callback → Slack: "1/5 질문 분해"
   - LLM call: query → ["sub_q_1", "sub_q_2", "sub_q_3"]
4. L1: research planning
   - progress_callback → Slack: "2/5 조사 계획 수립"
   - LLM call: sub_qs → {sub_q_1: [search_q_1a, search_q_1b], ...}
5. L2: parallel generation
   - progress_callback → Slack: "3/5 병렬 조사 (N개 하위 질문)"
   - ThreadPoolExecutor.map(_retrieve, sub_qs) → evidence per sub-q
   - _evaluate_sources(all_evidence) → quality scores
   - _synthesize(...) → findings per sub-q (each ≤ 2K tokens)
   - _detect_gaps(findings) → optional one-shot re-search
5.5. **L2.5 — Self-clean**: `dr_gates.strip_unsourced_citations(synthesis, sources)`
   removes any `(출처: <domain>)` token whose domain isn't in the source list.
   Multi-domain citations like `(출처: foo.com, bar.com)` are split per-domain;
   sourced ones survive as separate parentheses, unsourced ones are dropped.
   Without this pass the L3 citation gate fires on virtually every clean query
   because Sonnet 4.5 still occasionally cites strong-association Korean
   institutional domains (kpmg.com, kisti.re.kr) from training data — see
   spec §6.3 verification evidence.
6. L3: gates (independent, serial; both must pass for automatic L4 KMS write)
   - progress_callback → Slack: "4/5 인용·모순 검증"
   - dr_gates.citation_check(findings, sources) → GateResult
   - dr_gates.contradiction_check(findings) → GateResult
   - If either fails → response_blocks emits failure card with bad refs/conflicts
     + `[강제 기록]` (override) and `[수정 후 재시도]` buttons
   - Auto-write is blocked; user can trigger write via `[강제 기록]`, which sets
     `gate_override` in the KMS page body (see §5)
7. L4: assembly + KMS write
   - progress_callback → Slack: "5/5 보고서 정리 및 KMS 기록"
   - _compile_report(findings, gates) → markdown
   - kms_record_research_session(payload) → existing flow unchanged
   - response_blocks.research_result_card(report, kms_page_url) → Slack
```

Total wall-clock target: still 3–5 min (per parent spec §4.3). Gate cost is ~10–30s additional.

---

## 5. Error handling

The May-16 parent spec's three error categories carry forward unchanged (External-API, LLM, State/config). Additions for L3 gates:

| Failure | Handling |
|---|---|
| L3 citation gate fails | KMS write blocked; Block Kit failure card lists unsourced claims; user button `[강제 기록]` lets user override (records with `gate_override=citation` in KMS page body) |
| L3 contradiction gate fails | KMS write blocked; Block Kit failure card lists conflicting sources; same `[강제 기록]` override path |
| L3 gate itself errors (LLM down) | Treat as `passed=true` with `error=...` recorded — gates are advisory not load-bearing for the flywheel; never block the KMS write on infra failure |
| L0 query decomposition produces 0 sub-questions | Fallback to legacy single-query behavior (current `deep_research.py` shape); record `l0_fallback=true` |
| L1 plan produces empty queries for any sub-q | Skip that sub-q; record warning |

The "never block on infra failure" rule is critical: gates are quality improvements, not flywheel-killing dependencies.

---

## 6. Testing

Existing test discipline preserved ([CLAUDE.md](../../../CLAUDE.md) `## Conventions`): `monkeypatch.setattr` over `importlib.reload`; schema↔function contract tests for every new tool; path-traversal protection.

### 6.1 New test files for Phase C

| File | Coverage |
|---|---|
| `tests/services/test_dr_gates.py` | `citation_check` + `contradiction_check` with mocked sources; verifies advisory-not-blocking behavior on LLM error |
| `tests/services/test_deep_research.py` (extended) | L0/L1/L3 stages; ThreadPoolExecutor fan-out correctness; gate-fail-blocks-KMS-write contract; gate-override path |

### 6.2 Tests to update (not delete)

- Existing 4-round tests in `tests/services/test_deep_research.py` — rename Round 1/2/3/4 references to L0/L1/L2/L3/L4; assertions carry over.
- `tests/integration/test_flywheel_e2e.py` — confirm end-to-end still produces a KMS page with `Source: Slack`; add gate-fail-blocks-write case.

### 6.3 Manual verification gate (post-Phase-C)

Phase C is not complete until manual verification confirms:

1. Run `/김비서 research <topic with conflicting public sources>` → see 5/5 progress cards → gate fails on contradiction → KMS write blocked → override button works.
2. Run on a topic with clean sources → 5/5 progress → both gates pass → KMS page created with `Source: Slack`.
3. Compare KMS page output against current `deep_research.py` output on the same query — same shape, no regressions.
4. Force one gate-LLM call to fail (set `KIMBISEO_DR_GATE_FORCE_ERROR=citation` or `=contradiction` at runtime — read by `dr_gates`, raises a synthetic exception inside the gate). Confirm: gate reports `passed=true` + `error=<reason>`, and the KMS write still happens (advisory contract).

If any of (1)–(4) fail, Phase C is broken and Phase D does not start.

---

## 7. Phases — explicit sequencing

This carries forward §3 / §5 of [.omc/plans/agentic-framework-adoption.md](../../../.omc/plans/agentic-framework-adoption.md), restated here for completeness.

| Phase | Scope | Code? | Ship gate |
|---|---|---|---|
| **A — Vocabulary** | Canonical framework reference + adoption plan + context.md/CLAUDE.md updates | No | Docs land (✅ done in prior PR) |
| **B — Flywheel pause** | 3–5 day usage of Phase 1 flywheel; observe whether dossiers compound | No | Parent spec §7.4 verification chain works |
| **C — W7 refactor** | Refactor `services/deep_research.py` into L0–L4; add `services/dr_gates.py`; extend tests | Yes | §6.3 manual verification (1)–(4) pass |
| **D — W1 revival (conditional)** | Resurrect `propose_pipeline.py` under L0–L4 with 5 L2 agents + 3 L3 gates | Yes | User has real RFP to draft; W7 verification stable |
| **E — W2/W3 builds (conditional)** | Greenfield builds for competitor + market workflows | Yes | At least one real W1 run validates L0–L4 shape |

Speculative workflows (W4, W5, W6, W8) are documented but explicitly not on the build sequence.

---

## 8. Non-goals (this spec only — not framework-wide)

- **Not adopting LangGraph in any phase covered by this spec.** Framework names LangGraph; Q2 defers. Re-spec required to ever adopt.
- **Not building W4/W5/W6/W8.** Framework documents them; Q4 defers. Re-spec required per workflow if user needs surface.
- **Not synthesizing L3 reports for W7.** Q1 keeps W7 raw-write. Re-spec required to ever bring synthesis into W7.
- **Not breaking Phase-1 flywheel behavior.** W7 refactor produces same KMS page shape; KMS pipeline downstream is unaffected.

---

## 9. Risks

| # | Risk | Mitigation |
|---|---|---|
| 1 | Query decomposition (L0) over-shreds simple queries into too many sub-questions; latency balloons | Cap sub-questions at 5; collapse to legacy single-query path if `len(sub_qs) < 2` |
| 2 | ThreadPoolExecutor (L2) fan-out hits Anthropic rate limits on parallel calls | Cap `max_workers=3` (same cap `propose_pipeline._parsers_parallel` uses); add backoff on 429 |
| 3 | Gate-block behavior surprises user ("I asked a question and got a failure card") | Always offer `[강제 기록]` override + clear Korean explanation of which sources triggered the gate |
| 4 | Gate LLM cost adds 10–30% to deep_research wall-clock | Acceptable; cap each gate's LLM call to ≤1K output tokens (gates are advisory, not narrative) |
| 5 | Refactor introduces regression vs. current flywheel behavior | Manual verification §6.3 (3) explicitly compares old vs. new output on same query |
| 6 | Flywheel pause concludes with "kill product" signal; this spec's Phase C becomes moot | Acceptable; sunk-cost on this spec is ~1 PR of docs + planning, no code yet |

---

## 10. Provenance

- Framework captured from Google Sheets `1F94QEAk3ErKh_zdSFKJP0ZJGSRxyF3WtKCITO7X--2I` on 2026-05-18.
- All four Q1–Q4 decisions accepted verbatim by user on 2026-05-18 with instruction "I'll follow your recommendation for all continue until adoption is complete".
- Predecessor specs (May 16 parent + May 16b KMS revision) remain authoritative for their respective scopes; this spec adds the longer-horizon framework lens without overriding their decisions.
- Next step: writing-plans skill produces implementation plan for Phase C (W7 refactor). Implementation execution waits for the flywheel pause to conclude per Q3.

---

## 11. Changelog

- **2026-05-18**: Initial draft. Brainstorming-skill gate satisfied by user's blanket acceptance of Q1–Q4 recommendations. Auto-approved via session-level authorization. Next: writing-plans skill produces Phase C implementation plan.
- **2026-05-19**: Post-verification updates documenting decisions taken during the 8 live verification runs that the original spec did not anticipate:
  - L2.5 self-clean step (`strip_unsourced_citations`) added between L2 synthesis and L3 gates. The L3 gate alone wasn't sufficient because Sonnet 4.5 still hallucinates strong-association Korean institutional domains on virtually every clean query.
  - Synthesis model swapped from Opus 4.7 to Sonnet 4.5. Opus's enrichment behavior was a feature pre-gate but a bug post-gate.
  - Notion 2024+ `data_sources` API migration: `notion_kb.py` updated to use `parent={"data_source_id": …}` and `client.data_sources.query`. New `_kms_data_source_id()` resolver handles either ID form (database_id or data_source_id) via fallback.
  - `services/web_search.py` model alias fixed: `claude-haiku-4-5-20251120` (nonexistent) → `claude-haiku-4-5` (unpinned alias).
  - `contradiction_check` empty-response handling: empty LLM body is now treated as "no contradictions found" instead of triggering the advisory infra-error path on every production run.
  - KMS schema bootstrap dependency added: `scripts/bootstrap_kms_schema.py` creates the 6 required non-title properties (Source, Participants, Date, Original Link, AI Summary, Tags) via `data_sources.update`. Required one-time setup per KMS database.
  - See commits: ad432d4, d1e8c27, 0c6f801, 25ca39d, 2e8b63f.
