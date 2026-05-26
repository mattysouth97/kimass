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


# ---------------------------------------------------------------------------
# strip_unsourced_citations — self-clean pass before the L3 citation gate
# ---------------------------------------------------------------------------


def test_strip_keeps_citations_whose_domain_is_in_sources():
    from services.dr_gates import strip_unsourced_citations
    findings = "EMS 시장이 성장 (출처: example.com)."
    sources = [{"url": "https://example.com/article"}]
    out = strip_unsourced_citations(findings, sources)
    assert "(출처: example.com)" in out
    assert "EMS 시장이 성장" in out


def test_strip_removes_citations_whose_domain_is_not_in_sources():
    from services.dr_gates import strip_unsourced_citations
    findings = "EMS 시장이 성장 (출처: ghost.invalid)."
    sources = [{"url": "https://example.com/article"}]
    out = strip_unsourced_citations(findings, sources)
    assert "ghost.invalid" not in out
    assert "EMS 시장이 성장" in out
    # The trailing period should remain right after the text (no orphan space)
    assert out.rstrip().endswith(".")


def test_strip_multi_domain_citation_keeps_sourced_drops_unsourced():
    from services.dr_gates import strip_unsourced_citations
    findings = "사실 1 (출처: real.com, ghost.invalid)."
    sources = [{"url": "https://real.com/x"}]
    out = strip_unsourced_citations(findings, sources)
    assert "(출처: real.com)" in out
    assert "ghost.invalid" not in out


def test_strip_path_suffixed_citation_normalizes_to_netloc():
    """LLM may emit (출처: domain.com/path); strip should match by netloc."""
    from services.dr_gates import strip_unsourced_citations
    findings = "사실 (출처: example.com/article)."
    sources = [{"url": "https://example.com/somewhere-else"}]
    out = strip_unsourced_citations(findings, sources)
    assert "(출처: example.com)" in out


def test_strip_empty_findings_returns_empty():
    from services.dr_gates import strip_unsourced_citations
    assert strip_unsourced_citations("", []) == ""


def test_contradiction_check_empty_response_returns_passed_true_no_error(monkeypatch):
    """Empty LLM response → treated as 'no contradictions found' (no error spam).

    Regression for the persistent 'contradiction_check infra error: Expecting
    value: line 1 column 1 (char 0)' log line that fired on every production
    deep_research call before Phase C close-out.
    """
    from services import dr_gates

    class _EmptyResp:
        content = [type("B", (), {"text": ""})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _EmptyResp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is True
    assert result.failures == []
    assert result.error is None  # ← no log spam: empty body is no longer an "error"


def test_contradiction_check_handles_fenced_json(monkeypatch):
    """Some models wrap JSON in ```json fences; strip them before parse."""
    from services import dr_gates

    fenced = '```json\n{"conflicts": []}\n```'

    class _Resp:
        content = [type("B", (), {"text": fenced})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _Resp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_strip_then_citation_check_passes_on_mixed_input():
    """The strip + gate composition is the load-bearing contract.

    Simulates the orchestrator's L2-to-L3 transition: synthesis cites one
    real and one hallucinated domain; strip removes the hallucinated one;
    citation_check then sees only the real citation and passes.
    """
    from services.dr_gates import strip_unsourced_citations, citation_check
    findings = "주장 (출처: real.com) (출처: ghost.invalid)."
    sources = [{"url": "https://real.com/x"}]
    cleaned = strip_unsourced_citations(findings, sources)
    result = citation_check(findings=cleaned, sources=sources)
    assert result.passed is True
    assert result.failures == []


def test_domain_of_strips_www_prefix_not_arbitrary_w_chars():
    """Regression: str.lstrip('www.') strips ANY leading run of {w, .} chars,
    so 'weforum.org' was mangled to 'eforum.org'. Only a literal 'www.' prefix
    should be removed."""
    from services.dr_gates import _domain_of
    assert _domain_of("https://www.kpmg.com/report") == "kpmg.com"
    assert _domain_of("https://weforum.org/agenda") == "weforum.org"
    assert _domain_of("https://worldbank.org") == "worldbank.org"


def test_strip_does_not_mangle_w_leading_sourced_domain():
    """A sourced citation to a w-leading domain must survive strip_unsourced_
    citations intact — not be re-emitted with a mangled domain."""
    from services.dr_gates import strip_unsourced_citations
    findings = "2026 전망 (출처: weforum.org)."
    sources = [{"url": "https://weforum.org/agenda"}]
    out = strip_unsourced_citations(findings, sources)
    assert "(출처: weforum.org)" in out
    # The mangled-domain token must NOT appear (note: bare "eforum.org" is a
    # substring of "weforum.org", so assert on the full citation token).
    assert "(출처: eforum.org)" not in out


def test_citation_check_passes_w_leading_domain_when_sourced():
    """citation_check must not flag a w-leading domain as unsourced when its
    URL is in the source list."""
    from services.dr_gates import citation_check
    findings = "사실 (출처: weforum.org)."
    sources = [{"url": "https://weforum.org/agenda", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is True
    assert result.failures == []
