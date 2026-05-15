"""Markdown → Microsoft Word (.docx) writer using python-docx.

Public API:
    build(markdown_text, output_path, *, title=None) -> Path
    build_document(doc: ProposalDocument, output_path: Path) -> Path
    validate(path) -> None  # raises DocxValidationError on failure
"""

import re
import tempfile
from pathlib import Path

import docx
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Inches, Pt, RGBColor

from services import chart_render as _chart_render
from services.proposal_document import (
    Block,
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


class DocxValidationError(RuntimeError):
    """Raised when a .docx file fails structural validation."""


# ---------------------------------------------------------------------------
# Inline emphasis helpers
# ---------------------------------------------------------------------------

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")


def _add_runs_with_emphasis(para, text: str) -> None:
    """Split *text* on **bold** and *italic* markers; add styled runs."""
    # Process bold first, then italic within non-bold segments
    cursor = 0
    for m in _BOLD_RE.finditer(text):
        # plain text before this bold span
        if m.start() > cursor:
            _add_italic_runs(para, text[cursor:m.start()])
        run = para.add_run(m.group(1))
        run.bold = True
        cursor = m.end()
    # remaining text after last bold match
    if cursor < len(text):
        _add_italic_runs(para, text[cursor:])


def _add_italic_runs(para, text: str) -> None:
    """Split *text* on *italic* markers; add styled runs."""
    cursor = 0
    for m in _ITALIC_RE.finditer(text):
        if m.start() > cursor:
            para.add_run(text[cursor:m.start()])
        run = para.add_run(m.group(1))
        run.italic = True
        cursor = m.end()
    if cursor < len(text):
        para.add_run(text[cursor:])


# ---------------------------------------------------------------------------
# Table parser
# ---------------------------------------------------------------------------

def _is_separator_row(row: str) -> bool:
    """Return True if row is a markdown table separator like |---|---|."""
    stripped = row.strip().strip("|")
    return all(cell.strip().lstrip(":").rstrip(":").replace("-", "") == ""
               for cell in stripped.split("|"))


def _parse_table_row(row: str) -> list[str]:
    """Parse a markdown table row into a list of cell strings."""
    stripped = row.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _collect_table_block(lines: list[str], start: int) -> tuple[list[list[str]], int]:
    """Collect consecutive table lines starting at *start*.

    Returns (rows_as_lists, next_line_index).
    Applies header detection: if line[start+1] is a separator, row[start] is header.
    """
    rows: list[list[str]] = []
    i = start
    while i < len(lines) and lines[i].strip().startswith("|"):
        rows.append(_parse_table_row(lines[i]))
        i += 1
    # Drop separator rows
    clean_rows = [r for j, r in enumerate(rows) if not _is_separator_row(lines[start + j])]
    # Rebuild without the separator position
    result: list[list[str]] = []
    for j, row_line in enumerate(lines[start:i]):
        if not _is_separator_row(row_line):
            result.append(_parse_table_row(row_line))
    return result, i


# ---------------------------------------------------------------------------
# Main build function
# ---------------------------------------------------------------------------

def build(
    markdown_text: str,
    output_path: Path,
    *,
    title: str | None = None,
) -> Path:
    """Convert *markdown_text* to a .docx file at *output_path*.

    Supported markdown constructs:
        # H1 / ## H2 / ### H3 → Heading 1/2/3
        - item / * item       → List Bullet
        1. item               → List Number
        **bold** / *italic*   → run-level formatting
        | table |             → native docx Table (row 1 = header if row 2 is ---)
        everything else       → Normal paragraph

    Args:
        markdown_text: Source markdown string.
        output_path: Destination path (will be overwritten).
        title: Optional document title stored in core_properties.

    Returns:
        output_path (resolved).
    """
    doc = Document()

    if title:
        doc.core_properties.title = title

    lines = markdown_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Blank line — skip
        if not stripped:
            i += 1
            continue

        # Headings
        if stripped.startswith("### "):
            para = doc.add_paragraph(style="Heading 3")
            _add_runs_with_emphasis(para, stripped[4:].strip())
            i += 1
            continue
        if stripped.startswith("## "):
            para = doc.add_paragraph(style="Heading 2")
            _add_runs_with_emphasis(para, stripped[3:].strip())
            i += 1
            continue
        if stripped.startswith("# "):
            para = doc.add_paragraph(style="Heading 1")
            _add_runs_with_emphasis(para, stripped[2:].strip())
            i += 1
            continue

        # Bullet list
        if re.match(r"^[-*]\s+", stripped):
            text = re.sub(r"^[-*]\s+", "", stripped)
            para = doc.add_paragraph(style="List Bullet")
            _add_runs_with_emphasis(para, text)
            i += 1
            continue

        # Numbered list
        if re.match(r"^\d+\.\s+", stripped):
            text = re.sub(r"^\d+\.\s+", "", stripped)
            para = doc.add_paragraph(style="List Number")
            _add_runs_with_emphasis(para, text)
            i += 1
            continue

        # Table block
        if stripped.startswith("|"):
            table_rows, next_i = _collect_table_block(lines, i)
            if table_rows:
                # Detect header: check if the ORIGINAL second line (index i+1) is separator
                has_header = (
                    next_i > i + 1
                    and _is_separator_row(lines[i + 1])
                )
                col_count = max(len(r) for r in table_rows)
                tbl = doc.add_table(rows=len(table_rows), cols=col_count)
                tbl.style = "Table Grid"
                for row_idx, row_data in enumerate(table_rows):
                    tr = tbl.rows[row_idx]
                    for col_idx, cell_text in enumerate(row_data):
                        if col_idx < col_count:
                            cell = tr.cells[col_idx]
                            cell.text = ""
                            para = cell.paragraphs[0]
                            run = para.add_run(cell_text)
                            if has_header and row_idx == 0:
                                run.bold = True
            i = next_i
            continue

        # Normal paragraph
        para = doc.add_paragraph(style="Normal")
        _add_runs_with_emphasis(para, stripped)
        i += 1

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate(path: Path) -> None:
    """Verify that *path* is a well-formed .docx file.

    Raises:
        DocxValidationError: If the file cannot be opened by python-docx.
    """
    path = Path(path)
    try:
        Document(str(path))
    except Exception as exc:
        raise DocxValidationError(
            f".docx 파일 검증 실패: {path.name} — {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# ProposalDocument → DOCX renderer (Phase 4b)
# ---------------------------------------------------------------------------

_KOREAN_FONT = "맑은 고딕"
_FALLBACK_FONT = "Malgun Gothic"
_HANGUL_RE = re.compile(r"[가-힣ᄀ-ᇿ㄰-㆏]")

# Palette from docs/proposal_quality_upgrade.md §2.5
_NAVY = "1F3A5F"
_STEEL = "4A6FA5"
_BORDER = "B0B7BF"

_MARKER_INDENT_CM = {
    "n": 0.0,
    "Ÿ": 0.6,
    "-": 1.2,
    "ㆍ": 1.8,
}


def _apply_korean_font(run, *, size: float | None = None, bold: bool = False) -> None:
    """Force Run to use Malgun Gothic for ASCII + East-Asian text.

    Word's default East-Asian fallback ignores ``run.font.name``; we have to
    set ``w:eastAsia`` on ``rFonts`` via XML.
    """
    run.font.name = _FALLBACK_FONT
    if size is not None:
        run.font.size = Pt(size)
    if bold:
        run.font.bold = True
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), _KOREAN_FONT)
    rFonts.set(qn("w:ascii"), _FALLBACK_FONT)
    rFonts.set(qn("w:hAnsi"), _FALLBACK_FONT)
    rFonts.set(qn("w:cs"), _FALLBACK_FONT)


