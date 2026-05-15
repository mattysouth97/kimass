"""Tests for services.fonts — shared Korean font resolution."""

from pathlib import Path

import pytest

from services.fonts import (
    FONT_CANDIDATES,
    FontResolutionError,
    PdfFontError,
    resolve_korean_fonts,
)


def test_resolve_korean_fonts_finds_platform_font(monkeypatch):
    """At least one bundled candidate must resolve on the dev/CI box."""
    monkeypatch.delenv("KIMBISEO_PDF_FONT_PATH", raising=False)
    regular, bold = resolve_korean_fonts()
    assert Path(regular).is_file()
    assert Path(bold).is_file()


def test_resolve_korean_fonts_env_override(monkeypatch, tmp_path):
    font = tmp_path / "custom.ttf"
    font.write_bytes(b"\x00\x01\x00\x00fake-ttf")
    monkeypatch.setenv("KIMBISEO_PDF_FONT_PATH", str(font))
    regular, bold = resolve_korean_fonts()
    assert regular == str(font)
    assert bold == str(font)  # override applies to both styles


def test_resolve_korean_fonts_env_override_missing(monkeypatch):
    monkeypatch.setenv("KIMBISEO_PDF_FONT_PATH", "/nonexistent/font.ttf")
    with pytest.raises(FontResolutionError, match="가리키는 파일이 없습니다"):
        resolve_korean_fonts()


def test_resolve_korean_fonts_raises_on_empty_candidates(monkeypatch):
    monkeypatch.delenv("KIMBISEO_PDF_FONT_PATH", raising=False)
    with pytest.raises(FontResolutionError, match="한글 폰트를 찾지 못했습니다"):
        resolve_korean_fonts(candidates=[])


def test_pdf_font_error_is_alias_for_font_resolution_error():
    assert PdfFontError is FontResolutionError


def test_font_candidates_list_is_nonempty():
    """Sanity: the bundled candidate table must cover at least one platform."""
    assert len(FONT_CANDIDATES) >= 1
    for entry in FONT_CANDIDATES:
        assert isinstance(entry, tuple)
        assert len(entry) == 2
