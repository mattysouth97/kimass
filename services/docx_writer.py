"""Markdown → Microsoft Word (.docx) writer using python-docx.

Public API:
    build(markdown_text, output_path, *, title=None) -> Path
    validate(path) -> None  # raises DocxValidationError on failure
"""

import re
from pathlib import Path

import docx
from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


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
