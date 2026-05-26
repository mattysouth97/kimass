"""Tests for services.propose_orchestrator (Phase D — W1 L0–L4, Task T7)."""

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif


# ---------------------------------------------------------------------------
# Layer stubs — these replace the real L1/L2/L3 calls so the orchestrator
# logic is tested in isolation from LLM behaviour.
# ---------------------------------------------------------------------------


def _all_pass_gates(*_, **__):
    from services.dr_gates import GateResult
    return GateResult(name="x", passed=True, failures=[])


def _wire_passing_pipeline(monkeypatch):
    """Monkeypatch every layer function to a deterministic pass."""
    from services import propose_orchestrator as po
    from services.proposal_l1_strategist import StrategyOutput, SectionOutline

    monkeypatch.setattr(po, "strategize",
                        lambda ledger, deck, client=None: StrategyOutput(
                            win_themes=[],
                            section_outlines=[SectionOutline(section_slug=s, headings=["h"])
                                              for s in po.W1_SECTIONS],
                        ))
    monkeypatch.setattr(po, "draft_all_sections_parallel",
                        lambda ledger, strategy, client=None: {s: f"## {s}\n\nbody\n"
                                                               for s in po.W1_SECTIONS})

    from services.dr_gates import GateResult
    monkeypatch.setattr(po, "consistency_gate",
                        lambda md: GateResult(name="consistency", passed=True, failures=[]))
    monkeypatch.setattr(po, "compliance_gate",
                        lambda ledger, md, client=None: GateResult(
                            name="compliance", passed=True, failures=[]))
    monkeypatch.setattr(po, "evaluation_gate",
                        lambda rfp, md, client=None: GateResult(
                            name="evaluation", passed=True, failures=[]))


_SAMPLE_INTAKE = {
    "sections": [
        {"title": "사업 개요", "content": "BEMS 구축"},
        {"title": "평가표", "content": "기술 70 / 가격 30"},
    ],
    "detected_fields": {"발주처": "○○공단"},
}


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_propose_l0_l4_happy_path_returns_full_result_dict(monkeypatch):
    from services.propose_orchestrator import propose_l0_l4
    _wire_passing_pipeline(monkeypatch)
    out = propose_l0_l4(_SAMPLE_INTAKE)
    assert set(out.keys()) >= {
        "ledger", "strategy", "sections", "full_draft_md",
        "gate_results", "blocked", "gate_overrides", "final_md",
    }
    assert out["blocked"] is False
    assert out["final_md"]
    assert len(out["gate_results"]) == 3
    assert all(g.passed for g in out["gate_results"])


def test_propose_l0_l4_full_draft_contains_all_5_w1_sections(monkeypatch):
    from services.propose_orchestrator import propose_l0_l4, W1_SECTIONS
    _wire_passing_pipeline(monkeypatch)
    out = propose_l0_l4(_SAMPLE_INTAKE)
    for slug in W1_SECTIONS:
        assert f"## {slug}" in out["full_draft_md"]


def test_propose_l0_l4_builds_ledger_from_intake(monkeypatch):
    from services.propose_orchestrator import propose_l0_l4
    _wire_passing_pipeline(monkeypatch)
    out = propose_l0_l4(_SAMPLE_INTAKE)
    assert len(out["ledger"].entries) == 2
    assert out["ledger"].detected_fields["발주처"] == "○○공단"


# ---------------------------------------------------------------------------
# Gate blocking
# ---------------------------------------------------------------------------


def test_propose_l0_l4_blocks_when_any_gate_evidence_fails(monkeypatch):
    """A gate with passed=False AND error=None is an evidence finding —
    block the L4 cleanup and report it back."""
    from services import propose_orchestrator as po
    from services.dr_gates import GateResult
    _wire_passing_pipeline(monkeypatch)
    monkeypatch.setattr(po, "compliance_gate",
                        lambda ledger, md, client=None: GateResult(
                            name="compliance", passed=False,
                            failures=["REQ-aaaa: 미충족"]))

    out = po.propose_l0_l4(_SAMPLE_INTAKE)
    assert out["blocked"] is True
    assert out["final_md"] is None
    assert any(g.name == "compliance" and not g.passed for g in out["gate_results"])


def test_propose_l0_l4_infra_failed_gate_does_NOT_block(monkeypatch):
    """A gate with passed=True AND error set is an infra advisory — it
    must not block (mirrors the dr_gates contract)."""
    from services import propose_orchestrator as po
    from services.dr_gates import GateResult
    _wire_passing_pipeline(monkeypatch)
    monkeypatch.setattr(po, "evaluation_gate",
                        lambda rfp, md, client=None: GateResult(
                            name="evaluation", passed=True, failures=[],
                            error="LLM down"))

    out = po.propose_l0_l4(_SAMPLE_INTAKE)
    assert out["blocked"] is False
    assert out["final_md"]


