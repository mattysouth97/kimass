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


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def build_document(doc: ProposalDocument, out_path: Path) -> Path:
    """Render *doc* to a .pptx at *out_path*. (v1 — cover + dividers only.)"""
    out_path = Path(out_path)
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H

    _render_cover_slide(prs, doc.cover)
    for chapter in doc.chapters:
        _render_divider_slide(prs, chapter)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path