def _add_korean_run(paragraph, text: str, *, size: float | None = None, bold: bool = False):
    """Add a Run carrying *text* with Korean font override applied."""
    run = paragraph.add_run(text)
    _apply_korean_font(run, size=size, bold=bold)
    return run


def _set_cell_shading(cell, hex_fill: str) -> None:
    """Set background fill (hex without #) on a docx table cell."""
    shading = parse_xml(
        f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{hex_fill}"/>'
    )
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_text(cell, text: str, *, bold: bool = False, size: float = 10) -> None:
    cell.text = ""
    para = cell.paragraphs[0]
    para.paragraph_format.line_spacing = 1.5
    _add_korean_run(para, text, size=size, bold=bold)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def _set_line_spacing(paragraph, factor: float = 1.5) -> None:
    paragraph.paragraph_format.line_spacing = factor


def _add_horizontal_line(paragraph) -> None:
    """Insert a single horizontal rule below *paragraph* via pBdr."""
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), _NAVY)
    pBdr.append(bottom)
    pPr.append(pBdr)


def _suppress_footer(section) -> None:
    """Clear the footer for *section* (used on cover / submission / divider)."""
    footer = section.footer
    footer.is_linked_to_previous = False
    for para in footer.paragraphs:
        para.clear()


def _set_page_number_footer(section, footer_spec: FooterSpec) -> None:
    """Centered ``- N -`` page number + left/right footer labels.

    Word footers normally hold a single paragraph; we render the project name
    + page number + organization on one row using tab stops.
    """
    footer = section.footer
    footer.is_linked_to_previous = False
    # Clear any previously-inherited paragraphs.
    for para in footer.paragraphs:
        para.clear()
    para = footer.paragraphs[0]
    para.paragraph_format.line_spacing = 1.0

    # Left — project name
    _add_korean_run(para, footer_spec.project_name, size=9)
    # Tab to center
    para.add_run().add_tab()
    # Center — "- " + PAGE field + " -"
    _add_korean_run(para, "- ", size=9)
    _add_page_field(para)
    _add_korean_run(para, " -", size=9)
    # Tab to right
    para.add_run().add_tab()
    _add_korean_run(para, footer_spec.organization, size=9)

    pPr = para._p.get_or_add_pPr()
    tabs = OxmlElement("w:tabs")
    # Center tab around 8cm, right tab around 16cm (A4 portrait useful width).
    center_tab = OxmlElement("w:tab")
    center_tab.set(qn("w:val"), "center")
    center_tab.set(qn("w:pos"), "4536")  # 1/20 pt; 4536 ≈ 8cm
    tabs.append(center_tab)
    right_tab = OxmlElement("w:tab")
    right_tab.set(qn("w:val"), "right")
    right_tab.set(qn("w:pos"), "9072")
    tabs.append(right_tab)
    pPr.append(tabs)


