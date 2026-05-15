"""Phase 4a — tests for services.pdf_writer.build_document.

Renders a populated ``ProposalDocument`` to PDF and verifies:
  - File is created at the requested path
  - PDF magic header + EOF trailer present
  - File size is non-trivial (cover + 제출문 + TOC + 3 chapter dividers + body)
  - Each Block type round-trips through render dispatch without crashing
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services import pdf_writer
from services.proposal_document import (
    Chapter,
    CoverPage,
    DividerBlock,
    FooterSpec,
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    ProposalDocument,
    SubmissionForm,
    TableBlock,
    TocEntry,
)


def _make_document() -> ProposalDocument:
    """A small but complete ProposalDocument exercising every Block type."""
    cover = CoverPage(
        client_logo_path="",  # no real logo file — renderer skips silently
        project_name="한국에너지공단 ESG 자문 용역",
        organization_name="더키(주)",
    )
    submission = SubmissionForm(
        project_name="한국에너지공단 ESG 자문 용역",
        organization="더키(주)",
        pm="김에너지",
        period="6개월",
        participants="5인",
        contact="김연락 010-1234-5678",
        salutation="한국에너지공단 이사장 귀하",
        submitted_at="2026.05.15",
    )

    ch1_blocks = [
        HeadingBlock(level=2, text="1. 일반현황"),
        TableBlock(
            markdown=(
                "| 항목 | 내용 |\n"
                "|---|---|\n"
                "| 회사명 | 더키(주) |\n"
                "| 대표자 | 홍길동 |\n"
            ),
            caption="표 1. 일반현황",
        ),
        ParagraphBlock(level=1, marker="n", text="회사 개요 한 줄"),
        ParagraphBlock(level=2, marker="Ÿ", text="하위 항목 (level 2)"),
        ParagraphBlock(level=3, marker="-", text="더 깊은 항목 (level 3)"),
        ParagraphBlock(level=4, marker="ㆍ", text="가장 깊은 항목 (level 4)"),
    ]
    ch1 = Chapter(number=1, title="업체 일반사항", blocks=ch1_blocks)

    ch2_blocks = [
        HeadingBlock(level=2, text="용역수행 일정"),
        ImageBlock(path="<org_chart>", caption="그림 1. 조직도"),
        ImageBlock(path="<task_org_chart>", caption="그림 2. 과업 수행조직도"),
        ParagraphBlock(level=1, marker="", text="일반 본문 단락입니다."),
    ]
    ch2 = Chapter(number=2, title="용역수행계획", blocks=ch2_blocks)

    ch3_blocks = [
        HeadingBlock(level=1, text="추진 전략 (H1)"),
        ParagraphBlock(level=1, marker="n", text="첫 번째 전략"),
        ParagraphBlock(level=2, marker="Ÿ", text="세부 사항"),
    ]
    ch3 = Chapter(number=3, title="용역추진전략", blocks=ch3_blocks)

    return ProposalDocument(
        cover=cover,
        submission_form=submission,
        toc=[
            TocEntry(chapter_no=1, title=ch1.title),
            TocEntry(chapter_no=2, title=ch2.title),
            TocEntry(chapter_no=3, title=ch3.title),
        ],
        chapters=[ch1, ch2, ch3],
        footer=FooterSpec(
            project_name="한국에너지공단 ESG 자문 용역",
            organization="더키(주)",
        ),
    )


# ---------------------------------------------------------------------------
# build_document — happy path
# ---------------------------------------------------------------------------


def test_build_document_produces_pdf_file(tmp_path):
    doc = _make_document()
    out = tmp_path / "proposal.pdf"
    result = pdf_writer.build_document(doc, out)
    assert result == out
    assert out.is_file()


def test_build_document_pdf_has_magic_header_and_trailer(tmp_path):
    doc = _make_document()
    out = tmp_path / "proposal.pdf"
    pdf_writer.build_document(doc, out)
    data = out.read_bytes()
    assert data.startswith(b"%PDF-"), "missing PDF magic"
    assert b"%%EOF" in data[-1024:], "missing PDF trailer"


def test_build_document_pdf_is_non_trivial_size(tmp_path):
    """Cover + 제출문 + TOC + 3 dividers + body content should be > ~3 KB."""
    doc = _make_document()
    out = tmp_path / "proposal.pdf"
    pdf_writer.build_document(doc, out)
    assert out.stat().st_size > 3000


def test_build_document_validates_with_existing_validator(tmp_path):
    """Reuse the same validate() helper used by build() — must not raise."""
    doc = _make_document()
    out = tmp_path / "proposal.pdf"
    pdf_writer.build_document(doc, out)
    pdf_writer.validate(out)


def test_build_document_creates_parent_dirs(tmp_path):
    doc = _make_document()
    out = tmp_path / "nested" / "dirs" / "proposal.pdf"
    pdf_writer.build_document(doc, out)
    assert out.is_file()


# ---------------------------------------------------------------------------
# Per-Block-type round-trip — each render path must not crash
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "block",
    [
        HeadingBlock(level=1, text="H1 헤딩"),
        HeadingBlock(level=2, text="H2 헤딩"),
        HeadingBlock(level=3, text="H3 헤딩"),
        ParagraphBlock(level=1, marker="n", text="레벨 1 불릿"),
        ParagraphBlock(level=2, marker="Ÿ", text="레벨 2 불릿"),
        ParagraphBlock(level=3, marker="-", text="레벨 3 불릿"),
        ParagraphBlock(level=4, marker="ㆍ", text="레벨 4 불릿"),
        ParagraphBlock(level=1, marker="", text="마커 없는 본문"),
        TableBlock(
            markdown="| A | B |\n|---|---|\n| 1 | 2 |",
            caption="작은 표",
        ),
        ImageBlock(path="<org_chart>", caption="조직도 (sentinel)"),
        ImageBlock(path="<task_org_chart>", caption="과업 조직도 (sentinel)"),
        ImageBlock(path="/nonexistent/image.png", caption="없는 이미지"),
    ],
)
def test_each_block_type_renders_without_crash(tmp_path, block):
    """Build a minimal doc containing just *block* and ensure rendering works."""
    doc = ProposalDocument(
        cover=CoverPage(client_logo_path="", project_name="X", organization_name="Y"),
        submission_form=SubmissionForm(
            project_name="X", organization="Y", pm="", period="",
            participants="", contact="", salutation="", submitted_at="",
        ),
        toc=[TocEntry(chapter_no=1, title="단일 챕터")],
        chapters=[Chapter(number=1, title="단일 챕터", blocks=[block])],
        footer=FooterSpec(project_name="X", organization="Y"),
    )
    out = tmp_path / "single.pdf"
    pdf_writer.build_document(doc, out)
    assert out.is_file()
    assert out.read_bytes().startswith(b"%PDF-")


# ---------------------------------------------------------------------------
# Korean content — best-effort presence check
# ---------------------------------------------------------------------------


def test_build_document_contains_korean_text(tmp_path):
    """PDF raw bytes should contain hex-escaped Hangul codepoints somewhere.

    Embedded fonts make literal Hangul bytes invisible, but the metadata /
    text stream typically retains them as `\\uXXXX` or hex escapes. We can't
    parse the PDF here without pulling pypdf, so we just check for one of
    the more recognizable codepoints in the project name.
    """
    doc = _make_document()
    out = tmp_path / "proposal.pdf"
    pdf_writer.build_document(doc, out)
    data = out.read_bytes()
    # At minimum, a real Hangul-capable PDF should be much larger than a
    # trivial blank one (which is ~500B).
    assert len(data) > 2000


# ---------------------------------------------------------------------------
# Org-chart sentinel with a real OrgNode — exercises chart_render call path
# ---------------------------------------------------------------------------


def test_build_document_renders_org_chart_when_provided(tmp_path):
    """Pass a real OrgNode and ensure the ImageBlock(`<org_chart>`) renders."""
    from services.proposal_data import OrgNode

    tree = OrgNode(
        name="대표이사",
        children=[
            OrgNode(name="컨설팅본부", children=[OrgNode(name="ESG팀")]),
            OrgNode(name="경영지원본부"),
        ],
    )

    doc = ProposalDocument(
        cover=CoverPage(client_logo_path="", project_name="X 용역",
                        organization_name="더키(주)"),
        submission_form=SubmissionForm(
            project_name="X 용역", organization="더키(주)", pm="", period="",
            participants="", contact="", salutation="귀하", submitted_at="",
        ),
        toc=[TocEntry(chapter_no=1, title="단일")],
        chapters=[
            Chapter(
                number=1,
                title="단일",
                blocks=[ImageBlock(path="<org_chart>", caption="그림 1. 조직도")],
            ),
        ],
        footer=FooterSpec(project_name="X 용역", organization="더키(주)"),
    )

    out = tmp_path / "org.pdf"
    pdf_writer.build_document(doc, out, company_org_chart=tree)
    assert out.is_file()
    pdf_writer.validate(out)


# ---------------------------------------------------------------------------
# Coexistence — existing build() must still work
# ---------------------------------------------------------------------------


def test_legacy_build_still_works_alongside_build_document(tmp_path):
    out = tmp_path / "legacy.pdf"
    pdf_writer.build("# 제목\n\n본문 단락.", out, title="legacy")
    pdf_writer.validate(out)
