"""Tests for L3 advisory gates (citation, contradiction)."""

import os
import pytest


def test_gate_result_dataclass_shape():
    from services.dr_gates import GateResult
    g = GateResult(name="citation", passed=True, failures=[], error=None)
    assert g.name == "citation"
    assert g.passed is True
    assert g.failures == []
    assert g.error is None


def test_force_error_env_flag_returns_passed_true_with_error(monkeypatch):
    """KIMBISEO_DR_GATE_FORCE_ERROR=citation → citation_check returns passed=True + error set.

    Advisory contract: gate infra failure must NEVER block; the L4 KMS write proceeds.
    """
    monkeypatch.setenv("KIMBISEO_DR_GATE_FORCE_ERROR", "citation")
    from services.dr_gates import citation_check

    result = citation_check(findings="ignored", sources=[])
    assert result.passed is True
    assert result.error is not None
    assert "force_error" in result.error.lower()


def test_citation_check_passes_when_all_citations_have_sources():
    from services.dr_gates import citation_check
    findings = "BEMS 시장은 성장 중 (출처: example.com)"
    sources = [{"url": "https://example.com/article", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_citation_check_fails_when_citation_has_no_source():
    from services.dr_gates import citation_check
    findings = "사실 1 (출처: trusted.com). 사실 2 (출처: ghost.net)."
    sources = [{"url": "https://trusted.com/x", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is False
    assert "ghost.net" in result.failures
    assert result.error is None


def test_citation_check_empty_findings_passes():
    """Nothing to check → no failures (passed=True)."""
    from services.dr_gates import citation_check
    result = citation_check(findings="", sources=[])
    assert result.passed is True


def test_citation_check_handles_citation_with_path_component():
    """LLM may emit (출처: domain.com/path) instead of bare domain — normalize before lookup."""
    from services.dr_gates import citation_check
    findings = "사실 (출처: example.com/article)."
    sources = [{"url": "https://example.com/somewhere-else", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is True
    assert result.failures == []


def test_contradiction_check_passes_when_llm_returns_empty_conflicts(monkeypatch):
    """Clean findings → LLM returns {"conflicts":[]} → passed=True."""
    from services import dr_gates

    class _FakeResp:
        content = [type("B", (), {"text": '{"conflicts": []}'})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[{"url": "https://a.com"}])
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_contradiction_check_fails_with_conflicts_from_llm(monkeypatch):
    from services import dr_gates

    payload = (
        '{"conflicts": ['
        '{"summary": "Source A says X, Source B says not-X",'
        ' "source_a": "https://a.com", "source_b": "https://b.com"}]}'
    )

    class _FakeResp:
        content = [type("B", (), {"text": payload})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is False
    assert len(result.failures) == 1
    assert "Source A says X" in result.failures[0]


def test_contradiction_check_llm_error_returns_passed_true_with_error(monkeypatch):
    """Advisory contract — LLM failure does NOT block."""
    from services import dr_gates

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("network down")

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is True  # ← advisory: do not block
    assert result.error is not None
    assert "network down" in result.error
