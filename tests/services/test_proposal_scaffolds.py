"""Tests for services.proposal_scaffolds — Ch03 analytical scaffold renderers."""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services import proposal_scaffolds as ps

# TableBlock is unused here yet — round-trip tests in later tasks (2, 6) reference it.
from services.proposal_document import ParagraphBlock, TableBlock, to_korean_hierarchy


def test_render_trinity_has_three_labels_and_details():
    out = ps.render_trinity("목표 문장", ["내용1", "내용2"], ["방법1"])
    assert "- 과업목표" in out
    assert "- 주요내용" in out
    assert "- 추진방법" in out
    assert "  - 목표 문장" in out
    assert "  - 내용1" in out
    assert "  - 방법1" in out


def test_render_trinity_empty_input_degrades_not_raises():
    out = ps.render_trinity("", [], [])
    assert "[확인 필요]" in out


def test_render_trinity_survives_to_korean_hierarchy():
    blocks = to_korean_hierarchy(ps.render_trinity("목표", ["내용1"], ["방법1"]))
    markers = [b.marker for b in blocks if isinstance(b, ParagraphBlock)]
    assert "n" in markers   # label lines → level-1 ■ marker
    assert "Ÿ" in markers   # detail lines → level-2 marker
