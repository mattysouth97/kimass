"""ProposalDocument → PowerPoint (.pptx) writer using python-pptx.

A second delivery surface for the same ``ProposalDocument`` the docx/pdf/hwpx
writers consume. Renders a cover slide, then per chapter a full-bleed divider
slide and one content slide per heading group (tables/images get their own
slides).

Korean text uses Malgun Gothic via ``run.font.name``. PowerPoint — unlike Word
— falls back to the latin font slot for East-Asian glyphs, so this is usually
enough; if hangul mis-renders, add an ``<a:ea>`` element in ``_add_line``.

Public API:
    build_document(doc: ProposalDocument, out_path: Path) -> Path
    validate(path: Path) -> None   # raises PptxValidationError
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from services.proposal_document import (
    Chapter,
    CoverPage,
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    ProposalDocument,
    TableBlock,
)


class PptxValidationError(RuntimeError):
    """Raised when a .pptx file fails structural validation."""


_KOREAN_FONT = "맑은 고딕"
_NAVY = RGBColor(0x1F, 0x3A, 0x5F)
_STEEL = RGBColor(0x4A, 0x6F, 0xA5)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)

_SLIDE_W = Inches(13.333)
_SLIDE_H = Inches(7.5)


# ---------------------------------------------------------------------------
# Low-level slide helpers
# ---------------------------------------------------------------------------


def _blank_slide(prs):
    """Add and return a blank slide (layout index 6 in the default template)."""
    return prs.slides.add_slide(prs.slide_layouts[6])


def _add_textbox(slide, left, top, width, height):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    return tf


def _add_line(tf, text, *, size, bold=False, color=_NAVY, align=PP_ALIGN.LEFT):
    """Append a line to text frame *tf*; reuse the initial empty paragraph."""
    if len(tf.paragraphs) == 1 and not tf.paragraphs[0].runs:
        para = tf.paragraphs[0]
    else:
        para = tf.add_paragraph()
    para.alignment = align
    run = para.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = _KOREAN_FONT
    run.font.color.rgb = color
    return para


def _fill_slide(slide, rgb: RGBColor) -> None:
    """Paint the whole slide *rgb* via a send-to-back rectangle."""
    rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _SLIDE_W, _SLIDE_H)
    rect.fill.solid()
    rect.fill.fore_color.rgb = rgb
    rect.line.fill.background()
    sp_tree = slide.shapes._spTree
    sp_tree.remove(rect._element)
    sp_tree.insert(2, rect._element)


# ---------------------------------------------------------------------------
# Slide builders
# ---------------------------------------------------------------------------


def _render_cover_slide(prs, cover: CoverPage) -> None:
    slide = _blank_slide(prs)
    _fill_slide(slide, _NAVY)
    title_tf = _add_textbox(slide, Inches(1.0), Inches(2.6), Inches(11.33), Inches(2.2))
    title_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    _add_line(title_tf, cover.project_name, size=36, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)
    org_tf = _add_textbox(slide, Inches(1.0), Inches(5.2), Inches(11.33), Inches(0.9))
    _add_line(org_tf, cover.organization_name, size=20,
              color=_WHITE, align=PP_ALIGN.CENTER)


def _render_divider_slide(prs, chapter: Chapter) -> None:
    slide = _blank_slide(prs)
    _fill_slide(slide, _NAVY)
    ch_tf = _add_textbox(slide, Inches(1.0), Inches(2.8), Inches(11.33), Inches(1.4))
    _add_line(ch_tf, f"Chapter {chapter.number:02d}", size=40, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)
    title_tf = _add_textbox(slide, Inches(1.0), Inches(4.3), Inches(11.33), Inches(1.2))
    _add_line(title_tf, chapter.title, size=28, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)


def _new_titled_slide(prs, title: str):
    """Blank slide with a navy title bar across the top. Returns the slide."""
    slide = _blank_slide(prs)
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _SLIDE_W, Inches(1.0))
    bar.fill.solid()
    bar.fill.fore_color.rgb = _NAVY
    bar.line.fill.background()
    tf = bar.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = Inches(0.5)
    _add_line(tf, title, size=22, bold=True, color=_WHITE)
    return slide


def _group_by_heading(chapter: Chapter) -> list[tuple[str, list]]:
    """Split a chapter's blocks into (slide_title, blocks) groups by heading.

    A new group starts at every HeadingBlock. Blocks before the first heading
    group under the chapter title. Empty groups are dropped.
    """
    groups: list[tuple[str, list]] = []
    title = chapter.title
    blocks: list = []
    for block in chapter.blocks:
        if isinstance(block, HeadingBlock):
            groups.append((title, blocks))
            title = block.text
            blocks = []
        else:
            blocks.append(block)
    groups.append((title, blocks))
    non_empty = [(t, b) for t, b in groups if b]
    return non_empty or [(chapter.title, [])]


def _parse_md_table(md: str) -> tuple[list[str], list[list[str]]]:
    """Parse one markdown table out of *md* → (header, data_rows)."""
    table_lines = [ln.strip() for ln in md.splitlines() if ln.strip().startswith("|")]
    if len(table_lines) < 2:
        return [], []

    def _cells(line: str) -> list[str]:
        line = line.strip()
        if line.startswith("|"):
            line = line[1:]
        if line.endswith("|"):
            line = line[:-1]
        return [c.strip() for c in line.split("|")]

    header = _cells(table_lines[0])
    rows: list[list[str]] = []
    for line in table_lines[1:]:
        cells = _cells(line)
        if all(set(cell) <= set("-: ") for cell in cells):
            continue  # separator row
        rows.append(cells)
    return header, rows


def _set_cell(cell, text: str, *, bold: bool, color: RGBColor, fill) -> None:
    if fill is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
    cell.text = ""
    para = cell.text_frame.paragraphs[0]
    run = para.add_run()
    run.text = text
    run.font.size = Pt(11)
    run.font.bold = bold
    run.font.name = _KOREAN_FONT
    run.font.color.rgb = color


def _render_table_block(slide, table_block: TableBlock) -> None:
    header, rows = _parse_md_table(table_block.markdown)
    if not header:
        return
    n_rows = len(rows) + 1
    # Guard against ragged markdown: _parse_md_table splits on '|' without
    # normalizing width, so a data row wider than the header must still get
    # enough columns or its extra cells are silently dropped on this surface.
    n_cols = max(len(header), max((len(r) for r in rows), default=0))
    graphic = slide.shapes.add_table(
        n_rows, n_cols,
        Inches(0.7), Inches(1.5), Inches(12.0), Inches(min(5.4, 0.5 * n_rows)),
    )
    table = graphic.table
    for col, text in enumerate(header):
        _set_cell(table.cell(0, col), text, bold=True, color=_WHITE, fill=_STEEL)
    for r, row in enumerate(rows, start=1):
        for col in range(n_cols):
            text = row[col] if col < len(row) else ""
            _set_cell(table.cell(r, col), text, bold=False, color=_NAVY, fill=None)


def _render_content_slide(prs, title: str, blocks: list) -> None:
    """One heading group → a body slide; tables/images get their own slides.

    The body slide is rendered only when the group has prose to show — or has
    nothing else at all, so a content-free heading group still yields one
    slide. A heading group of tables/images only skips the empty body slide.
    """
    paragraphs = [b for b in blocks if isinstance(b, ParagraphBlock)]
    tables = [b for b in blocks if isinstance(b, TableBlock)]
    images = [b for b in blocks if isinstance(b, ImageBlock)]

    if paragraphs or not (tables or images):
        slide = _new_titled_slide(prs, title)
        body_tf = _add_textbox(slide, Inches(0.7), Inches(1.4), Inches(12.0), Inches(5.4))
        for block in paragraphs:
            prefix = f"{block.marker} " if block.marker else ""
            _add_line(body_tf, f"{prefix}{block.text}", size=16, color=_NAVY)
        if not paragraphs:
            _add_line(body_tf, "", size=16, color=_NAVY)

    for table_block in tables:
        table_slide = _new_titled_slide(prs, table_block.caption or title)
        _render_table_block(table_slide, table_block)

    for image_block in images:
        path = image_block.path
        if path and not path.startswith("<") and Path(path).is_file():
            image_slide = _new_titled_slide(prs, image_block.caption or title)
            image_slide.shapes.add_picture(
                path, Inches(1.5), Inches(1.6), height=Inches(5.0)
            )


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def build_document(doc: ProposalDocument, out_path: Path) -> Path:
    """Render *doc* to a .pptx at *out_path*.

    Layout: cover slide → per chapter (divider slide → one content slide per
    heading group, plus one slide per table / embeddable image).
    """
    out_path = Path(out_path)
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H

    _render_cover_slide(prs, doc.cover)
    for chapter in doc.chapters:
        _render_divider_slide(prs, chapter)
        for title, blocks in _group_by_heading(chapter):
            _render_content_slide(prs, title, blocks)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate(path: Path) -> None:
    """Verify *path* re-opens as a valid .pptx.

    Raises:
        PptxValidationError: if the file cannot be opened by python-pptx.
    """
    path = Path(path)
    try:
        Presentation(str(path))
    except Exception as exc:  # noqa: BLE001
        raise PptxValidationError(
            f".pptx 파일 검증 실패: {path.name} — {exc}"
        ) from exc
