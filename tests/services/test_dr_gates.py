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
