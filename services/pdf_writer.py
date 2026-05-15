"""Markdown → PDF writer using fpdf2.

Public API:
    build(markdown_text, output_path, *, title=None) -> Path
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

import os
import re
from pathlib import Path

from fpdf import FPDF


class PdfValidationError(RuntimeError):
    """Raised when a generated PDF fails structural validation."""


class PdfFontError(RuntimeError):
    """Raised when no CJK-capable font can be resolved for PDF output."""


_FONT_FAMILY = "CJK"
_BODY_SIZE = 11
_HEADING_SIZES = {1: 18, 2: 15, 3: 13}

# Candidate (regular, bold) font paths by platform — first existing wins.
# bold may be None; it then falls back to the regular file.
_FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\malgunbd.ttf"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
    ("/System/Library/Fonts/AppleSDGothicNeo.ttc", None),
]

# Inline emphasis. fpdf2's markdown=True handles **bold**; single-* italic
# is stripped to plain text because CJK fonts almost never carry a true
# italic face, and a synthesised slant on Hangul looks broken.
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")


def _resolve_fonts() -> tuple[str, str]:
    """Return (regular_path, bold_path). bold_path falls back to regular.

    Honors the KIMBISEO_PDF_FONT_PATH override (used for both styles).
    Raises PdfFontError if nothing usable is found.
    """
    override = os.environ.get("KIMBISEO_PDF_FONT_PATH", "").strip()
    if override:
        if not Path(override).is_file():
            raise PdfFontError(
                f"KIMBISEO_PDF_FONT_PATH가 가리키는 파일이 없습니다: {override}"
            )
        return override, override

    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).is_file():
            bold_path = bold if (bold and Path(bold).is_file()) else regular
            return regular, bold_path

    raise PdfFontError(
        "PDF 출력을 위한 한글 폰트를 찾지 못했습니다. KIMBISEO_PDF_FONT_PATH "
        "환경 변수에 .ttf/.ttc 경로를 지정하거나, Linux에서는 `fonts-noto-cjk` "
        "패키지를 설치하세요."
    )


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
