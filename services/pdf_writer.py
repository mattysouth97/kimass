"""Markdown → PDF writer using fpdf2.

Public API:
    build(markdown_text, output_path, *, title=None) -> Path
    build_document(doc: ProposalDocument, output_path: Path) -> Path
    validate(path) -> None  # raises PdfValidationError on failure

Sibling of services/docx_writer.py — parses the SAME markdown subset
(headings, lists, bold/italic, tables) and emits a PDF instead of a .docx.

Korean text requires an embedded CJK TrueType font. Resolution order:
    1. KIMBISEO_PDF_FONT_PATH env var (absolute path to a .ttf/.ttc)
    2. Windows: C:/Windows/Fonts/malgun.ttf (Malgun Gothic — ships with
       every Korean-capable Windows install)
    3. Linux: Noto Sans CJK locations (install via `fonts-noto-cjk`)
    4. macOS: AppleSDGothicNeo
A clear PdfFontError is raised if none is found — fpdf2's built-in fonts
are Latin-1 only and would silently mangle Hangul.
"""

import re
import tempfile
from pathlib import Path

from fpdf import FPDF

from services import chart_render as _chart_render
from services import fonts as _fonts
from services.fonts import PdfFontError  # noqa: F401  (re-export for callers)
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
)


class PdfValidationError(RuntimeError):
    """Raised when a generated PDF fails structural validation."""


_FONT_FAMILY = "CJK"
_BODY_SIZE = 11
_HEADING_SIZES = {1: 18, 2: 15, 3: 13}

# Backward-compat shim: tests patch this list directly. The real lookup table
# lives at services.fonts.FONT_CANDIDATES; _resolve_fonts forwards through to
# the shared helper so the env-override / fallback logic stays in one place.
_FONT_CANDIDATES = _fonts.FONT_CANDIDATES

# Inline emphasis. fpdf2's markdown=True handles **bold**; single-* italic
# is stripped to plain text because CJK fonts almost never carry a true
# italic face, and a synthesised slant on Hangul looks broken.
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")


def _resolve_fonts() -> tuple[str, str]:
    """Return (regular_path, bold_path). Thin shim over services.fonts.

    Tests patch this module's `_FONT_CANDIDATES` attribute, so we forward
    the current value of that name (not a captured-at-import copy) into the
    shared resolver.
    """
    return _fonts.resolve_korean_fonts(_FONT_CANDIDATES)


def _strip_italic(text: str) -> str:
    """Remove single-* italic markers; leave **bold** for fpdf2 markdown."""
    return _ITALIC_RE.sub(r"\1", text)


def _is_separator_row(row: str) -> bool:
    """Return True if row is a markdown table separator like |---|---|."""
    stripped = row.strip().strip("|")
    return all(
        cell.strip().lstrip(":").rstrip(":").replace("-", "") == ""
        for cell in stripped.split("|")
    )


def _parse_table_row(row: str) -> list[str]:
    """Parse a markdown table row into a list of cell strings."""
    stripped = row.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _collect_table_block(lines: list[str], start: int) -> tuple[list[list[str]], int]:
    """Collect consecutive table lines from *start*, dropping separator rows.

    Returns (rows_without_separators, next_line_index).
    """
    i = start
    raw: list[str] = []
    while i < len(lines) and lines[i].strip().startswith("|"):
        raw.append(lines[i])
        i += 1
    rows = [_parse_table_row(ln) for ln in raw if not _is_separator_row(ln)]
    return rows, i


