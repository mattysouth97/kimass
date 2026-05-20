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


# --- Task 9 ----------------------------------------------------------------


def test_generate_outline_substitutes_proposal_class(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp,
        "_read_reference_prompt",
        lambda name: "분류={proposal_class}\n섹션={required_sections}\n덱={deck_summary}",
    )

    rfp = {
        "required_sections": ["사업 이해도", "수행 방법론", "추진 일정"],
        "proposal_class": "제도개선",
    }
    pp._generate_outline(rfp, {"deck": {}})

    assert "제도개선" in sink["prompt"]
    assert "{proposal_class}" not in sink["prompt"]


def test_generate_outline_defaults_class_when_absent(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp, "_read_reference_prompt", lambda name: "분류={proposal_class}"
    )

    pp._generate_outline({"required_sections": ["a", "b", "c"]}, {"deck": {}})

    assert "연구용역" in sink["prompt"]


# --- Task 10 ---------------------------------------------------------------


def test_draft_prompt_carries_scaffold_examples_slot_and_vocabulary():
    txt = (_REFS / "draft-prompt.md").read_text(encoding="utf-8")
    assert "{scaffold_examples}" in txt
    assert "scaffold_type" in txt
    # cross-reference vocabulary must be enumerated
    assert "앞서 분석한" in txt
    # existing slots must survive the rewrite
    for slot in ("{outline}", "{references}", "{tender_text}"):
        assert slot in txt


# --- Task 11 ---------------------------------------------------------------


def test_expand_draft_injects_scaffold_examples(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp,
        "_read_reference_prompt",
        lambda name: "개요={outline}\n예시={scaffold_examples}",
    )

    pp._expand_draft("## 개요\n", {})

    assert "{scaffold_examples}" not in sink["prompt"]
    # render_trinity's canonical example contributes the 과업목표 label
    assert "과업목표" in sink["prompt"]


# --- Task 16 ---------------------------------------------------------------


def test_pptx_is_a_valid_format():
    from services import propose_pipeline as pp

    assert "pptx" in pp._VALID_FORMATS


def test_compose_via_document_writes_pptx(tmp_path):
    from services import propose_pipeline as pp

    intake = {"detected_fields": {"project_name": "테스트 용역"}}
    out = pp._compose_via_document(
        "## 추진전략\n- 본문 한 줄", intake, {"output_dir": str(tmp_path)}, "pptx"
    )
    assert Path(out).exists()
    assert Path(out).suffix == ".pptx"
