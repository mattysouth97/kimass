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