def build(
    markdown_text: str,
    output_path: Path,
    *,
    title: str | None = None,
) -> Path:
    """Convert *markdown_text* to a PDF at *output_path*.

    Supported markdown constructs (same subset as docx_writer):
        # H1 / ## H2 / ### H3 → sized + bold heading
        - item / * item       → bullet line
        1. item               → numbered line
        **bold**              → bold run (via fpdf2 markdown); *italic* → plain
        | table |             → fpdf2 table (row 1 = header if row 2 is ---)
        everything else       → body paragraph

    Args:
        markdown_text: Source markdown string.
        output_path: Destination path (overwritten if present).
        title: Optional document title stored in PDF metadata.

    Returns:
        output_path (resolved).

    Raises:
        PdfFontError: If no CJK-capable font can be resolved.
    """
    regular_path, bold_path = _resolve_fonts()

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    # Register all four styles so fpdf2 markdown=True never hits an
    # unregistered style. Italic maps to regular (no CJK italic face).
    pdf.add_font(_FONT_FAMILY, "", regular_path)
    pdf.add_font(_FONT_FAMILY, "B", bold_path)
    pdf.add_font(_FONT_FAMILY, "I", regular_path)
    pdf.add_font(_FONT_FAMILY, "BI", bold_path)

    if title:
        pdf.set_title(title)

    pdf.add_page()
    pdf.set_font(_FONT_FAMILY, "", _BODY_SIZE)

    lines = markdown_text.splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()

        if not stripped:
            i += 1
            continue

        # Headings — sized + bold, then reset to body
        heading_level = 0
        if stripped.startswith("### "):
            heading_level, content = 3, stripped[4:].strip()
        elif stripped.startswith("## "):
            heading_level, content = 2, stripped[3:].strip()
        elif stripped.startswith("# "):
            heading_level, content = 1, stripped[2:].strip()

        if heading_level:
            pdf.ln(2)
            pdf.set_font(_FONT_FAMILY, "B", _HEADING_SIZES[heading_level])
            pdf.multi_cell(0, _HEADING_SIZES[heading_level] * 0.5,
                           _strip_italic(content),
                           new_x="LMARGIN", new_y="NEXT", markdown=True)
            pdf.set_font(_FONT_FAMILY, "", _BODY_SIZE)
            pdf.ln(1)
            i += 1
            continue

        # Bullet list
        if re.match(r"^[-*]\s+", stripped):
            text = re.sub(r"^[-*]\s+", "", stripped)
            pdf.multi_cell(0, _BODY_SIZE * 0.6, "•  " + _strip_italic(text),
                           new_x="LMARGIN", new_y="NEXT", markdown=True)
            i += 1
            continue

        # Numbered list — keep the original number
        num_match = re.match(r"^(\d+)\.\s+(.*)", stripped)
        if num_match:
            text = f"{num_match.group(1)}.  {_strip_italic(num_match.group(2))}"
            pdf.multi_cell(0, _BODY_SIZE * 0.6, text,
                           new_x="LMARGIN", new_y="NEXT", markdown=True)
            i += 1
            continue

        # Table block
        if stripped.startswith("|"):
            rows, next_i = _collect_table_block(lines, i)
            if rows:
                # Header detection: original second line is a separator row.
                has_header = next_i > i + 1 and _is_separator_row(lines[i + 1])
                with pdf.table(first_row_as_headings=has_header) as table:
                    for data_row in rows:
                        trow = table.row()
                        for cell_text in data_row:
                            trow.cell(_strip_italic(cell_text))
                pdf.ln(2)
            i = next_i
            continue

        # Body paragraph
        pdf.multi_cell(0, _BODY_SIZE * 0.6, _strip_italic(stripped),
                       new_x="LMARGIN", new_y="NEXT", markdown=True)
        i += 1

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(output_path))
    return output_path


# ---------------------------------------------------------------------------
# Phase 4a — ProposalDocument-aware PDF rendering (Korean public-RFP scaffold)
# ---------------------------------------------------------------------------

# Palette (roadmap §2.5)
_COLOR_PRIMARY = (0x1F, 0x3A, 0x5F)   # navy — h1, chapter headers, cover lines
_COLOR_SECONDARY = (0x4A, 0x6F, 0xA5)  # steel blue — h2, table header fill
_COLOR_BORDER = (0xB0, 0xB7, 0xBF)    # gray — table borders
_COLOR_BODY = (0x1A, 0x1A, 0x1A)      # near-black body text
_COLOR_FOOTER_GRAY = (0x70, 0x70, 0x70)
_COLOR_WHITE = (0xFF, 0xFF, 0xFF)

# Bullet indent (mm) by marker level
_BULLET_INDENT_MM = {"n": 0, "Ÿ": 12, "-": 24, "ㆍ": 36}

# Heading sizes for the ProposalDocument flow (slightly larger than the
# plain-markdown build() flow because the formal layout has more vertical room).
_DOC_HEADING_SIZES = {1: 18, 2: 14, 3: 12}
_DOC_BODY_SIZE = 11
_DOC_LINE_HEIGHT_MM = 7  # ~1.5x line spacing at 11pt body