def _add_page_field(paragraph) -> None:
    """Insert a PAGE field run into *paragraph* (renders the current page #)."""
    run = paragraph.add_run()
    _apply_korean_font(run, size=9)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._element.append(fld_begin)

    run2 = paragraph.add_run()
    _apply_korean_font(run2, size=9)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    run2._element.append(instr)

    run3 = paragraph.add_run()
    _apply_korean_font(run3, size=9)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run3._element.append(fld_end)


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------


def _render_cover(document, cover: CoverPage) -> None:
    """Cover page — client logo, horizontal lines, project name, [ 제 안 서 ]."""
    section = document.sections[0]
    _suppress_footer(section)
    section.top_margin = Cm(3)

    # Client logo (if present and the path exists)
    if cover.client_logo_path and Path(cover.client_logo_path).is_file():
        try:
            p = document.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run()
            run.add_picture(cover.client_logo_path, width=Inches(2))
        except Exception:
            # logo embedding is best-effort
            pass

    # Spacer
    for _ in range(4):
        document.add_paragraph()

    # Horizontal line above project name
    top_line = document.add_paragraph()
    top_line.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_horizontal_line(top_line)

    # Project name — centered, large
    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_line_spacing(title_p, 1.5)
    _add_korean_run(title_p, cover.project_name, size=22, bold=True)

    # Horizontal line below project name
    bot_line = document.add_paragraph()
    bot_line.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_horizontal_line(bot_line)

    # Spacer
    for _ in range(4):
        document.add_paragraph()

    # [ 제 안 서 ] with widened character spacing
    proposal_p = document.add_paragraph()
    proposal_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = _add_korean_run(proposal_p, "[ 제 안 서 ]", size=28, bold=True)
    rPr = run._element.get_or_add_rPr()
    spacing = OxmlElement("w:spacing")
    spacing.set(qn("w:val"), "120")  # ~6pt of additional inter-character spacing
    rPr.append(spacing)

    # Spacer
    for _ in range(6):
        document.add_paragraph()

    # 수행기관
    org_p = document.add_paragraph()
    org_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(org_p, cover.organization_name, size=16, bold=True)


