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


def test_render_swot_pest_has_all_quadrants_and_factors():
    swot = ps.SWOT(
        strengths=["10년 운영 데이터"],
        weaknesses=["연계성 부족"],
        opportunities=["ESG 공시 확산"],
        threats=["경기 변동"],
    )
    pest = ps.PEST(
        political=["탄녹위 요구"],
        economic=["에너지가격"],
        social=["소비자 인식"],
        technological=["감축기술"],
    )
    out = ps.render_swot_pest(swot, pest)
    for label in ("강점(S)", "약점(W)", "기회(O)", "위협(T)"):
        assert label in out
    for label in ("정책(P)", "경제(E)", "사회(S)", "기술(T)"):
        assert label in out
    assert "10년 운영 데이터" in out
    assert "탄녹위 요구" in out


def test_render_swot_pest_empty_degrades():
    out = ps.render_swot_pest(ps.SWOT(), ps.PEST())
    assert "[확인 필요]" in out


def test_render_swot_pest_does_not_emit_labels_as_a_data_row():
    """Regression — SWOT quadrant labels belong in the 구분 column, never as a
    standalone table row.

    The earlier form was a 2-column table whose third data row WAS the literal
    ``기회(O) | 위협(T)`` label pair: a reader of the DOCX/PPTX saw labels jammed
    mid-body instead of a clean diagnosis table, and the malformed shape
    propagated into the draft prompt via all_scaffold_examples(). Substring
    checks could not catch it — this asserts on row structure.
    """
    swot = ps.SWOT(
        strengths=["s"], weaknesses=["w"],
        opportunities=["o"], threats=["t"],
    )
    out = ps.render_swot_pest(swot, ps.PEST())
    assert "| 기회(O) | 위협(T) |" not in out   # labels never alone on a row
    assert "| 기회(O) | o |" in out             # label sits beside its content
    assert "| 위협(T) | t |" in out


def test_render_contribution_formula_builds_division_expression():
    out = ps.render_contribution_formula(
        "목표관리제 기여도", "목표관리제 감축량", "국가 감축목표"
    )
    assert "지표" in out and "산식" in out
    assert "목표관리제 기여도" in out
    assert "목표관리제 감축량 ÷ 국가 감축목표 × 100 (%)" in out


def test_render_contribution_formula_custom_unit():
    out = ps.render_contribution_formula("원단위", "배출량", "생산량", unit="tCO2/톤")
    assert "(tCO2/톤)" in out


def test_render_contribution_formula_empty_degrades():
    out = ps.render_contribution_formula("", "", "")
    assert "[확인 필요]" in out


def test_scaffold_renderers_registry_has_five_keys():
    assert set(ps.SCAFFOLD_RENDERERS) == {
        "trinity",
        "phase_roadmap",
        "benchmark_table",
        "swot_pest",
        "contribution_formula",
    }


def test_all_scaffold_examples_mentions_every_scaffold_type():
    out = ps.all_scaffold_examples()
    # the scaffold:NAME section headers are present
    for name in ps.SCAFFOLD_RENDERERS:
        assert name in out
    # and each renderer actually produced content — these tokens appear ONLY in
    # rendered output, never in the section-header strings, so they guard
    # against a renderer silently becoming a no-op
    assert "요인분해" in out               # trinity rendered (example goal text)
    assert "전략목표" in out               # phase_roadmap rendered (row label)
    assert "산업부문 자발적협약" in out      # benchmark_table rendered (row data)
    assert "강점(S)" in out                # swot_pest rendered (table header)
    assert "÷" in out                      # contribution_formula rendered (formula op)


def test_all_scaffold_examples_round_trips_through_hierarchy():
    # Every example block must parse without error into Block objects.
    blocks = to_korean_hierarchy(ps.all_scaffold_examples())
    assert len(blocks) > 0
    assert any(isinstance(b, TableBlock) for b in blocks)


def test_all_scaffold_examples_block_count_matches_registry():
    """AD-2 guard — every registered scaffold contributes exactly one example
    block.

    If a renderer is added to SCAFFOLD_RENDERERS but no matching example block
    is added to all_scaffold_examples(), the draft prompt would ship missing
    that scaffold's shape. The per-name substring checks above cannot detect a
    *new* renderer with no example; this count assertion does.
    """
    out = ps.all_scaffold_examples()
    assert out.count("### scaffold:") == len(ps.SCAFFOLD_RENDERERS)
