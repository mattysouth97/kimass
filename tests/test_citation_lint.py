"""Tests for skills/propose/scripts/citation_lint.py — placeholder grammar."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "propose" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import citation_lint  # noqa: E402


def test_example_marked_paragraph_counts_as_placeholder_not_flagged():
    md = "본 제도의 감축 효과는 약 15% 수준이다. (예시)\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 0
    assert result["placeholder_paragraphs"] == 1


def test_same_paragraph_without_marker_is_flagged():
    md = "본 제도의 감축 효과는 약 15% 수준이다.\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 1
    assert result["placeholder_paragraphs"] == 0


def test_cited_paragraph_is_neither_flagged_nor_placeholder():
    md = "본 제도의 감축 효과는 약 15% 수준이다. [src: reference#p-3]\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 0
    assert result["placeholder_paragraphs"] == 0


def test_illustrative_marker_also_recognized():
    md = "예상 감축량은 1,200 톤이다. ILLUSTRATIVE\n"
    result = citation_lint.lint(md)
    assert result["placeholder_paragraphs"] == 1
    assert result["flagged_paragraphs"] == 0


def test_draft_qualifier_does_not_suppress_factual_budget_claim():
    # "(안)" is a Korean inline qualifier ("draft figure"), NOT a paragraph
    # placeholder — a budget claim carrying it must still be flagged.
    md = "총사업비 (안) 100억원이다.\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 1
    assert result["placeholder_paragraphs"] == 0
