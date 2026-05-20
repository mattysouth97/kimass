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


def test_render_phase_roadmap_columns_are_phases():
    phases = [
        ps.Phase(label="Phase I", goal="역량 강화", tasks=["교육", "DB화"]),
        ps.Phase(label="Phase II", goal="제도 개편", tasks=["연계"]),
    ]
    out = ps.render_phase_roadmap("체계적 이행", phases)
    assert "비전: 체계적 이행" in out
    assert "Phase I" in out and "Phase II" in out
    assert "전략목표" in out and "전략과제" in out
    assert "교육 / DB화" in out


def test_render_phase_roadmap_table_parses_as_table_block():
    md = ps.render_phase_roadmap("비전 문장", [ps.Phase("P1", "목표1", ["과제1"])])
    blocks = to_korean_hierarchy(md)
    assert any(isinstance(b, TableBlock) for b in blocks)


def test_render_phase_roadmap_empty_phases_degrades():
    out = ps.render_phase_roadmap("비전", [])
    assert "[확인 필요]" in out


def test_render_benchmark_table_has_four_columns():
    rows = [
        ps.BenchmarkRow("독일", "산업부문 자발적협약", "원단위 목표", "보정 방법론"),
        ps.BenchmarkRow("영국", "기후변화협약(CCA)", "2년 단위 목표", "패널티 구조"),
    ]
    out = ps.render_benchmark_table(rows)
    for col in ("국가", "제도·정책명", "주요내용", "벤치마킹 요소"):
        assert col in out
    assert "독일" in out and "기후변화협약(CCA)" in out


def test_render_benchmark_table_empty_degrades():
    out = ps.render_benchmark_table([])
    assert "[확인 필요]" in out