def test_propose_l0_l4_gate_override_allows_l4_to_run_anyway(monkeypatch):
    """ctx['gate_override']=True forces L4 to proceed; overridden gate
    names are recorded for the KMS/audit trail."""
    from services import propose_orchestrator as po
    from services.dr_gates import GateResult
    _wire_passing_pipeline(monkeypatch)
    monkeypatch.setattr(po, "compliance_gate",
                        lambda ledger, md, client=None: GateResult(
                            name="compliance", passed=False,
                            failures=["REQ-aaaa: 미충족"]))
    monkeypatch.setattr(po, "evaluation_gate",
                        lambda rfp, md, client=None: GateResult(
                            name="evaluation", passed=False,
                            failures=["weak 가격 평가"]))

    out = po.propose_l0_l4(_SAMPLE_INTAKE, gate_override=True)
    assert out["blocked"] is False
    assert out["final_md"]
    assert set(out["gate_overrides"]) == {"compliance", "evaluation"}


def test_propose_l0_l4_runs_all_three_gates_in_order(monkeypatch):
    """consistency → compliance → evaluation in this order, every run."""
    from services import propose_orchestrator as po
    _wire_passing_pipeline(monkeypatch)
    out = po.propose_l0_l4(_SAMPLE_INTAKE)
    names = [g.name for g in out["gate_results"]]
    assert names == ["consistency", "compliance", "evaluation"]


# ---------------------------------------------------------------------------
# L4 finalize() interaction
# ---------------------------------------------------------------------------


def test_propose_l0_l4_finalize_raise_post_gate_marks_consistency_failed(monkeypatch):
    """If finalize() raises ProposalFinalizeError AFTER the consistency gate
    passed (e.g. a regex edge case slipped through), the orchestrator
    promotes the failure into the consistency_gate result so the user sees
    the same shape as if the gate had caught it."""
    from services import propose_orchestrator as po
    from services.proposal_finalize import ProposalFinalizeError
    _wire_passing_pipeline(monkeypatch)
    monkeypatch.setattr(po, "finalize",
                        lambda md: (_ for _ in ()).throw(
                            ProposalFinalizeError(["P0 TBD slipped through"])))

    out = po.propose_l0_l4(_SAMPLE_INTAKE)
    assert out["blocked"] is True
    assert out["final_md"] is None
    cg = out["gate_results"][0]
    assert cg.name == "consistency"
    assert cg.passed is False
    assert any("slipped" in f for f in cg.failures)


def test_propose_l0_l4_finalize_infra_error_falls_back_to_raw_draft(monkeypatch):
    """A non-ProposalFinalizeError exception from finalize() shouldn't sink
    the whole run — log and pass the raw draft through."""
    from services import propose_orchestrator as po
    _wire_passing_pipeline(monkeypatch)
    monkeypatch.setattr(po, "finalize",
                        lambda md: (_ for _ in ()).throw(RuntimeError("disk full")))

    out = po.propose_l0_l4(_SAMPLE_INTAKE)
    assert out["blocked"] is False
    assert out["final_md"]
    # The raw (un-cleaned) draft is what came through.
    assert out["final_md"] == out["full_draft_md"]


# ---------------------------------------------------------------------------
# Misc shape
# ---------------------------------------------------------------------------


def test_propose_l0_l4_passes_company_deck_to_strategist(monkeypatch):
    """The company_deck_summary kwarg flows through to strategize()."""
    from services import propose_orchestrator as po
    from services.proposal_l1_strategist import StrategyOutput
    _wire_passing_pipeline(monkeypatch)

    captured = {}

    def spy_strategize(ledger, deck, client=None):
        captured["deck"] = deck
        return StrategyOutput()

    monkeypatch.setattr(po, "strategize", spy_strategize)

    po.propose_l0_l4(_SAMPLE_INTAKE, company_deck_summary="TheKIE 회사소개")
    assert captured["deck"] == "TheKIE 회사소개"


def test_propose_l0_l4_exports_layer_types():
    """__all__ re-exports the load-bearing layer types so downstream callers
    don't need to know which sub-module they live in."""
    from services import propose_orchestrator as po
    for name in ("propose_l0_l4", "GateResult", "LedgerEntry",
                 "RequirementsLedger", "StrategyOutput", "W1_SECTIONS"):
        assert hasattr(po, name)
