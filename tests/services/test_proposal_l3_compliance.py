"""Tests for services.proposal_l3_compliance (Phase D — W1 L0–L4, Task T5)."""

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


def _sample_ledger():
    from services.proposal_data import build_requirements_ledger
    return build_requirements_ledger({
        "sections": [
            {"title": "사업 개요", "content": "BEMS 시스템 구축"},
            {"title": "기술 요구사항", "content": "IoT 게이트웨이 연동"},
            {"title": "보안 요구사항", "content": "ISO 27001 준수"},
        ],
        "detected_fields": {},
    })


def test_compliance_gate_passes_when_all_requirements_addressed():
    from services.proposal_l3_compliance import compliance_gate
    client = _FakeAnthropic('{"unmet": []}')
    result = compliance_gate(_sample_ledger(), "draft addressing everything", client=client)
    assert result.name == "compliance"
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_compliance_gate_fails_with_unmet_items():
    from services.proposal_l3_compliance import compliance_gate
    payload = (
        '{"unmet": ['
        '{"req_id": "REQ-aaaaaaaa", "requirement": "IoT 게이트웨이 연동",'
        ' "evidence_snippet": "[누락]"},'
        '{"req_id": "REQ-bbbbbbbb", "requirement": "ISO 27001 준수",'
        ' "evidence_snippet": "[누락]"}]}'
    )
    result = compliance_gate(_sample_ledger(), "draft missing two things",
                             client=_FakeAnthropic(payload))
    assert result.passed is False
    assert len(result.failures) == 2
    assert any("REQ-aaaaaaaa" in f for f in result.failures)
    assert any("REQ-bbbbbbbb" in f for f in result.failures)
    assert all("[누락]" in f for f in result.failures)


def test_compliance_gate_tolerates_fenced_json():
    from services.proposal_l3_compliance import compliance_gate
    fenced = '```json\n{"unmet": []}\n```'
    result = compliance_gate(_sample_ledger(), "draft", client=_FakeAnthropic(fenced))
    assert result.passed is True
    assert result.error is None


def test_compliance_gate_malformed_json_returns_advisory_pass():
    from services.proposal_l3_compliance import compliance_gate
    result = compliance_gate(_sample_ledger(), "draft", client=_FakeAnthropic("not json"))
    assert result.passed is True
    assert result.error is not None
    assert result.failures == []


def test_compliance_gate_empty_response_treated_as_pass():
    """Empty model body → no findings reported, treat as compliance pass.
    Mirrors services.dr_gates.contradiction_check empty-body handling."""
    from services.proposal_l3_compliance import compliance_gate
    result = compliance_gate(_sample_ledger(), "draft", client=_FakeAnthropic(""))
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_compliance_gate_llm_infra_error_returns_advisory_pass():
    from services.proposal_l3_compliance import compliance_gate

    class _Boom:
        @property
        def messages(self): return self
        def create(self, **kw): raise RuntimeError("network down")

    result = compliance_gate(_sample_ledger(), "draft", client=_Boom())
    assert result.passed is True
    assert "network down" in (result.error or "")


def test_compliance_gate_serializes_ledger_into_user_message():
    from services.proposal_l3_compliance import compliance_gate

    calls = []

    class _Spy:
        def __init__(self):
            self.messages = self
        def create(self, **kw):
            calls.append(kw)
            block = type("B", (), {"text": '{"unmet": []}'})()
            return type("R", (), {"content": [block]})()

    spy = _Spy()
    compliance_gate(_sample_ledger(), "draft text", client=spy)
    user_msg = calls[0]["messages"][0]["content"]
    assert "REQ-" in user_msg
    assert "BEMS 시스템 구축" in user_msg
    assert "draft text" in user_msg


def test_compliance_gate_skips_non_dict_unmet_items():
    from services.proposal_l3_compliance import compliance_gate
    payload = (
        '{"unmet": ['
        '{"req_id": "REQ-aa", "requirement": "r1", "evidence_snippet": "x"},'
        '"garbage",'
        'null,'
        '{"req_id": "REQ-bb", "requirement": "r2", "evidence_snippet": "[누락]"}]}'
    )
    result = compliance_gate(_sample_ledger(), "draft", client=_FakeAnthropic(payload))
    assert result.passed is False
    assert len(result.failures) == 2  # only the two valid items


def test_compliance_gate_returns_GateResult_type():
    from services.dr_gates import GateResult
    from services.proposal_l3_compliance import compliance_gate
    result = compliance_gate(_sample_ledger(), "draft", client=_FakeAnthropic('{"unmet": []}'))
    assert isinstance(result, GateResult)
