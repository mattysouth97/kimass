"""Tests for services.pptx_writer.build_document — ProposalDocument → .pptx."""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from pptx import Presentation

from services.proposal_document import (
    Chapter,
    CoverPage,
    FooterSpec,
    HeadingBlock,
    ParagraphBlock,
    ProposalDocument,
    SubmissionForm,
    TableBlock,
    TocEntry,
)


@pytest.fixture
def sample_proposal() -> ProposalDocument:
    cover = CoverPage(
        client_logo_path="",
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization_name="더키(주)",
    )
    submission = SubmissionForm(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
        pm="김상철 이사",
        period="2026.06 ~ 2026.12 (7개월)",
        participants="29인",
        contact="이지은 책임",
        salutation="한국에너지공단 이사장 귀하",
        submitted_at="2026.05.20",
    )
    toc = [
        TocEntry(chapter_no=1, title="업체 일반사항"),
        TocEntry(chapter_no=2, title="용역수행계획"),
        TocEntry(chapter_no=3, title="용역추진전략"),
    ]
    ch1 = Chapter(number=1, title="업체 일반사항", blocks=[
        HeadingBlock(level=2, text="1. 일반현황"),
        TableBlock(
            markdown="| 구분 | 내용 |\n|---|---|\n| 회사명 | 더키(주) |\n",
            caption="표 1. 일반현황",
        ),
    ])
    ch2 = Chapter(number=2, title="용역수행계획", blocks=[
        HeadingBlock(level=2, text="용역수행 방법"),
        ParagraphBlock(level=1, marker="n", text="단계별 접근 방식을 채택한다."),
    ])
    ch3 = Chapter(number=3, title="용역추진전략", blocks=[
        HeadingBlock(level=2, text="전략 개요"),
        ParagraphBlock(level=1, marker="n", text="통합 전략을 수립한다."),
    ])
    footer = FooterSpec(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
    )
    return ProposalDocument(
        cover=cover, submission_form=submission, toc=toc,
        chapters=[ch1, ch2, ch3], footer=footer,
    )


def test_build_document_writes_a_pptx(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    result = build_document(sample_proposal, out)
    assert result == out
    assert out.exists()


def test_pptx_reopens_and_has_cover_plus_dividers(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    prs = Presentation(str(out))
    # cover (1) + 3 chapter dividers = at least 4 slides
    assert len(prs.slides) >= 4


def _all_text(prs) -> str:
    out: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        out.append(run.text)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        out.append(cell.text)
    return "\n".join(out)


def test_content_slides_carry_heading_and_paragraph_text(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    text = _all_text(Presentation(str(out)))
    assert "전략 개요" in text
    assert "통합 전략을 수립한다." in text


def test_table_block_becomes_a_pptx_table(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    prs = Presentation(str(out))
    table_cells = [
        cell.text
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_table
        for row in shape.table.rows
        for cell in row.cells
    ]
    assert "회사명" in table_cells
    assert "더키(주)" in table_cells


def test_table_only_heading_group_skips_the_empty_body_slide(tmp_path):
    from services.pptx_writer import build_document

    cover = CoverPage(client_logo_path="", project_name="P", organization_name="O")
    submission = SubmissionForm(
        project_name="P", organization="O", pm="", period="", participants="",
        contact="", salutation="", submitted_at="",
    )
    footer = FooterSpec(project_name="P", organization="O")
    ch = Chapter(number=1, title="C1", blocks=[
        HeadingBlock(level=2, text="표만 있는 절"),
        TableBlock(markdown="| A | B |\n|---|---|\n| 1 | 2 |\n", caption="표 1"),
    ])
    doc = ProposalDocument(
        cover=cover, submission_form=submission,
        toc=[TocEntry(chapter_no=1, title="C1")], chapters=[ch], footer=footer,
    )
    out = tmp_path / "p.pptx"
    build_document(doc, out)
    prs = Presentation(str(out))
    # cover + divider + 1 table slide = 3 — NO empty body slide
    assert len(prs.slides) == 3


def test_ragged_table_row_keeps_all_cells(tmp_path):
    """A markdown data row wider than the header must not lose cells.

    _parse_md_table splits on '|' without normalizing row width; if the table
    is sized to the header alone, an over-wide row silently drops its extra
    cells when it reaches a .pptx surface.
    """
    from services.pptx_writer import build_document

    cover = CoverPage(client_logo_path="", project_name="P", organization_name="O")
    submission = SubmissionForm(
        project_name="P", organization="O", pm="", period="", participants="",
        contact="", salutation="", submitted_at="",
    )
    footer = FooterSpec(project_name="P", organization="O")
    ch = Chapter(number=1, title="C1", blocks=[
        HeadingBlock(level=2, text="표"),
        TableBlock(markdown="| A | B |\n|---|---|\n| 1 | 2 | 3 |\n", caption="표 1"),
    ])
    doc = ProposalDocument(
        cover=cover, submission_form=submission,
        toc=[TocEntry(chapter_no=1, title="C1")], chapters=[ch], footer=footer,
    )
    out = tmp_path / "p.pptx"
    build_document(doc, out)
    prs = Presentation(str(out))
    cells = [
        cell.text
        for slide in prs.slides for shape in slide.shapes
        if shape.has_table
        for row in shape.table.rows for cell in row.cells
    ]
    assert "3" in cells  # the over-wide third cell survived


def test_validate_passes_for_built_file(tmp_path, sample_proposal):
    from services.pptx_writer import build_document, validate

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    validate(out)  # must not raise


def test_validate_raises_on_garbage_file(tmp_path):
    from services.pptx_writer import PptxValidationError, validate

    bad = tmp_path / "broken.pptx"
    bad.write_text("이것은 pptx 파일이 아닙니다", encoding="utf-8")
    with pytest.raises(PptxValidationError):
        validate(bad)
