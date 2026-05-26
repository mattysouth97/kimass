"""Tests for services.proposal_finalize — Workstream A of the proposal
quality upgrade: strip [src: ...] citation tokens, convert (... · TBD)
markers to natural Korean, and hard-gate on unresolved P0 TBDs.

See .omc/plans/proposal-quality-upgrade.md Phase 1.
"""

import os

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif

from services.proposal_finalize import (
    ProposalFinalizeError,
    assert_no_p0_tbd,
    classify_tbd_priority,
    convert_tbd_markers,
    finalize,
    strip_analyst_fill_blocks,
    strip_citation_tokens,
)


# ---------------------------------------------------------------------------
# strip_citation_tokens
# ---------------------------------------------------------------------------

class TestStripCitationTokens:
    def test_removes_each_token_kind(self):
        for tok in (
            "[src: deck#slide-12]",
            "[src: intake]",
            "[src: reference#p-34]",
            "[src: tender#line-5]",
            "[src:intake]",  # no space
        ):
            assert tok not in strip_citation_tokens(f"앞 {tok} 뒤")

    def test_removes_multiple_tokens_in_one_string(self):
        md = "LoRaWAN 센서 [src: deck#slide-12] 실시간 모니터링 [src: intake] 구현."
        out = strip_citation_tokens(md)
        assert "[src:" not in out
        assert "LoRaWAN 센서" in out and "구현." in out

    def test_collapses_whitespace_and_fixes_space_before_punct(self):
        # token before a period must not leave " ."
        out = strip_citation_tokens("실시간 모니터링 구현 [src: deck#slide-12].")
        assert out == "실시간 모니터링 구현."
        # token mid-sentence must not leave a double space
        out2 = strip_citation_tokens("센서 수량은 [src: intake] 향후 확정")
        assert "  " not in out2
        assert out2 == "센서 수량은 향후 확정"

    def test_text_without_tokens_unchanged(self):
        md = "## 사업 개요\n\n본 사업은 BEMS 구축 사업입니다."
        assert strip_citation_tokens(md) == md

    def test_empty_string(self):
        assert strip_citation_tokens("") == ""


# ---------------------------------------------------------------------------
# convert_tbd_markers
# ---------------------------------------------------------------------------

class TestConvertTbdMarkers:
    def test_roadmap_table_conversions(self):
        cases = {
            "센서는 (현장 조사 후 확정 예정 · TBD)입니다.":
                "현장 실사 결과를 반영하여 최종 산정 예정",
            "연동은 (SCADA 제조사/버전 확정 후 보완 · TBD) 합니다.":
                "기존 시스템 사양 확인 후 세부 연동방안 확정",
            "비용은 (단가 협의 필요 · TBD)으로 둡니다.":
                "발주처 협의를 통해 결정",
        }
        for src, expected in cases.items():
            out = convert_tbd_markers(src)
            assert expected in out
            assert "TBD" not in out

    def test_unknown_phrasing_uses_generic_fallback(self):
        out = convert_tbd_markers("기타 항목은 (추후 정의 필요 · TBD)입니다.")
        assert "TBD" not in out
        assert "발주처 협의를 통해 확정" in out

    def test_no_tbd_unchanged(self):
        md = "본문에 TBD 마커가 전혀 없습니다."
        # NOTE: bare 'TBD' not in (... · TBD) form is left for finalize() to flag
        assert convert_tbd_markers(md) == md


# ---------------------------------------------------------------------------
# strip_analyst_fill_blocks — `> **ANALYST FILL:** ...` is a third internal
# marker class (the citation linter's _is_structural() recognises it). It
# must not reach the 발주처 either.
# ---------------------------------------------------------------------------

class TestStripAnalystFillBlocks:
    def test_converts_block_to_plain_prose(self):
        md = "## 수행 계획\n\n> **ANALYST FILL:** 단계별 추진 전략 서술 필요\n\n다음 문단."
        out = strip_analyst_fill_blocks(md)
        assert "ANALYST FILL" not in out
        assert "단계별 추진 전략 서술 필요" in out  # inner plan text kept
        assert not out.splitlines()[2].lstrip().startswith(">")  # blockquote gone

    def test_text_without_block_unchanged(self):
        md = "## 일반 본문\n\n블록쿼트가 없는 평범한 문단입니다."
        assert strip_analyst_fill_blocks(md) == md


# ---------------------------------------------------------------------------
# classify_tbd_priority + assert_no_p0_tbd
# ---------------------------------------------------------------------------

class TestTbdPriority:
    def test_budget_paragraph_tbd_is_p0(self):
        md = "## 가격 제안\n\n총 예산은 (단가 협의 필요 · TBD) 규모로 추정됩니다."
        p0 = classify_tbd_priority(md)
        assert len(p0) == 1
        assert "TBD" in p0[0]["marker"]

    def test_non_budget_tbd_is_not_p0(self):
        md = "## 추진 방안\n\n센서 배치는 (현장 조사 후 확정 예정 · TBD)입니다."
        assert classify_tbd_priority(md) == []

    def test_assert_raises_on_p0(self):
        md = "예산 항목: (단가 협의 필요 · TBD)"
        with pytest.raises(ProposalFinalizeError) as exc:
            assert_no_p0_tbd(md)
        assert exc.value.blocking_items  # non-empty
        assert "TBD" in str(exc.value)

    def test_assert_passes_when_only_non_p0(self):
        md = "센서 배치는 (현장 조사 후 확정 예정 · TBD)입니다."
        assert_no_p0_tbd(md)  # must not raise

    def test_assert_passes_when_no_tbd(self):
        assert_no_p0_tbd("깨끗한 본문입니다.")  # must not raise