class _ProposalPDF(FPDF):
    """fpdf2 subclass with a per-page footer that honors `_no_page_number`.

    The footer renders `- N -` centered on body pages, project name (gray,
    small) on the left, organization name on the right. Cover pages and
    chapter dividers set `_no_page_number = True` to suppress the page-no.
    """

    def __init__(self, footer_spec: FooterSpec | None = None) -> None:
        super().__init__()
        self._footer_spec = footer_spec
        self._no_page_number = False

    def footer(self) -> None:  # noqa: D401 — fpdf2 hook
        if self._footer_spec is None or self._no_page_number:
            return
        # Position 15mm from bottom
        self.set_y(-15)
        self.set_font(_FONT_FAMILY, "", 9)
        self.set_text_color(*_COLOR_FOOTER_GRAY)
        # Left: project name; right: organization name; center: page number
        page_w = self.w - self.l_margin - self.r_margin
        col_w = page_w / 3
        self.cell(col_w, 6, self._footer_spec.project_name, align="L")
        self.cell(col_w, 6, f"- {self.page_no()} -", align="C")
        self.cell(col_w, 6, self._footer_spec.organization, align="R")
        # Reset for body
        self.set_text_color(*_COLOR_BODY)


def _make_proposal_pdf(footer_spec: FooterSpec | None = None) -> _ProposalPDF:
    regular_path, bold_path = _resolve_fonts()
    pdf = _ProposalPDF(footer_spec=footer_spec)
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_font(_FONT_FAMILY, "", regular_path)
    pdf.add_font(_FONT_FAMILY, "B", bold_path)
    pdf.add_font(_FONT_FAMILY, "I", regular_path)
    pdf.add_font(_FONT_FAMILY, "BI", bold_path)
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
    pdf.set_text_color(*_COLOR_BODY)
    return pdf


