"""Tests for services.docx_writer.build_document (Phase 4b).

Exercises the ProposalDocument → DOCX renderer: cover, 제출문, 목차, three
chapter divider+body section pairs, Korean font override via w:eastAsia.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import docx as _docx_pkg
import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)
from docx.oxml.ns import qn

from services import proposal_data as pd
from services.docx_writer import build_document
from services.proposal_document import (
    Chapter,
    CoverPage,
    FooterSpec,
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    ProposalDocument,
    SubmissionForm,
    TableBlock,
    TocEntry,
)


# ---------------------------------------------------------------------------
# Fixture — minimal but realistic ProposalDocument
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_proposal() -> ProposalDocument:
    cover = CoverPage(
        client_logo_path="",  # no logo file — exercises the empty-path branch
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization_name="더키(주)",
    )
    submission = SubmissionForm(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
        pm="김상철 이사",
        period="2026.06 ~ 2026.12 (7개월)",
        participants="29인",
        contact="이지은 책임 (02-1234-5678)",
        salutation="한국에너지공단 이사장 귀하",
        submitted_at="2026.05.20",
    )
    toc = [
        TocEntry(chapter_no=1, title="업체 일반사항"),
        TocEntry(chapter_no=2, title="용역수행계획"),
        TocEntry(chapter_no=3, title="용역추진전략"),
    ]
    ch1 = Chapter(
        number=1,
        title="업체 일반사항",
        blocks=[
            HeadingBlock(level=2, text="1. 일반현황"),
            TableBlock(
                markdown=(
                    "| 구분 | 내용 |\n"
                    "|---|---|\n"
                    "| 회사명 | 더키(주) |\n"
                    "| 대표자 | 홍길동 |\n"
                ),
                caption="표 1. 일반현황",
            ),
        ],
    )
    ch2 = Chapter(
        number=2,
        title="용역수행계획",
        blocks=[
            HeadingBlock(level=2, text="용역수행 방법"),
            ParagraphBlock(level=1, marker="n", text="단계별 접근 방식을 채택한다."),
            ParagraphBlock(level=2, marker="Ÿ", text="요구사항 분석 단계"),
            ParagraphBlock(level=3, marker="-", text="이해관계자 인터뷰 진행"),
            ImageBlock(path="<task_org_chart>", caption="그림 1. 과업 수행조직도"),
        ],
    )
    ch3 = Chapter(
        number=3,
        title="용역추진전략",
        blocks=[
            HeadingBlock(level=2, text="전략 개요"),
            ParagraphBlock(
                level=1,
                marker="n",
                text="한국에너지공단의 목표관리제를 지원하기 위한 통합 전략을 수립한다.",
            ),
        ],
    )
    footer = FooterSpec(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
    )
    return ProposalDocument(
        cover=cover,
        submission_form=submission,
        toc=toc,
        chapters=[ch1, ch2, ch3],
        footer=footer,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestBuildDocumentProducesValidDocx:
    def test_returns_output_path(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        result = build_document(sample_proposal, out)
        assert result == out
        assert out.exists()

    def test_file_is_a_valid_zip(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        # DOCX is a ZIP container — opening as one is a quick structural check.
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            assert "word/document.xml" in names

    def test_opens_with_python_docx(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))
        assert doc is not None
        assert len(doc.paragraphs) > 0


class TestSectionCount:
    def test_six_sections(self, tmp_path, sample_proposal):
        """cover (1) + submission (1) + toc (1) + 3 × (divider + body) = 9.

        Actually each chapter takes 2 sections (divider page + body), so total
        is 3 + 6 = 9 sections.
        """
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))
        # cover + submission + toc = 3, plus per-chapter (divider + body) × 3 = 6
        assert len(doc.sections) == 9


class TestKoreanContent:
    def test_korean_text_in_body(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "더키(주)" in full_text
        assert "용역추진전략" in full_text
        assert "산업발전부문" in full_text

    def test_project_name_appears(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert sample_proposal.cover.project_name in full_text


class TestKoreanFontOverride:
    def test_east_asia_attribute_set_on_korean_run(self, tmp_path, sample_proposal):
        """Critical: Word's E.Asian fallback ignores ``run.font.name``;
        we must set ``w:eastAsia`` on ``w:rFonts`` for hangul to render.
        """
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))

        east_asia_values: set[str] = set()
        for para in doc.paragraphs:
            for run in para.runs:
                rPr = run._element.find(qn("w:rPr"))
                if rPr is None:
                    continue
                rFonts = rPr.find(qn("w:rFonts"))
                if rFonts is None:
                    continue
                val = rFonts.get(qn("w:eastAsia"))
                if val:
                    east_asia_values.add(val)

        assert "맑은 고딕" in east_asia_values, (
            f"Expected eastAsia='맑은 고딕' on at least one run; saw: {east_asia_values}"
        )


class TestTableRendering:
    def test_ch1_table_present(self, tmp_path, sample_proposal):
        out = tmp_path / "proposal.docx"
        build_document(sample_proposal, out)
        doc = _docx_pkg.Document(str(out))
        # 제출문 has one table, ch1 has one — so at least two tables exist.
        assert len(doc.tables) >= 2
        # Find a table containing 회사명
        found = False
        for tbl in doc.tables:
            cell_texts = [cell.text for row in tbl.rows for cell in row.cells]
            if any("회사명" in t for t in cell_texts):
                found = True
                break
        assert found, "Expected a table with '회사명' cell from ch1 일반현황"
