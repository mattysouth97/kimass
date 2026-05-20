"""Tests for the refined proposal generation feature — RFP class detection,
outline depth, scaffold-aware draft prompt, scaffold-example injection, and
PPTX dispatch. Self-contained: builds its own Anthropic mocks.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

_REFS = Path(__file__).resolve().parents[2] / "skills" / "propose" / "references"


# --- Anthropic mock used by the _generate_outline / _expand_draft tests -----


class _FakeBlock:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self.content = [_FakeBlock(text)]


class _FakeMessages:
    def __init__(self, sink: dict) -> None:
        self._sink = sink

    def create(self, **kwargs):
        self._sink["prompt"] = kwargs["messages"][0]["content"]
        return _FakeResponse("| 더미 | 응답 |")


class _FakeClient:
    def __init__(self, sink: dict) -> None:
        self.messages = _FakeMessages(sink)


# --- Task 7 ----------------------------------------------------------------


def test_rfp_extractor_prompt_declares_proposal_class():
    txt = (_REFS / "rfp-extractor-prompt.md").read_text(encoding="utf-8")
    assert "proposal_class" in txt
    for cls in ("연구용역", "시범사업", "제도개선"):
        assert cls in txt


# --- Task 8 ----------------------------------------------------------------


def test_outline_prompt_declares_subsections_and_scaffold_types():
    txt = (_REFS / "outline-prompt.md").read_text(encoding="utf-8")
    assert "subsections" in txt
    assert "scaffold_type" in txt
    # placeholders must be single-brace so _generate_outline can substitute
    for slot in ("{required_sections}", "{deck_summary}", "{proposal_class}"):
        assert slot in txt
    # all five scaffold type names must be enumerated
    for name in ("trinity", "phase_roadmap", "benchmark_table",
                 "swot_pest", "contribution_formula"):
        assert name in txt