def _render_submission_form(document, form: SubmissionForm) -> None:
    """제출문 section — 표 + 끝맺음 문구 + 제출일자/대표 + 수신처."""
    new_section = document.add_section(WD_SECTION.NEW_PAGE)
    _suppress_footer(new_section)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(title, "제 안 서 제 출 문", size=20, bold=True)
    document.add_paragraph()

    # Table: 6 rows × 2 columns
    pairs = [
        ("용 역 명", form.project_name),
        ("수 행 자", form.organization),
        ("사업관리자", form.pm),
        ("사 업 기 간", form.period),
        ("참 여 인 력", form.participants),
        ("실무담당자", form.contact),
    ]
    tbl = document.add_table(rows=len(pairs), cols=2)
    tbl.style = "Table Grid"
    for row_idx, (label, value) in enumerate(pairs):
        cells = tbl.rows[row_idx].cells
        _set_cell_text(cells[0], label, bold=True, size=11)
        _set_cell_shading(cells[0], _STEEL)
        # White text on shaded label
        for run in cells[0].paragraphs[0].runs:
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _set_cell_text(cells[1], value, size=11)

    document.add_paragraph()
    closing = document.add_paragraph()
    _set_line_spacing(closing, 1.5)
    _add_korean_run(
        closing,
        "귀 공단의 용역사업 공고 및 관리규정에 따라 상기 용역사업을 성실히 수행코자 제안서를 제출합니다.",
        size=11,
    )

    document.add_paragraph()
    document.add_paragraph()

    date_p = document.add_paragraph()
    date_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(date_p, f"제출일자: {form.submitted_at}", size=12)

    pm_p = document.add_paragraph()
    pm_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(pm_p, f"사업관리자: {form.pm}  (인)", size=12)

    org_p = document.add_paragraph()
    org_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(org_p, f"신청기관장: {form.organization}  (직인)", size=12)

    document.add_paragraph()
    sal_p = document.add_paragraph()
    _add_korean_run(sal_p, form.salutation, size=13, bold=True)


def _render_toc(document, toc_entries: list[TocEntry], footer: FooterSpec) -> None:
    """Table of contents (auto-listed) section."""
    new_section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_page_number_footer(new_section, footer)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(title, "목      차", size=20, bold=True)
    document.add_paragraph()

    for entry in toc_entries:
        line = document.add_paragraph()
        _set_line_spacing(line, 1.5)
        _add_korean_run(
            line,
            f"Chapter {entry.chapter_no:02d}    {entry.title}",
            size=13,
        )


def _render_divider(document, chapter: Chapter, footer: FooterSpec) -> None:
    """Chapter divider — full-page section with Chapter NN + title centered."""
    section = document.add_section(WD_SECTION.NEW_PAGE)
    _suppress_footer(section)

    # Push down ~10 paragraphs for vertical centering on an A4 page
    for _ in range(8):
        document.add_paragraph()

    ch_p = document.add_paragraph()
    ch_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(ch_p, f"Chapter {chapter.number:02d}", size=30, bold=True)

    document.add_paragraph()

    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(title_p, chapter.title, size=26, bold=True)

    document.add_paragraph()
    document.add_paragraph()
    foot_p = document.add_paragraph()
    foot_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_korean_run(foot_p, footer.project_name, size=11)


# ---------------------------------------------------------------------------
# Chapter body rendering
# ---------------------------------------------------------------------------


def _render_chapter_body(
    document, chapter: Chapter, footer: FooterSpec, *, tmp_image_dir: Path
) -> None:
    """Open a body section, then walk the chapter's blocks."""
    section = document.add_section(WD_SECTION.NEW_PAGE)
    _set_page_number_footer(section, footer)

    chapter_heading = document.add_paragraph()
    _add_korean_run(
        chapter_heading,
        f"Chapter {chapter.number:02d}. {chapter.title}",
        size=18,
        bold=True,
    )
    _set_line_spacing(chapter_heading, 1.5)

    for block in chapter.blocks:
        _render_block(document, block, tmp_image_dir=tmp_image_dir, chapter=chapter)


def _render_block(document, block: Block, *, tmp_image_dir: Path, chapter: Chapter) -> None:
    if isinstance(block, HeadingBlock):
        size = {1: 16, 2: 14, 3: 12}.get(block.level, 12)
        p = document.add_paragraph()
        _set_line_spacing(p, 1.5)
        _add_korean_run(p, block.text, size=size, bold=True)
        return

    if isinstance(block, ParagraphBlock):
        p = document.add_paragraph()
        _set_line_spacing(p, 1.5)
        if block.marker:
            indent_cm = _MARKER_INDENT_CM.get(block.marker, 0.0)
            p.paragraph_format.left_indent = Cm(indent_cm)
            _add_korean_run(p, f"{block.marker}  ", size=11, bold=(block.marker == "n"))
        _add_korean_run(p, block.text, size=11)
        return

    if isinstance(block, TableBlock):
        if block.caption:
            cap_p = document.add_paragraph()
            _set_line_spacing(cap_p, 1.5)
            _add_korean_run(cap_p, f"< {block.caption} >", size=11, bold=True)
        _render_markdown_table(document, block.markdown)
        return

    if isinstance(block, ImageBlock):
        img_path = _resolve_image_path(block.path, tmp_image_dir=tmp_image_dir)
        if img_path is not None and Path(img_path).is_file():
            p = document.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            try:
                p.add_run().add_picture(str(img_path), width=Inches(5.5))
            except Exception:
                _add_korean_run(p, f"[그림 삽입 실패: {block.path}]", size=10)
        else:
            placeholder = document.add_paragraph()
            _add_korean_run(placeholder, f"[그림: {block.path}]", size=10)
        if block.caption:
            cap_p = document.add_paragraph()
            cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _set_line_spacing(cap_p, 1.5)
            _add_korean_run(cap_p, f"< {block.caption} >", size=10, bold=True)
        return

    if isinstance(block, DividerBlock):
        # Should not appear inside chapter.blocks; ignore silently.
        return


