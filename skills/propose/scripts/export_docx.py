"""Convert a Markdown proposal draft to DOCX using python-docx.

No pandoc dependency — pandoc is not guaranteed on Windows analyst laptops.
Supports: headings (# through ####), paragraphs, bullet lists (-, *, +),
numbered lists (1. 2. etc.), bold (**x**), italic (*x*), and literal inline
citation tokens of the form [src: artifact#locator].

Korean rendering: sets Malgun Gothic (맑은 고딕) on the Normal style's East-Asian
run so CJK glyphs do not fall back to the default serif and produce tofu boxes
in some Word builds.

Usage:
    python export_docx.py <input.md> <output.docx>
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt


KOREAN_FONT = "맑은 고딕"
FALLBACK_FONT = "Malgun Gothic"


def _set_korean_font(document: Document) -> None:
    for style_name in ("Normal", "List Bullet", "List Number"):
        try:
            style = document.styles[style_name]
        except KeyError:
            continue
        style.font.name = FALLBACK_FONT
        style.font.size = Pt(11)
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), KOREAN_FONT)
        rfonts.set(qn("w:ascii"), FALLBACK_FONT)
        rfonts.set(qn("w:hAnsi"), FALLBACK_FONT)


INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
INLINE_ITALIC = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _add_runs(paragraph, text: str) -> None:
    cursor = 0
    tokens: list[tuple[int, int, str, str]] = []
    for match in INLINE_BOLD.finditer(text):
        tokens.append((match.start(), match.end(), "bold", match.group(1)))
    for match in INLINE_ITALIC.finditer(text):
        tokens.append((match.start(), match.end(), "italic", match.group(1)))
    tokens.sort(key=lambda t: (t[0], t[1]))
    filtered: list[tuple[int, int, str, str]] = []
    last_end = -1
    for start, end, kind, content in tokens:
        if start < last_end:
            continue
        filtered.append((start, end, kind, content))
        last_end = end
    for start, end, kind, content in filtered:
        if start > cursor:
            paragraph.add_run(text[cursor:start])
        run = paragraph.add_run(content)
        if kind == "bold":
            run.bold = True
        else:
            run.italic = True
        cursor = end
    if cursor < len(text):
        paragraph.add_run(text[cursor:])


HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
NUMBERED_RE = re.compile(r"^\s*\d+\.\s+(.*)$")


def markdown_to_docx(markdown_text: str, output_path: Path) -> None:
    doc = Document()
    _set_korean_font(doc)
    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            doc.add_paragraph("")
            continue
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            doc.add_heading(heading.group(2).strip(), level=level)
            continue
        bullet = BULLET_RE.match(line)
        if bullet:
            p = doc.add_paragraph(style="List Bullet")
            _add_runs(p, bullet.group(1))
            continue
        numbered = NUMBERED_RE.match(line)
        if numbered:
            p = doc.add_paragraph(style="List Number")
            _add_runs(p, numbered.group(1))
            continue
        p = doc.add_paragraph()
        _add_runs(p, line)
    doc.save(str(output_path))


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    md_path = Path(argv[1])
    docx_path = Path(argv[2])
    if not md_path.exists():
        print(f"ERROR: file not found: {md_path}", file=sys.stderr)
        return 2
    docx_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_to_docx(md_path.read_text(encoding="utf-8"), docx_path)
    # Round-trip sanity: re-open the file to confirm it is a valid docx.
    Document(str(docx_path))
    print(f"OK: wrote {docx_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
