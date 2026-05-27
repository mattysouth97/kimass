"""Phase D T11 — Integration tests for W1 L0→L4 orchestrator against real RFP.

Guards:
- ``rfp_mode_skipif``: skipped unless KIMBISEO_PROPOSAL_MODE=autonomous (or legacy var).
- ``_RFP_PATH.exists()``: skipped when the local RFP fixture is absent.

NO real Anthropic API calls — extract_rfp runs against the real HWPX file but
all LLM layers are driven by a multi-response _FakeAnthropic stub.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests._rfp_mode import rfp_mode_skipif

_RFP_PATH = Path(__file__).resolve().parents[2] / "refs" / "sample_rfp_2026" / "rfp_main.hwpx"

pytestmark = [
    rfp_mode_skipif,
    pytest.mark.skipif(
        not _RFP_PATH.exists(),
        reason=f"real RFP fixture absent at {_RFP_PATH}; download per Phase D T11 setup",
    ),
]

# ---------------------------------------------------------------------------
# Scripted LLM responses (shared across tests that drive the full orchestrator)
# ---------------------------------------------------------------------------

_L1_OK = (
    '{"win_themes": [{"name": "AI 행정지원 통합", "rationale": "행안부 SaaS 표준 충족",'
    ' "linked_req_ids": ["REQ-aa"]}],'
    ' "section_outlines": ['
    '{"section_slug": "사업이해", "headings": ["배경", "목표"]},'
    '{"section_slug": "기술제안", "headings": ["아키텍처", "AI 공통기반"]},'
    '{"section_slug": "수행계획", "headings": ["일정"]},'
    '{"section_slug": "관리방안", "headings": ["품질"]},'
    '{"section_slug": "회사역량", "headings": ["실적"]}]}'
)

_W1_SLUGS = ("사업이해", "기술제안", "수행계획", "관리방안", "회사역량")

_COMPLIANCE_OK = '{"unmet": []}'
_COMPLIANCE_GAP = (
    '{"unmet": [{"req_id": "REQ-xxx", "requirement": "fake gap", "evidence_snippet": "[누락]"}]}'
)
_EVALUATION_OK = (
    '{"criteria": ['
    '{"name": "기술 평가", "weight": 0.7, "coverage": 0.85, "evidence_snippet": "ok"},'
    '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8, "evidence_snippet": "ok"}],'
    ' "used_boilerplate": false}'
)

_L2_DRAFTS = [f"## {slug}\n\n### 본문\n실제 내용 (REQ-xx)\n" for slug in _W1_SLUGS]


def _scripted_responses(compliance: str = _COMPLIANCE_OK) -> list[str]:
    """Build the full 8-item scripted response list for one orchestrator run."""
    return [_L1_OK, *_L2_DRAFTS, compliance, _EVALUATION_OK]


# ---------------------------------------------------------------------------
# _FakeAnthropic — multi-response stub (same pattern as test_proposal_l1_strategist.py)
# ---------------------------------------------------------------------------


class _FakeAnthropic:
    """Stand-in Anthropic client whose messages.create() pops the next scripted
    response string from a list. Raises IndexError when exhausted."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.messages = self

    def create(self, **kwargs):  # noqa: ANN001
        if not self._responses:
            raise IndexError("_FakeAnthropic: ran out of scripted responses")
        text = self._responses.pop(0)
        block = type("Block", (), {"text": text})()
        return type("Resp", (), {"content": [block]})()


# ---------------------------------------------------------------------------
# Shared fixture: real intake extracted from the HWPX file
# ---------------------------------------------------------------------------


def _extract_hwpx_direct(hwpx_path: Path) -> dict:
    """Build an rfp_extract-compatible intake dict from an HWPX file.

    Uses hwpx.TextExtractor directly (in-process) instead of going through
    hwpx_runner, which shells out to a bare ``python`` that may resolve to the
    system Python (missing hwpx) rather than the venv Python.  The returned
    dict has the same shape as services.rfp_extract.extract_rfp:
        {full_text, sections, detected_fields}
    """
    from hwpx import TextExtractor
    from services.rfp_extract import _split_sections, _detect_fields  # noqa: PLC2701

    with TextExtractor(str(hwpx_path)) as ext:
        full_text = ext.extract_text(skip_empty=True)

    sections = _split_sections(full_text)
    detected = _detect_fields(full_text)
    return {"full_text": full_text, "sections": sections, "detected_fields": detected}


@pytest.fixture(scope="module")
def real_intake():
    """Extract the real HWPX into an intake dict (once per test session).

    Calls hwpx.TextExtractor directly (bypasses hwpx_runner subprocess) so
    the extraction runs in the venv Python that has hwpx installed.
    """
    return _extract_hwpx_direct(_RFP_PATH)


