"""Tests for services.pdf_writer — markdown → PDF via fpdf2."""

from pathlib import Path

import pytest

from services.pdf_writer import (
    PdfFontError,
    PdfValidationError,
    _collect_table_block,
    _is_separator_row,
    _resolve_fonts,
    _strip_italic,
    build,
    validate,
)


# ---------------------------------------------------------------------------
# Font resolution
# ---------------------------------------------------------------------------

def test_resolve_fonts_env_override(monkeypatch, tmp_path):
    font = tmp_path / "custom.ttf"
    font.write_bytes(b"\x00\x01\x00\x00fake-ttf")
    monkeypatch.setenv("KIMBISEO_PDF_FONT_PATH", str(font))
    regular, bold = _resolve_fonts()
    assert regular == str(font)
    assert bold == str(font)  # override used for both styles


def test_resolve_fonts_env_override_missing_file_raises(monkeypatch):
    monkeypatch.setenv("KIMBISEO_PDF_FONT_PATH", "/nonexistent/font.ttf")
    with pytest.raises(PdfFontError, match="가리키는 파일이 없습니다"):
        _resolve_fonts()


def test_resolve_fonts_finds_a_platform_font(monkeypatch):
    """On the dev/CI box at least one candidate font must resolve."""
    monkeypatch.delenv("KIMBISEO_PDF_FONT_PATH", raising=False)
    regular, bold = _resolve_fonts()
    assert Path(regular).is_file()
    assert Path(bold).is_file()


def test_resolve_fonts_raises_when_nothing_found(monkeypatch):
    monkeypatch.delenv("KIMBISEO_PDF_FONT_PATH", raising=False)
    monkeypatch.setattr("services.pdf_writer._FONT_CANDIDATES", [])
    with pytest.raises(PdfFontError, match="한글 폰트를 찾지 못했습니다"):
        _resolve_fonts()


# ---------------------------------------------------------------------------
# Markdown helpers
# ---------------------------------------------------------------------------

def test_strip_italic_removes_single_star_keeps_bold():
    assert _strip_italic("이것은 *강조* 입니다") == "이것은 강조 입니다"
    # ** bold ** markers must survive (fpdf2 markdown handles them later)
    assert _strip_italic("**굵게** 그리고 *기울임*") == "**굵게** 그리고 기울임"


def test_is_separator_row():
    assert _is_separator_row("|---|---|")
    assert _is_separator_row("| :--- | ---: |")
    assert not _is_separator_row("| 항목 | 배점 |")


def test_collect_table_block_drops_separator():
    lines = [
        "| 항목 | 배점 |",
        "|---|---|",
        "| 기술 | 80 |",
        "| 가격 | 20 |",
        "본문",
    ]
    rows, next_i = _collect_table_block(lines, 0)
    assert rows == [["항목", "배점"], ["기술", "80"], ["가격", "20"]]
    assert next_i == 4  # stopped at "본문"


# ---------------------------------------------------------------------------
# build()
# ---------------------------------------------------------------------------

def test_build_produces_valid_pdf(tmp_path):
    out = tmp_path / "proposal.pdf"
    result = build("# 제목\n\n본문 단락입니다.", out, title="제안서")
    assert result == out
    assert out.is_file()
    data = out.read_bytes()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" in data[-1024:]


def test_build_handles_full_markdown_subset(tmp_path):
    """Headings, lists, tables, emphasis — none should raise."""
    md = (
        "# 제안서 초안\n\n"
        "## 사업 개요\n"
        "한국해양교통안전공단 **블록체인** 사업.\n\n"
        "- 첫째 항목\n"
        "- 둘째 항목\n\n"
        "1. 단계 하나\n"
        "2. 단계 둘\n\n"
        "| 항목 | 배점 |\n"
        "|---|---|\n"
        "| 기술 | 80 |\n"
        "| 가격 | 20 |\n\n"
        "### 세부 사항\n"
        "마지막 단락 *강조* 포함.\n"
    )
    out = tmp_path / "full.pdf"
    build(md, out)
    validate(out)  # must not raise
    assert out.stat().st_size > 1000


def test_build_empty_markdown_still_valid_pdf(tmp_path):
    out = tmp_path / "empty.pdf"
    build("", out)
    validate(out)


def test_build_creates_parent_dirs(tmp_path):
    out = tmp_path / "nested" / "dir" / "proposal.pdf"
    build("# 제목", out)
    assert out.is_file()


def test_build_raises_pdf_font_error_when_no_font(tmp_path, monkeypatch):
    monkeypatch.delenv("KIMBISEO_PDF_FONT_PATH", raising=False)
    monkeypatch.setattr("services.pdf_writer._FONT_CANDIDATES", [])
    with pytest.raises(PdfFontError):
        build("# 제목", tmp_path / "x.pdf")


# ---------------------------------------------------------------------------
# validate()
# ---------------------------------------------------------------------------

def test_validate_passes_on_real_pdf(tmp_path):
    out = tmp_path / "ok.pdf"
    build("# 제목\n본문", out)
    validate(out)  # no raise


def test_validate_raises_on_missing_file(tmp_path):
    with pytest.raises(PdfValidationError, match="존재하지 않습니다"):
        validate(tmp_path / "nope.pdf")


def test_validate_raises_on_empty_file(tmp_path):
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    with pytest.raises(PdfValidationError, match="너무 작습니다"):
        validate(empty)


def test_validate_raises_on_missing_magic(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"NOT A PDF " * 10)
    with pytest.raises(PdfValidationError, match="매직 헤더"):
        validate(bad)


def test_validate_raises_on_truncated_pdf(tmp_path):
    truncated = tmp_path / "truncated.pdf"
    # Has the magic header but no %%EOF trailer
    truncated.write_bytes(b"%PDF-1.7\n" + b"content " * 100)
    with pytest.raises(PdfValidationError, match="트레일러"):
        validate(truncated)