def _render_cover(pdf: _ProposalPDF, cover: CoverPage) -> None:
    """First page: client logo, horizontal lines bracketing the project name,
    `[ 제 안 서 ]` widened, then organization name."""
    pdf._no_page_number = True
    pdf.add_page()

    # Optional client logo (top, centered)
    if cover.client_logo_path and Path(cover.client_logo_path).is_file():
        try:
            pdf.image(cover.client_logo_path, x=(pdf.w - 40) / 2, y=30, w=40)
        except Exception:  # noqa: BLE001 — logo failure must not break the cover
            pass

    pdf.set_y(80)

    # Top horizontal rule
    pdf.set_draw_color(*_COLOR_PRIMARY)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin + 10, pdf.get_y(), pdf.w - pdf.r_margin - 10, pdf.get_y())
    pdf.ln(8)

    # Project name (large, primary color)
    pdf.set_font(_FONT_FAMILY, "B", 22)
    pdf.set_text_color(*_COLOR_PRIMARY)
    pdf.multi_cell(0, 14, cover.project_name, align="C",
                   new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Bottom horizontal rule
    pdf.line(pdf.l_margin + 10, pdf.get_y(), pdf.w - pdf.r_margin - 10, pdf.get_y())
    pdf.ln(28)

    # `[ 제 안 서 ]` — widened tracking via interspersed spaces
    pdf.set_font(_FONT_FAMILY, "B", 36)
    pdf.cell(0, 22, "[  제  안  서  ]", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(40)

    # 수행기관
    pdf.set_font(_FONT_FAMILY, "B", 16)
    pdf.set_text_color(*_COLOR_BODY)
    pdf.cell(0, 12, cover.organization_name, align="C",
             new_x="LMARGIN", new_y="NEXT")


def _render_submission_form(pdf: _ProposalPDF, sf: SubmissionForm) -> None:
    """제출문 page — table of meta fields + closing sentence + salutation."""
    pdf._no_page_number = True
    pdf.add_page()

    pdf.set_font(_FONT_FAMILY, "B", 20)
    pdf.set_text_color(*_COLOR_PRIMARY)
    pdf.cell(0, 14, "제 출 문", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(10)

    pdf.set_text_color(*_COLOR_BODY)
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)

    rows = [
        ("용역명", sf.project_name),
        ("수행자", sf.organization),
        ("사업관리자", sf.pm),
        ("사업기간", sf.period),
        ("참여인력", sf.participants),
        ("실무담당자", sf.contact),
    ]
    label_w = 40
    value_w = pdf.w - pdf.l_margin - pdf.r_margin - label_w
    row_h = 9
    pdf.set_draw_color(*_COLOR_BORDER)
    pdf.set_line_width(0.2)
    for label, value in rows:
        pdf.set_font(_FONT_FAMILY, "B", _DOC_BODY_SIZE)
        pdf.set_fill_color(*_COLOR_SECONDARY)
        pdf.set_text_color(*_COLOR_WHITE)
        pdf.cell(label_w, row_h, label, border=1, fill=True, align="C")
        pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
        pdf.set_text_color(*_COLOR_BODY)
        pdf.cell(value_w, row_h, value, border=1, align="L",
                 new_x="LMARGIN", new_y="NEXT")

    pdf.ln(14)
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
    pdf.multi_cell(
        0,
        _DOC_LINE_HEIGHT_MM,
        "위 용역에 대한 제안서를 붙임과 같이 제출합니다.",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(18)

    pdf.cell(0, 8, f"제출일자: {sf.submitted_at}", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.cell(0, 8, f"사업관리자: {sf.pm}", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.cell(0, 8, f"신청기관장: {sf.organization}", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(18)

    pdf.set_font(_FONT_FAMILY, "B", 14)
    pdf.cell(0, 10, sf.salutation, align="C",
             new_x="LMARGIN", new_y="NEXT")


def _render_toc(pdf: _ProposalPDF, chapters: list[Chapter]) -> None:
    """Table of contents — chapter list. Body page (page number on)."""
    pdf._no_page_number = False
    pdf.add_page()
    pdf.set_font(_FONT_FAMILY, "B", _DOC_HEADING_SIZES[1])
    pdf.set_text_color(*_COLOR_PRIMARY)
    pdf.cell(0, 14, "목 차", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
    pdf.set_text_color(*_COLOR_BODY)
    for ch in chapters:
        line = f"Chapter {ch.number:02d}    {ch.title}"
        pdf.cell(0, _DOC_LINE_HEIGHT_MM, line, align="L",
                 new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)


def _render_chapter_divider(pdf: _ProposalPDF, divider: DividerBlock,
                            project_name: str) -> None:
    """Full-page divider: 'Chapter NN' over chapter title (centered, primary)."""
    pdf._no_page_number = True
    pdf.add_page()
    pdf.ln(90)
    pdf.set_font(_FONT_FAMILY, "B", 28)
    pdf.set_text_color(*_COLOR_PRIMARY)
    pdf.cell(0, 16, f"Chapter {divider.chapter_no:02d}", align="C",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_font(_FONT_FAMILY, "B", 22)
    pdf.cell(0, 14, divider.chapter_title, align="C",
             new_x="LMARGIN", new_y="NEXT")

    # Small project-name footer (no page number on dividers)
    pdf.set_y(-25)
    pdf.set_font(_FONT_FAMILY, "", 9)
    pdf.set_text_color(*_COLOR_FOOTER_GRAY)
    pdf.cell(0, 6, project_name, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*_COLOR_BODY)


def _render_heading_block(pdf: _ProposalPDF, block: HeadingBlock) -> None:
    pdf._no_page_number = False
    size = _DOC_HEADING_SIZES.get(block.level, _DOC_BODY_SIZE)
    pdf.ln(3)
    pdf.set_font(_FONT_FAMILY, "B", size)
    if block.level == 1:
        pdf.set_text_color(*_COLOR_PRIMARY)
    elif block.level == 2:
        pdf.set_text_color(*_COLOR_SECONDARY)
    else:
        pdf.set_text_color(*_COLOR_BODY)
    pdf.multi_cell(0, size * 0.55, _strip_italic(block.text),
                   new_x="LMARGIN", new_y="NEXT", markdown=True)
    pdf.set_text_color(*_COLOR_BODY)
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
    pdf.ln(1)


def _render_paragraph_block(pdf: _ProposalPDF, block: ParagraphBlock) -> None:
    pdf._no_page_number = False
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
    pdf.set_text_color(*_COLOR_BODY)
    indent = _BULLET_INDENT_MM.get(block.marker, 0)
    text = _strip_italic(block.text)
    if block.marker:
        line = f"{block.marker}  {text}"
    else:
        line = text
    # Manual left margin shift for indent levels
    if indent:
        pdf.set_x(pdf.l_margin + indent)
        usable_w = pdf.w - pdf.r_margin - (pdf.l_margin + indent)
    else:
        usable_w = 0
    pdf.multi_cell(usable_w, _DOC_LINE_HEIGHT_MM, line,
                   new_x="LMARGIN", new_y="NEXT", markdown=True)


def _render_table_block(pdf: _ProposalPDF, block: TableBlock) -> None:
    """Render a markdown table with bordered cells; header row uses secondary fill."""
    pdf._no_page_number = False
    # Caption above the table
    if block.caption:
        pdf.ln(2)
        pdf.set_font(_FONT_FAMILY, "B", _DOC_BODY_SIZE)
        pdf.set_text_color(*_COLOR_BODY)
        pdf.cell(0, 6, f"< {block.caption} >", align="L",
                 new_x="LMARGIN", new_y="NEXT")

    md_lines = [ln for ln in block.markdown.splitlines() if ln.strip()]
    if not md_lines:
        return

    # The TableBlock markdown may contain prose / sub-headings interleaved with
    # multiple tables (e.g. personnel cards). Walk the lines and dispatch:
    i = 0
    while i < len(md_lines):
        line = md_lines[i]
        if line.lstrip().startswith("|"):
            # Collect contiguous table rows
            rows, next_i = _collect_table_block(md_lines, i)
            has_header = (
                next_i > i + 1
                and i + 1 < len(md_lines)
                and _is_separator_row(md_lines[i + 1])
            )
            if rows:
                _draw_bordered_table(pdf, rows, has_header=has_header)
            i = next_i
            continue
        # Sub-heading (####) or prose inside a personnel-cards TableBlock
        if line.startswith("#"):
            stripped = line.lstrip("#").strip()
            pdf.ln(2)
            pdf.set_font(_FONT_FAMILY, "B", _DOC_BODY_SIZE + 1)
            pdf.set_text_color(*_COLOR_SECONDARY)
            pdf.multi_cell(0, 6, stripped,
                           new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(*_COLOR_BODY)
            pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
        else:
            pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
            pdf.multi_cell(0, _DOC_LINE_HEIGHT_MM, _strip_italic(line),
                           new_x="LMARGIN", new_y="NEXT")
        i += 1


def _draw_bordered_table(pdf: _ProposalPDF, rows: list[list[str]],
                         *, has_header: bool) -> None:
    if not rows:
        return
    pdf.set_draw_color(*_COLOR_BORDER)
    pdf.set_line_width(0.2)
    ncols = max(len(r) for r in rows)
    page_w = pdf.w - pdf.l_margin - pdf.r_margin
    col_w = page_w / ncols
    row_h = 8

    for idx, row in enumerate(rows):
        is_header = has_header and idx == 0
        if is_header:
            pdf.set_fill_color(*_COLOR_SECONDARY)
            pdf.set_text_color(*_COLOR_WHITE)
            pdf.set_font(_FONT_FAMILY, "B", _DOC_BODY_SIZE)
        else:
            pdf.set_fill_color(*_COLOR_WHITE)
            pdf.set_text_color(*_COLOR_BODY)
            pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)
        # Pad short rows
        padded = list(row) + [""] * (ncols - len(row))
        for c_idx, cell in enumerate(padded):
            is_last = c_idx == ncols - 1
            pdf.cell(
                col_w, row_h, _strip_italic(cell),
                border=1, fill=is_header, align="C",
                new_x="LMARGIN" if is_last else "RIGHT",
                new_y="NEXT" if is_last else "TOP",
            )
    pdf.ln(2)
    pdf.set_text_color(*_COLOR_BODY)
    pdf.set_font(_FONT_FAMILY, "", _DOC_BODY_SIZE)


def _render_image_block(pdf: _ProposalPDF, block: ImageBlock,
                        company_org_chart=None) -> None:
    """Embed an ImageBlock. Sentinels trigger chart_render fallbacks."""
    pdf._no_page_number = False
    if block.caption:
        pdf.ln(2)
        pdf.set_font(_FONT_FAMILY, "B", _DOC_BODY_SIZE)
        pdf.cell(0, 6, f"< {block.caption} >", align="L",
                 new_x="LMARGIN", new_y="NEXT")

    img_path: Path | None = None
    tmp_path: Path | None = None

    if block.path == "<org_chart>":
        if company_org_chart is not None:
            tmp_path = Path(tempfile.mkstemp(suffix=".png", prefix="org_chart_")[1])
            try:
                _chart_render.render_org_chart_png(company_org_chart, tmp_path)
                img_path = tmp_path
            except Exception:  # noqa: BLE001
                img_path = None
    elif block.path == "<task_org_chart>":
        # Phase 4a does not have direct access to PM/advisors here; skip
        # silently — Phase 5 (pipeline) can pre-render and pass a real path.
        img_path = None
    else:
        candidate = Path(block.path)
        if candidate.is_file():
            img_path = candidate

    if img_path is not None:
        try:
            page_w = pdf.w - pdf.l_margin - pdf.r_margin
            pdf.image(str(img_path), w=min(page_w, 160))
            pdf.ln(2)
        except Exception:  # noqa: BLE001 — never let an image abort the whole PDF
            pass
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def _render_block(pdf: _ProposalPDF, block, *, company_org_chart=None) -> None:
    if isinstance(block, HeadingBlock):
        _render_heading_block(pdf, block)
    elif isinstance(block, ParagraphBlock):
        _render_paragraph_block(pdf, block)
    elif isinstance(block, TableBlock):
        _render_table_block(pdf, block)
    elif isinstance(block, ImageBlock):
        _render_image_block(pdf, block, company_org_chart=company_org_chart)
    elif isinstance(block, DividerBlock):
        # In-place divider (rare — usually rendered explicitly per-chapter)
        _render_chapter_divider(pdf, block, project_name="")


def build_document(
    doc: ProposalDocument,
    output_path: Path,
    *,
    company_org_chart=None,
) -> Path:
    """Render *doc* (a fully-built ``ProposalDocument``) to a PDF at *output_path*.

    Sequence: cover → submission_form → toc → for each chapter: divider page,
    then dispatch each block to the right renderer.

    Args:
        doc: ``ProposalDocument`` built by ``proposal_document.build_document``.
        output_path: Destination .pdf path (parent dirs created if needed).
        company_org_chart: Optional ``OrgNode`` used to render the
            ``<org_chart>`` sentinel via ``chart_render.render_org_chart_png``.
            When None, the sentinel is silently skipped.

    Returns:
        Resolved output_path.
    """
    pdf = _make_proposal_pdf(footer_spec=doc.footer)

    _render_cover(pdf, doc.cover)
    _render_submission_form(pdf, doc.submission_form)
    _render_toc(pdf, doc.chapters)

    for chapter in doc.chapters:
        _render_chapter_divider(
            pdf,
            DividerBlock(chapter_no=chapter.number, chapter_title=chapter.title),
            project_name=doc.footer.project_name,
        )
        for block in chapter.blocks:
            _render_block(pdf, block, company_org_chart=company_org_chart)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(output_path))
    return output_path


def validate(path: Path) -> None:
    """Verify that *path* is a non-empty, well-formed PDF.

    Checks the %PDF- magic header and the %%EOF trailer — enough to catch
    a truncated or zero-byte write without pulling in a full PDF parser.

    Raises:
        PdfValidationError: If the file is missing, empty, or malformed.
    """
    path = Path(path)
    if not path.is_file():
        raise PdfValidationError(f"PDF 파일이 존재하지 않습니다: {path}")
    data = path.read_bytes()
    if len(data) < 32:
        raise PdfValidationError(f"PDF 파일이 너무 작습니다 ({len(data)} bytes): {path.name}")
    if not data.startswith(b"%PDF-"):
        raise PdfValidationError(f"PDF 매직 헤더가 없습니다: {path.name}")
    if b"%%EOF" not in data[-1024:]:
        raise PdfValidationError(f"PDF 트레일러(%%EOF)가 없습니다 — 파일이 잘렸을 수 있습니다: {path.name}")
