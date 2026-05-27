# Phase D — W1 (RFP) L0–L4 Refactor Plan

**Date:** 2026-05-26
**Status:** Kickoff — ready to grab Task 1. All architectural decisions pre-resolved; no blockers.
**Parent plan:** [.omc/plans/agentic-framework-adoption.md §3 Phase D](../../../.omc/plans/agentic-framework-adoption.md#phase-d--resurrect-w1-rfp-under-l0l4-1-week-post-phase-c)
**Spec reference:** [.omc/specs/agentic-framework-8-workflows.md](../../../.omc/specs/agentic-framework-8-workflows.md) (W1 row)
**Prior art:** [docs/superpowers/plans/2026-05-18-phase-c-w7-l0-l4-refactor-plan.md](2026-05-18-phase-c-w7-l0-l4-refactor-plan.md) (the W7 precedent — Phase D mirrors its shape)

---

## 1. Goal

Reshape W1 (RFP proposal writing) from its current single-shot 9-step linear orchestrator in [services/propose_pipeline.py](../../../services/propose_pipeline.py) into the framework's L0→L4 form:

- **L0** Intake — RFP parser + Requirements Ledger
- **L1** Strategy — Win-Theme Strategist
- **L2** Generation fan-out — 5 parallel section agents (사업이해, 기술제안, 수행계획, 관리방안, 회사역량)
- **L3** Cross-Verification — 3 gates: **Consistency** (existing), **Compliance** (new), **Evaluation** (new)
- **L4** Assembly — Document Assembler + Human Approval Gate via Slack button

Output for the user is unchanged: a `.hwpx` (or `.docx`) draft uploaded to the same Slack thread plus a Notion KMS backup. The internal shape changes so the pipeline becomes inspectable per layer and the L3 gates produce structured findings.

## 2. Preconditions

| Gate | Status |
|---|---|
| Phase C shipped (W7 L0–L4 + advisory gates) | ✅ (2026-05-20) |
| Capability Registry shipped (`prompts/capabilities/`, `KIMBISEO_PROPOSAL_MODE` knob) | ✅ (2026-05-21) |
| RFP test skipif widening honors `KIMBISEO_PROPOSAL_MODE` | ✅ (2026-05-26) |
| §1 conflict-map C1 row reflects advisory-W7 / blocking-W1 split | ✅ (2026-05-26) |
| A real RFP to draft (adoption plan §3 Phase D trigger) | ⏳ — user-supplied; Phase D code can ship without it but verification §10 needs it |

The first four are closed; only the use-case trigger remains user-driven.

## 3. Architecture — 9-step → L0–L4 mapping

From [.omc/plans/agentic-framework-adoption.md §3 Phase D](../../../.omc/plans/agentic-framework-adoption.md#phase-d--resurrect-w1-rfp-under-l0l4-1-week-post-phase-c):

| Existing step | New layer | Status |
|---|---|---|
| step 1 — env validation | L0 setup | promote (no rewrite) |
| step 2 — parsers (parallel) | L0 — **RFP Parser Agent** (already parallel via `_parsers_parallel`) | promote |
| step 3 — `_extract_rfp_structure` | L0 — **Requirements Ledger** (consolidated ledger entries) | promote ([services/proposal_data.py](../../../services/proposal_data.py) helpers exist) |
| step 4 — capability mapping | L1 — **Win-Theme Strategist** | rename + sharpen prompt |
| step 5 — outline generation | absorbed into L1 | merge |
| step 6 — draft expansion | **L2 — 5 section agents in parallel** | **rewrite** (this is the load-bearing change) |
| step 7 — `proposal_finalize.finalize_draft` | L3 — **Consistency Gate** | promote (already gate-shaped) |
| (new) | L3 — **Compliance Gate** (requirement→paragraph traceability) | **new module** |
| (new) | L3 — **Evaluation Gate** (score-coverage vs 평가표) | **new module** |
| step 8 — `proposal_document.build_document` + writer | L4 — **Document Assembler** | promote |
| step 9 — KMS / Notion archive | L4 — **Human Approval Gate** + archive | extend (button-driven re-route via [listeners/approvals.py](../../../listeners/approvals.py)) |

Bottom line: ~50 % of Phase D is *promotion* of existing modules to layer roles; the new code surface is the **5 L2 section agents** + the **2 new L3 gates** + the **L4 approval extension**.

## 4. Existing-code touchpoint map

| File | Phase D role |
|---|---|
| [services/propose_pipeline.py](../../../services/propose_pipeline.py) | Reshaped into orchestrator: dispatches L0→L1→L2→L3→L4; loses inline step bodies |
| [services/rfp_extract.py](../../../services/rfp_extract.py) | L0 — RFP Parser Agent (no change) |
| [services/proposal_data.py](../../../services/proposal_data.py) | L0 — Requirements Ledger helpers (extend; ledger consolidator method) |
| [services/proposal_finalize.py](../../../services/proposal_finalize.py) | L3 — Consistency Gate (promote in place) |
| [services/proposal_document.py](../../../services/proposal_document.py) | L4 — Document Assembler (no change) |
| [services/{pdf,docx,hwpx}_writer.py](../../../services/) | L4 — Renderers (no change) |
| [prompts/capabilities/proposal.py](../../../prompts/capabilities/proposal.py) | Methodology + tool exposure (extend with W1 scaffold; per capability-registry convention) |
| [listeners/approvals.py](../../../listeners/approvals.py) | L4 — Human Approval Gate (extend with W1 button handler) |
| (NEW) `services/proposal_l1_strategist.py` | L1 — Win-Theme Strategist |
| (NEW) `services/proposal_l2_section_agents.py` | L2 — 5 section agents in one registry-style module |
| (NEW) `services/proposal_l3_compliance.py` | L3 — Compliance Gate |
| (NEW) `services/proposal_l3_evaluation.py` | L3 — Evaluation Gate |

## 5. Pre-resolved open decisions

These were the design questions I'd otherwise put to the user before Task 1. Recommendations recorded so the implementor doesn't re-litigate; flag in implementation PRs if any feel wrong.

| # | Question | Decision |
|---|---|---|
| **D1** | One module for all 5 L2 section agents or 5 separate files? | **One module** (`proposal_l2_section_agents.py`) with a registry pattern — each section is `(slug, system_prompt, builder_fn)` tuple. Mirrors `prompts/capabilities/` registry shape. Avoids 5 near-identical files. |
| **D2** | Compliance gate: deterministic regex+lookup or LLM-as-judge? | **LLM-as-judge** with the Requirements Ledger as ground truth. Pure regex can't catch semantic compliance (e.g. "에너지 최적화 알고리즘" satisfying "EMS 효율 향상 기능"). Mirror [services/dr_gates.py](../../../services/dr_gates.py) `contradiction_check` shape — strict JSON with fence-strip. |
| **D3** | Evaluation gate: extract 평가표 from RFP or use boilerplate? | **Extract from RFP first; boilerplate fallback.** `rfp_extract.py` already returns sections; add a `평가표 / 평가기준` section parser. If missing, fall back to a standard public-RFP weighting (기술 70 / 가격 30). Surface the choice in the gate report. |
| **D4** | Section-agent prompts: under `prompts/agents/` (new) or in capabilities? | **In `prompts/capabilities/proposal.py`.** Capability registry is the post-2026-05-21 convention; `prompts/agents/` was deleted in flywheel Task 1. Each section's system prompt becomes a constant in the capability module. |
| **D5** | L4 Human Approval: sync block-and-wait or async resume? | **Async resume.** Mirrors the existing `approvals.py` pattern (button click → callback). Sync block-and-wait holds a Slack thread response open >5 min and fights `RunBudget`. The async path also lets the draft persist to a temp location while the user reviews. |
| **D6** | Where does the gate-block decision live? | **W1 gates BLOCK by default** (per adoption plan §1 C1 row + §6 Q1). On block: the L4 step posts a Block Kit card with the gate report + `[수정 요청]` / `[강제 진행]` buttons. `[강제 진행]` overrides via `ctx["gate_override"]` (W1-specific — W7 stays advisory always). |
| **D7** | Backwards-compat with current 9-step pipeline? | **No.** propose_pipeline.py becomes the orchestrator; tests are rewritten against L0–L4. Capability-registry strangler-fig characterization tests are not needed because RFP mode is env-gated and has explicit users (TheKIE) — coordinate the cutover. |

## 6. Task breakdown

11 tasks, ordered by dependency. Each is grabbable in a fresh session given §3–§5.

| # | Task | Acceptance | Depends on |
|---|---|---|---|
| **T1** | Extend `proposal_data.py` with `RequirementsLedger` consolidator that merges parser outputs into a single ledger of `(req_id, requirement_text, source_section, weight)` entries. | Unit test: a sample parsed-RFP dict → ledger with deterministic `req_id`s; missing fields default to `[확인 필요]`. | — |
| **T2** | Create `services/proposal_l1_strategist.py`. Input: Requirements Ledger + company deck summary. Output: structured `WinThemes` (3–5 themes, each with rationale + linked req_ids) + section outline (5 sections × 3–5 sub-headings). | Unit test with mocked client: deterministic JSON-fence-tolerant parse (mirror `_loads_lenient` from `deep_research.py`); integration test on one canned RFP. | T1 |
| **T3** | Create `services/proposal_l2_section_agents.py`. Registry of 5 `(slug, system_prompt, builder)` tuples (사업이해, 기술제안, 수행계획, 관리방안, 회사역량). Each agent takes `(ledger, win_themes, outline_for_section)` and returns section markdown ≤ 8K output tokens. | Unit test per agent on a canned ledger fragment; assert deterministic structure (heading + bulleted requirements + 1–2 paragraphs body). | T2 |
| **T4** | Promote `proposal_finalize.finalize_draft` to **L3 Consistency Gate**. Wrap return in a `GateResult`-shaped dataclass (mirror `dr_gates.GateResult`: `name/passed/failures/error`). No prompt change. | Existing `proposal_finalize` tests still pass; new gate-shape test confirms the new contract. | — (parallel to T1–T3) |
| **T5** | Create `services/proposal_l3_compliance.py`. LLM-as-judge: input `(ledger, full_draft_md)` → `GateResult` listing unmet requirements with quoted draft snippets (or `[누락]`). Strict JSON output, fence-tolerant. | Unit test against canned (ledger, draft) pairs covering pass/fail/partial; infra-error path returns `passed=True, error=...`. | T1, T4 |
| **T6** | Create `services/proposal_l3_evaluation.py`. Extract 평가표 from `rfp_extract` output (boilerplate fallback per D3); LLM-as-judge scores draft section coverage vs criteria weights. `GateResult` with per-criterion sub-scores. | Unit test on canned 평가표 + draft; integration test asserts the fallback boilerplate path; gate fires gracefully when 평가표 is genuinely absent. | T4 |
| **T7** | Reshape `services/propose_pipeline.py` into an L0→L1→L2→L3→L4 orchestrator. Step 6 becomes a `ThreadPoolExecutor` fan-out over the 5 agents from T3. Step 7 becomes the 3-gate sequence (Consistency → Compliance → Evaluation). Step 9 hands off to L4 approval. | Existing pipeline integration test (`test_proposal_quality_e2e.py`) rewritten; the new shape produces the same `.hwpx` output for a canned RFP modulo ordering. | T3, T5, T6 |
| **T8** | Extend `listeners/approvals.py` with a W1 approval handler. On `[강제 진행]` re-run propose_pipeline with `ctx["gate_override"]=True`. On `[수정 요청]` capture the user's correction text and feed it back as a constraint for a single L2 re-run. | Listener-level test simulating both button paths; verifies `ctx` mutation reaches the orchestrator. | T7 |
| **T9** | Extend `prompts/capabilities/proposal.py` to expose the new methodology scaffold (W1 system-prompt section) + register the new L2/L3 modules' tool surface. Mode-gated on `KIMBISEO_PROPOSAL_MODE in {autonomous, interactive}`. | Capability-registry characterization tests (the byte-identical golden-fixture suite) pass after fixture regen; tool-name-to-schema dict-equality holds. | T3, T7 |
| **T10** | Update `verify_phase_c.py`-equivalent manual-verification script: `scripts/verify_phase_d.py`. Steps mirror the Phase-C precedent (clean path, dirty-compliance, dirty-evaluation, forced-infra-failure, structural parity). | Script runs end-to-end against a real RFP and produces 4 passing sections + 1 expected fail section. | T7 |
| **T11** | End-to-end against one real TheKIE RFP. HWPX uploaded; gate reports recorded; Notion KMS backup written. | User signs off. | T7–T10 + real RFP |

## 7. Tests (cross-task)

- All new gates use `services/dr_gates.py` conventions: `GateResult` dataclass, fence-tolerant JSON parse, infra-error → `passed=True, error=...`.
- `tests/services/test_propose_pipeline.py` is rewritten to assert layer structure (L0/L1/L2/L3/L4 progress callbacks like W7's `ProgressUpdate`).
- `tests/integration/test_proposal_quality_e2e.py` extended with a gate-failure regeneration loop (one canned RFP that fails Compliance on first pass; orchestrator surfaces `[수정 요청]` → user supplies missing req → second pass passes).
- Performance sanity: total wall-clock for the 5 L2 agents + 3 L3 gates < the current 9-step pipeline's median (`RunBudget` cap = 30 min stays unchanged).

## 8. Open questions for the user (answer before T1)

None blocking. Two soft questions worth confirming:

1. **Block-vs-advisory for W1 gates** — adoption plan §1 + §6 Q1 say block; D6 above mirrors. Confirm if Phase-D-time thinking has shifted toward advisory (e.g. lessons from W7 advisory shipping cleanly).
2. **Real-RFP timing** — T11 needs a real TheKIE RFP. If none exists in the next 1–2 weeks, T11 deferred and T1–T10 ship without empirical verification (acceptable but worse).

## 9. Done definition

Phase D is complete when **all** of these hold:

- Code: 4 new modules created; `propose_pipeline.py` is an orchestrator (not a 9-step linear); `approvals.py` handles the W1 buttons; capability registry exposes the new shape.
- Tests: full suite green in both default and `KIMBISEO_PROPOSAL_MODE=autonomous` modes; per-task acceptance criteria met; `tests/integration/test_proposal_quality_e2e.py` covers gate-failure → regeneration.
- Verification: `scripts/verify_phase_d.py` runs cleanly against a real RFP.
- Docs: `CLAUDE.md` Architecture section updated to mention the W1 L0→L4 shape; `.omc/plans/agentic-framework-adoption.md` §3 Phase D marked SHIPPED with the actual commit range.

## 10. After Phase D

- Phase E gates open: W2 (Competitor) and W3 (Market) are the natural next builds — both share infrastructure (web search, KMS write, methodology layer) with W1 now that the L2-fan-out + L3-gate shape exists as a reusable template.
- The 5 deferred workflows (W4 FRD/Figma, W5 BMC, W6 Patent, W8 Feedback) remain dormant pending real use cases; framework rows already capture them in [.omc/specs/agentic-framework-8-workflows.md](../../../.omc/specs/agentic-framework-8-workflows.md).
