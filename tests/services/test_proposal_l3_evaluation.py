"""Tests for services.proposal_l3_evaluation (Phase D — W1 L0–L4, Task T6)."""

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif


class _FakeAnthropic:
    """Stand-in Anthropic client returning a fixed text block."""

    def __init__(self, text):
        self._text = text
        self.messages = self

    def create(self, **kwargs):
        block = type("Block", (), {"text": self._text})()
        return type("Resp", (), {"content": [block]})()


_RFP_WITH_EVAL_TABLE = {
    "sections": [
        {"title": "사업 개요", "content": "BEMS 구축"},
        {"title": "평가표", "content": "기술 평가: 70점\n가격 평가: 30점"},
    ],
    "detected_fields": {},
}

_RFP_WITHOUT_EVAL_TABLE = {
    "sections": [
        {"title": "사업 개요", "content": "BEMS 구축"},
    ],
    "detected_fields": {},
}


def test_evaluation_gate_passes_when_total_score_above_threshold():
    from services.proposal_l3_evaluation import evaluation_gate
    payload = (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 0.7, "coverage": 0.9, "evidence_snippet": "기술 섹션 충실"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.7, "evidence_snippet": "가격 명시"}],'
        ' "used_boilerplate": false}'
    )
    # Weighted = 0.7*0.9 + 0.3*0.7 = 0.84 → passes 0.6 threshold; all >= 0.5.
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_FakeAnthropic(payload))
    assert result.name == "evaluation"
    assert result.passed is True
    assert result.failures == []


def test_evaluation_gate_fails_when_any_criterion_below_low_cutoff():
    from services.proposal_l3_evaluation import evaluation_gate
    payload = (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 0.7, "coverage": 0.8, "evidence_snippet": "ok"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.2, "evidence_snippet": "[누락]"}],'
        ' "used_boilerplate": false}'
    )
    # Weighted = 0.7*0.8 + 0.3*0.2 = 0.62 ≥ 0.6 BUT 가격 < 0.5 cutoff → fail.
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_FakeAnthropic(payload))
    assert result.passed is False
    assert any("가격 평가" in f for f in result.failures)
    assert any("[누락]" in f for f in result.failures)


def test_evaluation_gate_fails_when_weighted_total_below_threshold():
    from services.proposal_l3_evaluation import evaluation_gate
    payload = (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 0.7, "coverage": 0.6, "evidence_snippet": "약함"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.5, "evidence_snippet": "보통"}],'
        ' "used_boilerplate": false}'
    )
    # Weighted = 0.7*0.6 + 0.3*0.5 = 0.57 < 0.6 → fail (even though both >= 0.5 cutoff).
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_FakeAnthropic(payload))
    assert result.passed is False
    assert len(result.failures) >= 1


def test_evaluation_gate_boilerplate_fallback_when_no_eval_table(monkeypatch):
    """When no parseable 평가표 in the RFP, the gate must still report — the
    model is expected to use boilerplate (70/30) and set used_boilerplate=true."""
    from services.proposal_l3_evaluation import evaluation_gate
    payload = (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 0.7, "coverage": 0.9, "evidence_snippet": "ok"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8, "evidence_snippet": "ok"}],'
        ' "used_boilerplate": true}'
    )
    result = evaluation_gate(_RFP_WITHOUT_EVAL_TABLE, "draft", client=_FakeAnthropic(payload))
    assert result.passed is True


def test_evaluation_gate_no_criteria_in_response_substitutes_boilerplate_zero_coverage():
    """If the model returns zero criteria, the gate fabricates the boilerplate
    criteria with coverage=0 — pass=False, failures list the boilerplate."""
    from services.proposal_l3_evaluation import evaluation_gate, BOILERPLATE_CRITERIA
    result = evaluation_gate(_RFP_WITHOUT_EVAL_TABLE, "draft",
                             client=_FakeAnthropic('{"criteria": []}'))
    assert result.passed is False
    # Both boilerplate criterion names appear in failures.
    names_in_failures = " ".join(result.failures)
    for name, _w in BOILERPLATE_CRITERIA:
        assert name in names_in_failures


def test_evaluation_gate_tolerates_fenced_json():
    from services.proposal_l3_evaluation import evaluation_gate
    fenced = (
        '```json\n'
        '{"criteria": [{"name": "기술 평가", "weight": 0.7, "coverage": 0.9,'
        ' "evidence_snippet": "ok"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8,'
        ' "evidence_snippet": "ok"}], "used_boilerplate": false}\n```'
    )
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_FakeAnthropic(fenced))
    assert result.passed is True


def test_evaluation_gate_malformed_json_returns_advisory_pass():
    from services.proposal_l3_evaluation import evaluation_gate
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft",
                             client=_FakeAnthropic("not json"))
    assert result.passed is True
    assert result.error is not None


def test_evaluation_gate_llm_infra_error_returns_advisory_pass():
    from services.proposal_l3_evaluation import evaluation_gate

    class _Boom:
        @property
        def messages(self): return self
        def create(self, **kw): raise RuntimeError("network down")

    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_Boom())
    assert result.passed is True
    assert "network down" in (result.error or "")


def test_evaluation_gate_clamps_weight_and_coverage_to_unit_interval():
    """Model occasionally emits weight/coverage outside [0,1]; the gate must
    clamp rather than producing wild weighted totals."""
    from services.proposal_l3_evaluation import evaluation_gate
    payload = (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 1.5, "coverage": 1.2, "evidence_snippet": "ok"},'
        '{"name": "가격 평가", "weight": -0.1, "coverage": 0.9, "evidence_snippet": "ok"}],'
        ' "used_boilerplate": false}'
    )
    # After clamping: weights become (1.0, 0.0), coverage (1.0, 0.9).
    # Weighted = 1.0*1.0 + 0.0*0.9 = 1.0 ≥ 0.6; all coverage ≥ 0.5 → pass.
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft", client=_FakeAnthropic(payload))
    assert result.passed is True


def test_evaluation_gate_returns_GateResult_type():
    from services.dr_gates import GateResult
    from services.proposal_l3_evaluation import evaluation_gate
    result = evaluation_gate(_RFP_WITH_EVAL_TABLE, "draft",
                             client=_FakeAnthropic('{"criteria": []}'))
    assert isinstance(result, GateResult)
