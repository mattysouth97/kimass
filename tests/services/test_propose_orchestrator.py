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
    for name in ("propose_l0_l4", "propose_and_render",
                 "GateResult", "LedgerEntry",
                 "RequirementsLedger", "StrategyOutput", "W1_SECTIONS"):
        assert hasattr(po, name)


# ---------------------------------------------------------------------------
# propose_and_render — the public successor to compose_hwp_draft
# ---------------------------------------------------------------------------


def _fake_l0_l4_result(blocked=False, gate_overrides=None):
    """Build a propose_l0_l4-shaped result dict for stubbing."""
    from services.dr_gates import GateResult
    from services.proposal_data import build_requirements_ledger
    from services.proposal_l1_strategist import StrategyOutput
    ledger = build_requirements_ledger({
        "sections": [{"title": "사업 개요", "content": "x"}, {"title": "기술", "content": "y"}],
        "detected_fields": {},
    })
    return {
        "ledger": ledger,
        "strategy": StrategyOutput(win_themes=[], section_outlines=[]),
        "sections": {s: f"## {s}\n\nbody\n" for s in ("사업이해", "기술제안", "수행계획", "관리방안", "회사역량")},
        "full_draft_md": "draft markdown",
        "gate_results": [
            GateResult(name="consistency", passed=True, failures=[]),
            GateResult(name="compliance", passed=True, failures=[]),
            GateResult(name="evaluation", passed=True, failures=[]),
        ],
        "blocked": blocked,
        "gate_overrides": list(gate_overrides or []),
        "final_md": None if blocked else "## 최종\n\n본문\n",
    }


def _fake_ctx():
    """Minimal stand-in for RunContext — only the attributes propose_and_render
    forwards into _compose_via_document need to exist."""
    from unittest.mock import MagicMock
    return MagicMock()


def test_propose_and_render_happy_path_returns_legacy_shape(monkeypatch, tmp_path):
    from services import propose_orchestrator as po
    monkeypatch.setattr(po, "propose_l0_l4",
                        lambda intake, **kw: _fake_l0_l4_result())
    # _compose_via_document lives in propose_pipeline; stub it via the lazy
    # import seam used inside propose_and_render.
    import services.propose_pipeline as pp
    out_file = tmp_path / "proposal.pdf"
    out_file.write_bytes(b"%PDF-1.4\nfake\n")
    monkeypatch.setattr(pp, "_compose_via_document",
                        lambda md, intake, ctx, format: out_file)

    result = po.propose_and_render({"sections": []}, ctx=_fake_ctx(), format="pdf")

    # Legacy-shape keys.
    assert result["output_path"] == str(out_file)
    assert result["hwpx_path"] == str(out_file)
    assert result["summary_md"]
    assert "phase_timings_ms" in result and isinstance(result["phase_timings_ms"], dict)
    assert "l0_l4_ms" in result["phase_timings_ms"]
    assert "compose_ms" in result["phase_timings_ms"]
    # Phase-D additions.
    assert result["blocked"] is False
    assert result["gate_overrides"] == []
    assert result["ledger_size"] == 2
    assert len(result["gate_results"]) == 3


def test_propose_and_render_blocked_returns_no_file(monkeypatch):
    """When propose_l0_l4 reports blocked, no file is rendered and the
    output_path is empty so the caller can surface the gate-block UI."""
    from services import propose_orchestrator as po
    monkeypatch.setattr(po, "propose_l0_l4",
                        lambda intake, **kw: _fake_l0_l4_result(blocked=True))
    # _compose_via_document MUST NOT be called when blocked.
    import services.propose_pipeline as pp
    called = {"n": 0}

    def boom(*a, **kw):
        called["n"] += 1
        raise AssertionError("renderer must not run when blocked")

    monkeypatch.setattr(pp, "_compose_via_document", boom)

    result = po.propose_and_render({"sections": []}, ctx=_fake_ctx())
    assert result["blocked"] is True
    assert result["output_path"] == ""
    assert result["hwpx_path"] == ""
    assert result["final_md"] is None
    assert called["n"] == 0
    assert "L3 게이트 검증 실패" in result["summary_md"]