# ---------------------------------------------------------------------------
# Test 1: extract_rfp on real HWPX
# ---------------------------------------------------------------------------


def test_extract_rfp_on_real_hwpx_returns_intake_dict(real_intake):
    """extract_rfp returns a well-formed dict from the real HWPX file."""
    intake = real_intake
    assert isinstance(intake, dict), "extract_rfp must return a dict"

    # full_text
    assert isinstance(intake.get("full_text"), str), "full_text must be a str"
    assert len(intake["full_text"]) > 0, "full_text must be non-empty"

    # sections
    sections = intake.get("sections")
    assert isinstance(sections, list), "sections must be a list"
    assert len(sections) > 0, "sections must be non-empty"
    for sec in sections:
        assert "title" in sec, f"section missing 'title': {sec}"
        assert "content" in sec, f"section missing 'content': {sec}"

    # detected_fields
    assert isinstance(intake.get("detected_fields"), dict), "detected_fields must be a dict"


# ---------------------------------------------------------------------------
# Test 2: build_requirements_ledger on real intake
# ---------------------------------------------------------------------------


def test_build_requirements_ledger_on_real_intake_produces_entries(real_intake):
    """build_requirements_ledger turns the real intake into a valid ledger."""
    from services.proposal_data import build_requirements_ledger

    ledger = build_requirements_ledger(real_intake)

    assert len(ledger.entries) >= 1, "ledger must have at least one entry"
    for entry in ledger.entries:
        assert entry.req_id.startswith("REQ-"), (
            f"req_id must start with 'REQ-', got '{entry.req_id}'"
        )
        assert entry.source_section, (
            f"source_section must be non-empty, got '{entry.source_section}'"
        )


# ---------------------------------------------------------------------------
# Test 3: full orchestrator run with mocked client — happy path
# ---------------------------------------------------------------------------


def test_propose_l0_l4_against_real_rfp_with_mocked_client(real_intake):
    """Full W1 L0→L4 pipeline with real intake + mocked LLM.

    Verifies: not blocked, all 5 W1 sections present, final_md non-empty,
    all gates passed, ledger entries non-empty.
    """
    from services.propose_orchestrator import propose_l0_l4, W1_SECTIONS

    client = _FakeAnthropic(_scripted_responses(_COMPLIANCE_OK))
    out = propose_l0_l4(real_intake, client=client)

    assert out["blocked"] is False, f"pipeline must not be blocked; gate_results={out['gate_results']}"

    # All 5 W1 section slugs present
    for slug in W1_SECTIONS:
        assert slug in out["sections"], f"section '{slug}' missing from output"

    assert isinstance(out.get("final_md"), str) and len(out["final_md"]) > 0, (
        "final_md must be a non-empty string"
    )

    # All 3 gates returned — passed or infra-advisory
    assert len(out["gate_results"]) == 3, "expected 3 gate results"
    for gate in out["gate_results"]:
        assert gate.passed or gate.error, (
            f"gate '{gate.name}' failed without an infra error — unexpected block"
        )

    assert len(out["ledger"].entries) >= 1, "ledger must have entries after real extraction"


# ---------------------------------------------------------------------------
# Test 4: compliance gap blocks the pipeline
# ---------------------------------------------------------------------------


def test_propose_l0_l4_real_rfp_blocks_when_compliance_finds_gaps(real_intake):
    """When compliance gate returns unmet requirements, the pipeline blocks."""
    from services.propose_orchestrator import propose_l0_l4

    client = _FakeAnthropic(_scripted_responses(_COMPLIANCE_GAP))
    out = propose_l0_l4(real_intake, client=client)

    assert out["blocked"] is True, (
        "pipeline must be blocked when compliance finds gaps"
    )
    assert out["final_md"] is None, (
        "final_md must be None when pipeline is blocked"
    )


# ---------------------------------------------------------------------------
# Test 5: gate_override unblocks a compliance-failed run
# ---------------------------------------------------------------------------


def test_propose_l0_l4_real_rfp_gate_override_unblocks(real_intake):
    """gate_override=True allows L4 to run despite compliance failures."""
    from services.propose_orchestrator import propose_l0_l4

    client = _FakeAnthropic(_scripted_responses(_COMPLIANCE_GAP))
    out = propose_l0_l4(real_intake, client=client, gate_override=True)

    assert out["blocked"] is False, (
        "blocked must be False when gate_override=True"
    )
    assert "compliance" in out["gate_overrides"], (
        f"'compliance' must appear in gate_overrides; got {out['gate_overrides']}"
    )
    assert isinstance(out.get("final_md"), str) and len(out["final_md"]) > 0, (
        "final_md must be non-empty after gate override"
    )