# ---------------------------------------------------------------------------
# finalize (end-to-end)
# ---------------------------------------------------------------------------

class TestFinalize:
    def test_strips_tokens_and_converts_non_p0_tbd(self):
        md = (
            "## 추진 방안\n\n"
            "LoRaWAN 센서 네트워크 [src: deck#slide-12] 구현. "
            "센서 배치는 (현장 조사 후 확정 예정 · TBD) [src: intake] 입니다."
        )
        out = finalize(md)
        assert "[src:" not in out
        assert "TBD" not in out
        assert "현장 실사 결과를 반영하여 최종 산정 예정" in out

    def test_raises_on_unresolved_p0_tbd(self):
        md = "## 가격 제안\n\n총 예산은 (단가 협의 필요 · TBD) 규모입니다 [src: intake]."
        with pytest.raises(ProposalFinalizeError):
            finalize(md)

    def test_p0_gate_fires_before_conversion_erases_marker(self):
        # The P0 gate MUST run before convert_tbd_markers (which removes the
        # '· TBD' marker). If ordering were wrong, this would silently pass.
        md = "예산은 (단가 협의 필요 · TBD)"
        with pytest.raises(ProposalFinalizeError):
            finalize(md)

    def test_raises_on_unrecognized_tbd_format(self):
        # A bare 'TBD' not in (... · TBD) form is a format the converter does
        # not know — finalize must fail loud, not ship 'TBD' to the client.
        md = "## 개요\n\n세부 일정은 TBD — 분석가 확인 예정."
        with pytest.raises(ProposalFinalizeError):
            finalize(md)

    def test_clean_draft_passes_through(self):
        md = "## 사업 개요\n\n본 사업은 에너지 관리 플랫폼 구축 사업입니다."
        assert finalize(md) == md

    def test_strips_analyst_fill_block(self):
        md = (
            "## 수행 계획\n\n"
            "> **ANALYST FILL:** 추진 전략 보완 필요\n\n"
            "정상 문단입니다 [src: reference#p-3]."
        )
        out = finalize(md)
        assert "ANALYST FILL" not in out
        assert "[src:" not in out
        assert "추진 전략 보완 필요" in out


# ---------------------------------------------------------------------------
# ProposalFinalizeError
# ---------------------------------------------------------------------------

class TestProposalFinalizeError:
    def test_carries_blocking_items_and_korean_message(self):
        err = ProposalFinalizeError(["예산 항목 미해결", "단가 미정"])
        assert err.blocking_items == ["예산 항목 미해결", "단가 미정"]
        msg = str(err)
        assert "2" in msg  # count
        assert "제출 차단" in msg or "최종화 실패" in msg


# ---------------------------------------------------------------------------
# L3 Consistency Gate (Phase D — W1 L0–L4, Task T4)
# ---------------------------------------------------------------------------


def test_consistency_gate_returns_dr_gates_GateResult_type():
    from services.dr_gates import GateResult
    from services.proposal_finalize import consistency_gate
    result = consistency_gate("# 깨끗한 문서\n\n본문")
    assert isinstance(result, GateResult)
    assert result.name == "consistency"


def test_consistency_gate_passes_on_clean_draft():
    from services.proposal_finalize import consistency_gate
    clean = "# 제안서\n\n## 1장 사업이해\n\n본 사업은 ... 입니다."
    result = consistency_gate(clean)
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_consistency_gate_fails_on_p0_tbd():
    """A TBD in a budget/price paragraph blocks the build."""
    from services.proposal_finalize import consistency_gate
    draft = "## 예산\n\n총 예산은 (단가 협의 후 확정 · TBD) 산정 예정.\n"
    result = consistency_gate(draft)
    assert result.passed is False
    assert result.failures
    # Each failure carries paragraph context (the P0 keyword shows up).
    assert any(("예산" in f) or ("단가" in f) for f in result.failures)


def test_consistency_gate_fails_on_leftover_bare_TBD():
    """A bare 'TBD' (not paren-wrapped) is a flag-loud failure."""
    from services.proposal_finalize import consistency_gate
    draft = "## 일정\n\n착수일은 TBD.\n"
    result = consistency_gate(draft)
    assert result.passed is False
    assert any("TBD" in f for f in result.failures)


def test_consistency_gate_infra_error_returns_advisory_pass(monkeypatch):
    """Per the dr_gates convention: an infra-level failure (not an evidence
    finding) returns passed=True with error set — gates don't block on
    programming-level bugs."""
    from services import proposal_finalize as pf

    def boom(_md):
        raise RuntimeError("internal disk full")

    monkeypatch.setattr(pf, "finalize", boom)
    result = pf.consistency_gate("anything")
    assert result.passed is True
    assert result.error is not None
    assert "disk full" in result.error