def test_propose_and_render_propagates_kwargs_to_l0_l4(monkeypatch, tmp_path):
    """company_deck_summary, gate_override, client all flow through."""
    from services import propose_orchestrator as po
    captured = {}

    def spy(intake, **kw):
        captured.update(kw)
        return _fake_l0_l4_result(gate_overrides=["compliance"] if kw.get("gate_override") else [])

    monkeypatch.setattr(po, "propose_l0_l4", spy)
    import services.propose_pipeline as pp
    monkeypatch.setattr(pp, "_compose_via_document",
                        lambda md, intake, ctx, format: tmp_path / "p.pdf")

    fake_client = object()
    result = po.propose_and_render(
        {"sections": []},
        ctx=_fake_ctx(),
        format="docx",
        company_deck_summary="회사소개 텍스트",
        gate_override=True,
        client=fake_client,
    )
    assert captured["company_deck_summary"] == "회사소개 텍스트"
    assert captured["gate_override"] is True
    assert captured["client"] is fake_client
    assert result["gate_overrides"] == ["compliance"]


def test_propose_and_render_format_routes_to_compose_via_document(monkeypatch, tmp_path):
    """The `format` argument propagates verbatim into _compose_via_document."""
    from services import propose_orchestrator as po
    monkeypatch.setattr(po, "propose_l0_l4",
                        lambda intake, **kw: _fake_l0_l4_result())
    import services.propose_pipeline as pp
    seen_formats = []

    def spy_render(md, intake, ctx, format):
        seen_formats.append(format)
        return tmp_path / f"out.{format}"

    monkeypatch.setattr(pp, "_compose_via_document", spy_render)

    for fmt in ("pdf", "docx", "hwpx"):
        po.propose_and_render({"sections": []}, ctx=_fake_ctx(), format=fmt)
    assert seen_formats == ["pdf", "docx", "hwpx"]


def test_propose_and_render_summary_md_mentions_metrics(monkeypatch, tmp_path):
    """summary_md is a short Korean diagnostic — must include key counts."""
    from services import propose_orchestrator as po
    monkeypatch.setattr(po, "propose_l0_l4",
                        lambda intake, **kw: _fake_l0_l4_result())
    import services.propose_pipeline as pp
    monkeypatch.setattr(pp, "_compose_via_document",
                        lambda md, intake, ctx, format: tmp_path / "p.pdf")

    summary = po.propose_and_render({"sections": []}, ctx=_fake_ctx())["summary_md"]
    assert "요구사항 원장" in summary
    assert "L3 게이트" in summary
    assert "통과" in summary


def test_capability_dispatch_now_routes_to_propose_and_render(monkeypatch):
    """The bot's capability dispatch must call propose_and_render — not the
    legacy compose_hwp_draft. This is the "retirement" that #2 ships."""
    from config import Config
    from prompts.capabilities import proposal as proposal_cap
    from services.run_budget import RunBudget
    from services.run_context import RunContext

    captured = {}
    from services import propose_orchestrator as po

    def fake_render(intake, **kw):
        captured["called"] = True
        return {"output_path": "/tmp/x.pdf", "blocked": False}

    monkeypatch.setattr(po, "propose_and_render", fake_render)
    # Also stub legacy so a regression (dispatch still calls it) is loud.
    from services import propose_pipeline as pp
    monkeypatch.setattr(pp, "compose_hwp_draft",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError(
                            "capability dispatch must NOT call legacy compose_hwp_draft")))

    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    ctx = RunContext(thread_ts="t", channel_id="C1", slack_client=object(), budget=RunBudget())
    dispatch = cap.dispatch_factory(ctx)
    result = dispatch["compose_hwpx_draft"]({"intake": {"sections": []}, "format": "pdf"})
    assert captured.get("called") is True
    assert result["output_path"] == "/tmp/x.pdf"