def _resolve_image_path(path: str, *, tmp_image_dir: Path) -> str | None:
    """Resolve sentinel paths (``<org_chart>`` etc.) to real PNG files."""
    if path == "<org_chart>":
        # Best-effort: render a stub. Real chart needs CompanyData.org_chart but
        # ProposalDocument has already lost that context — write a placeholder
        # only when a sentinel is hit. The propose pipeline can pre-resolve
        # sentinels before calling build_document; here we skip gracefully.
        return None
    if path == "<task_org_chart>":
        return None
    return path


# ---------------------------------------------------------------------------
# Table rendering
# ---------------------------------------------------------------------------


def _render_markdown_table(document, md: str) -> None:
    """Parse a markdown table out of *md* and emit a DOCX table.

    Handles multi-table blocks (e.g. render_personnel_cards output that
    contains H4 headings + multiple tables) by walking lines and rendering
    headings as paragraphs and contiguous "| ... |" runs as tables.
    """
    lines = md.split("\n")
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue

        # H4 inside personnel cards
        if stripped.startswith("#### "):
            p = document.add_paragraph()
            _set_line_spacing(p, 1.5)
            _add_korean_run(p, stripped[5:].strip(), size=12, bold=True)
            i += 1
            continue
        # In-table prose like "경력사항"
        if not stripped.startswith("|"):
            p = document.add_paragraph()
            _set_line_spacing(p, 1.5)
            _add_korean_run(p, stripped, size=11)
            i += 1
            continue

        rows, next_i = _collect_table_block(lines, i)
        if rows:
            has_header = (
                next_i > i + 1
                and i + 1 < len(lines)
                and _is_separator_row(lines[i + 1])
            )
            _emit_styled_table(document, rows, has_header=has_header)
        i = next_i


def _emit_styled_table(document, rows: list[list[str]], *, has_header: bool) -> None:
    if not rows:
        return
    col_count = max(len(r) for r in rows)
    tbl = document.add_table(rows=len(rows), cols=col_count)
    tbl.style = "Table Grid"
    tbl.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for row_idx, row_data in enumerate(rows):
        tr = tbl.rows[row_idx]
        is_header = has_header and row_idx == 0
        for col_idx in range(col_count):
            cell_text = row_data[col_idx] if col_idx < len(row_data) else ""
            cell = tr.cells[col_idx]
            _set_cell_text(cell, cell_text, bold=is_header, size=10)
            if is_header:
                _set_cell_shading(cell, _STEEL)
                for run in cell.paragraphs[0].runs:
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def build_document(doc: ProposalDocument, out_path: Path) -> Path:
    """Render a :class:`ProposalDocument` to a Word ``.docx`` at *out_path*.

    Layout:
        cover → 제출문 → 목차 → for each chapter: divider page → body section

    Each section is a real Word section break so headers/footers (cover and
    divider get no footer; body sections get the ``- N -`` page-number footer)
    are independent.
    """
    out_path = Path(out_path)
    document = Document()
    document.core_properties.title = doc.cover.project_name

    with tempfile.TemporaryDirectory(prefix="docx_build_") as tmp:
        tmp_dir = Path(tmp)

        _render_cover(document, doc.cover)
        _render_submission_form(document, doc.submission_form)
        _render_toc(document, doc.toc, doc.footer)

        for chapter in doc.chapters:
            _render_divider(document, chapter, doc.footer)
            _render_chapter_body(document, chapter, doc.footer, tmp_image_dir=tmp_dir)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(str(out_path))

    return out_path
