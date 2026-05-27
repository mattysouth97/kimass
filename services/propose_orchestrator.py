"""Phase D — W1 RFP L0→L4 orchestrator (Task T7).

Wires the five layer modules into a single entry point:

  L0 Intake     — services.proposal_data.build_requirements_ledger
  L1 Strategy   — services.proposal_l1_strategist.strategize
  L2 Generation — services.proposal_l2_section_agents.draft_all_sections_parallel
  L3 Verify     — services.proposal_finalize.consistency_gate
                  + services.proposal_l3_compliance.compliance_gate
                  + services.proposal_l3_evaluation.evaluation_gate
  L4 Assembly   — services.proposal_finalize.finalize  (cleanup pass)

NOTE on D7: the Phase D plan said "propose_pipeline.py becomes the orchestrator."
The pragmatic ship-it-in-one-task move is to create this new module alongside
the legacy 931-line propose_pipeline.compose_hwp_draft (which has 17 callers
across the repo). The legacy path stays alive; T9 wires this orchestrator
through prompts/capabilities/proposal.py, and compose_hwp_draft can be
retired in a separate cleanup once T11 verifies the new path against a real
RFP. This satisfies D7's *intent* (the L0–L4 orchestration exists) without
the broad blast radius of a 931-line in-place rewrite.

W1 gates BLOCK by default (per adoption-plan §6 Q1 + decision D6):
- A gate that genuinely failed (passed=False AND error is None) is an
  evidence finding — the result carries `blocked=True` and `final_md=None`.
- `gate_override=True` (set by T8's [강제 진행] Slack button) lets L4 run
  anyway; the orchestrator records which gates were overridden.
- An infra-failed gate (passed=True AND error set) is advisory per the
  dr_gates convention and never blocks.
"""
from __future__ import annotations

import logging
from typing import Any

from services.dr_gates import GateResult
from services.proposal_data import (
    LedgerEntry,
    RequirementsLedger,
    build_requirements_ledger,
)
from services.proposal_finalize import (
    ProposalFinalizeError,
    consistency_gate,
    finalize,
)
from services.proposal_l1_strategist import (
    StrategyOutput,
    W1_SECTIONS,
    strategize,
)
from services.proposal_l2_section_agents import draft_all_sections_parallel
from services.proposal_l3_compliance import compliance_gate
from services.proposal_l3_evaluation import evaluation_gate

log = logging.getLogger(__name__)


def _assemble_full_draft(sections: dict[str, str]) -> str:
    """Concatenate L2 section outputs in canonical W1 order."""
    parts: list[str] = []
    for slug in W1_SECTIONS:
        md = sections.get(slug) or f"## {slug}\n\n[확인 필요]\n"
        parts.append(md.rstrip())
    return "\n\n".join(parts) + "\n"


def _evidence_failures(gates: list[GateResult]) -> list[GateResult]:
    """Gates that returned a real evidence finding (not an infra error)."""
    return [g for g in gates if not g.passed and g.error is None]


def propose_l0_l4(
    intake: dict,
    *,
    company_deck_summary: str = "",
    gate_override: bool = False,
    client: Any = None,
) -> dict:
    """Run the W1 L0→L4 pipeline against an `extract_rfp` intake dict.

    Returns:
        dict with keys:
          - `ledger`             RequirementsLedger
          - `strategy`           StrategyOutput
          - `sections`           dict[slug → markdown]   (raw L2 outputs)
          - `full_draft_md`      str   (sections concatenated in W1 order)
          - `gate_results`       list[GateResult]   (3 gates, in order)
          - `blocked`            bool   (True if any evidence failure and no override)
          - `gate_overrides`     list[str]   (gate names overridden by caller)
          - `final_md`           str | None   (the L4 cleaned markdown — None if blocked)

    `client` is forwarded to L1, L2, and the LLM gates (L3 compliance +
    evaluation). The L3 consistency gate is deterministic and does not use
    the client. Pass a fake to drive deterministic tests.
    """
    # L0 — Intake
    ledger = build_requirements_ledger(intake)

    # L1 — Strategy
    strategy = strategize(ledger, company_deck_summary, client=client)

    # L2 — Generation (fan-out)
    sections = draft_all_sections_parallel(ledger, strategy, client=client)
    full_draft_md = _assemble_full_draft(sections)

    # L3 — Cross-verification (3 gates in order)
    gates: list[GateResult] = [
        consistency_gate(full_draft_md),
        compliance_gate(ledger, full_draft_md, client=client),
        evaluation_gate(intake, full_draft_md, client=client),
    ]

    evidence_fails = _evidence_failures(gates)
    blocked = bool(evidence_fails) and not gate_override
    overridden_names = [g.name for g in evidence_fails] if gate_override and evidence_fails else []

    # L4 — Assembly (the finalize() cleanup pass; real document rendering is
    # a separate concern that T9 wires through the capability registry).
    final_md: str | None = None
    if not blocked:
        try:
            final_md = finalize(full_draft_md)
        except ProposalFinalizeError as e:
            # finalize() also has its own gate-shaped check; if it raises
            # here, treat it as a synchronous consistency-gate fail that
            # the upstream consistency_gate somehow missed (defense-in-depth).
            log.warning("finalize_raised_post_gate err=%s blocking_items=%s",
                        e, list(e.blocking_items))
            gates[0] = GateResult(
                name="consistency",
                passed=False,
                failures=list(e.blocking_items),
            )
            blocked = True if not gate_override else False
            if not blocked:
                final_md = full_draft_md
        except Exception as e:
            log.warning("finalize_infra_error err=%s — passing raw draft through", e)
            final_md = full_draft_md

    return {
        "ledger": ledger,
        "strategy": strategy,
        "sections": sections,
        "full_draft_md": full_draft_md,
        "gate_results": gates,
        "blocked": blocked,
        "gate_overrides": overridden_names,
        "final_md": final_md,
    }


# ---------------------------------------------------------------------------
# propose_and_render — the public successor to propose_pipeline.compose_hwp_draft
#
# Wraps propose_l0_l4 (markdown only) with the existing file-rendering layer
# from propose_pipeline._compose_via_document (pdf/docx/hwpx writers). The
# capability dispatch in prompts/capabilities/proposal.py routes the agent's
# `compose_hwpx_draft` tool here; legacy compose_hwp_draft is no longer reached
# from the bot's primary code path and can be deleted in a future cleanup.
# ---------------------------------------------------------------------------


def _summarize(result: dict) -> str:
    """One-paragraph Korean summary derived from the L0→L4 result."""
    n_req = len(result["ledger"].entries)
    n_themes = len(result["strategy"].win_themes)
    n_sections = len(result["sections"])
    gates_passed = sum(1 for g in result["gate_results"] if g.passed)
    overrides = result.get("gate_overrides") or []
    bits: list[str] = [
        f"요구사항 원장 {n_req}건",
        f"승부 주제 {n_themes}개",
        f"섹션 {n_sections}개",
        f"L3 게이트 {gates_passed}/{len(result['gate_results'])} 통과",
    ]
    if overrides:
        bits.append(f"재정의된 게이트: {', '.join(overrides)}")
    return " · ".join(bits)


def propose_and_render(
    intake: dict,
    *,
    ctx,
    format: str = "pdf",
    company_deck_summary: str = "",
    gate_override: bool = False,
    client: Any = None,
) -> dict:
    """W1 L0→L4 pipeline + document rendering.

    The successor to `services.propose_pipeline.compose_hwp_draft`. Runs the
    five layer modules to produce L4-cleaned markdown, then hands off to the
    existing `_compose_via_document` renderer to produce a pdf/docx/hwpx file.

    Returns a dict matching the legacy caller contract — `output_path`,
    `hwpx_path`, `summary_md`, `phase_timings_ms` — plus the new Phase-D
    fields `gate_results`, `blocked`, `gate_overrides`, `ledger_size`.

    When L3 gates block (and `gate_override=False`), `output_path` is empty
    and `blocked=True` — no document is rendered. The caller is expected to
    surface the L3 findings via the Slack `[강제 진행]` / `[수정 요청]`
    buttons (`listeners.approvals.build_w1_gate_blocked_blocks`) and re-call
    with `gate_override=True` on the user's confirmation.
    """
    import time

    phase_timings: dict[str, int] = {}

    t0 = time.perf_counter()
    result = propose_l0_l4(
        intake,
        company_deck_summary=company_deck_summary,
        gate_override=gate_override,
        client=client,
    )
    phase_timings["l0_l4_ms"] = int((time.perf_counter() - t0) * 1000)

    if result["blocked"]:
        # Caller (the listeners flow + the Slack button handlers) surfaces
        # the gate report via build_w1_gate_blocked_blocks; no file is
        # rendered. Mirrors the propose_l0_l4 contract — final_md is None
        # and we propagate that as a structural signal rather than an
        # exception so the agent's tool call doesn't fault.
        return {
            "output_path": "",
            "hwpx_path": "",
            "summary_md": "L3 게이트 검증 실패로 출력이 보류되었습니다. " + _summarize(result),
            "phase_timings_ms": phase_timings,
            "gate_results": result["gate_results"],
            "blocked": True,
            "gate_overrides": result["gate_overrides"],
            "ledger_size": len(result["ledger"].entries),
            "final_md": None,
        }

    # Reuse the existing file-rendering seam from propose_pipeline.
    # Lazy import keeps the orchestrator load-time cheap and avoids circular
    # imports through proposal_finalize -> dr_gates -> propose_orchestrator.
    from services.propose_pipeline import _compose_via_document

    t1 = time.perf_counter()
    output_file = _compose_via_document(result["final_md"], intake, ctx, format)
    phase_timings["compose_ms"] = int((time.perf_counter() - t1) * 1000)

    return {
        "output_path": str(output_file),
        "hwpx_path": str(output_file),   # legacy alias
        "summary_md": _summarize(result),
        "phase_timings_ms": phase_timings,
        "gate_results": result["gate_results"],
        "blocked": False,
        "gate_overrides": result["gate_overrides"],
        "ledger_size": len(result["ledger"].entries),
        "final_md": result["final_md"],
    }


__all__ = [
    "propose_l0_l4",
    "propose_and_render",
    # Re-exported types so callers don't need to know which sub-module they
    # live in.
    "GateResult",
    "LedgerEntry",
    "RequirementsLedger",
    "StrategyOutput",
    "W1_SECTIONS",
]
