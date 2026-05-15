"""Tests for services/docx_writer.py — markdown → .docx converter."""

import tempfile
from pathlib import Path

import pytest
import docx as _docx_pkg

from services.docx_writer import build, validate, DocxValidationError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tmp_docx(tmp_path: Path, name: str = "out.docx") -> Path:
    return tmp_path / name


_MULTI_SECTION_MD = """\
# 사업 개요

본 제안서는 BEMS 시스템 구축을 위한 것입니다.

## 수행 방법론

### 1단계: 요구사항 분석

요구사항을 분석합니다.

## 추진 일정

일정에 따라 진행합니다.
"""


# ---------------------------------------------------------------------------
# Test 1: build produces a valid .docx
# ---------------------------------------------------------------------------

class TestBuildProducesValidDocx:
    def test_build_produces_valid_docx(self, tmp_path):
        out = _tmp_docx(tmp_path)
        result = build(_MULTI_SECTION_MD, out)
        assert result == out
        assert out.exists()
        # python-docx can open it without error
        doc = _docx_pkg.Document(str(out))
        assert len(doc.paragraphs) > 0


# ---------------------------------------------------------------------------
# Test 2: H1 / H2 / H3 map to Heading styles
# ---------------------------------------------------------------------------

class TestHeadingStyles:
    def test_build_maps_h1_h2_h3_to_heading_styles(self, tmp_path):
        md = "# 제목1\n\n## 제목2\n\n### 제목3\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        styles = [p.style.name for p in doc.paragraphs if p.text.strip()]
        assert "Heading 1" in styles
        assert "Heading 2" in styles
        assert "Heading 3" in styles

    def test_h1_text_content_correct(self, tmp_path):
        out = _tmp_docx(tmp_path)
        build("# 제목 하나\n", out)
        doc = _docx_pkg.Document(str(out))
        h1_paras = [p for p in doc.paragraphs if p.style.name == "Heading 1"]
        assert any("제목 하나" in p.text for p in h1_paras)


# ---------------------------------------------------------------------------
# Test 3: bullet lists → List Bullet
# ---------------------------------------------------------------------------

class TestBulletLists:
    def test_build_maps_bullet_lists(self, tmp_path):
        md = "- 항목 가\n- 항목 나\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        bullet_paras = [p for p in doc.paragraphs if p.style.name == "List Bullet"]
        assert len(bullet_paras) == 2
        texts = [p.text for p in bullet_paras]
        assert "항목 가" in texts
        assert "항목 나" in texts

    def test_asterisk_bullets_also_mapped(self, tmp_path):
        md = "* 알파\n* 베타\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        bullet_paras = [p for p in doc.paragraphs if p.style.name == "List Bullet"]
        assert len(bullet_paras) == 2


# ---------------------------------------------------------------------------
# Test 4: numbered lists → List Number
# ---------------------------------------------------------------------------

class TestNumberedLists:
    def test_build_maps_numbered_lists(self, tmp_path):
        md = "1. 첫 번째\n2. 두 번째\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        num_paras = [p for p in doc.paragraphs if p.style.name == "List Number"]
        assert len(num_paras) == 2
        texts = [p.text for p in num_paras]
        assert "첫 번째" in texts
        assert "두 번째" in texts


# ---------------------------------------------------------------------------
# Test 5: inline bold creates bold run
# ---------------------------------------------------------------------------

class TestInlineBold:
    def test_build_inline_bold_creates_bold_run(self, tmp_path):
        md = "이것은 **굵은 글씨** 입니다.\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        # Find a paragraph with bold runs
        bold_runs = [
            run
            for para in doc.paragraphs
            for run in para.runs
            if run.bold
        ]
        assert len(bold_runs) >= 1
        bold_texts = [r.text for r in bold_runs]
        assert any("굵은 글씨" in t for t in bold_texts)

    def test_build_inline_italic_creates_italic_run(self, tmp_path):
        md = "이것은 *이탤릭체* 입니다.\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        italic_runs = [
            run
            for para in doc.paragraphs
            for run in para.runs
            if run.italic
        ]
        assert len(italic_runs) >= 1


# ---------------------------------------------------------------------------
# Test 6: simple table round-trips
# ---------------------------------------------------------------------------

class TestSimpleTable:
    def test_build_simple_table_round_trips(self, tmp_path):
        md = "| 항목 | 설명 |\n|---|---|\n| 사업명 | BEMS 구축 |\n| 예산 | 1억 |\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        assert len(doc.tables) == 1
        tbl = doc.tables[0]
        # 3 rows: header + 2 data rows (separator is stripped)
        assert len(tbl.rows) == 3
        # Header row text
        header_texts = [cell.text for cell in tbl.rows[0].cells]
        assert "항목" in header_texts
        assert "설명" in header_texts

    def test_table_data_cells_correct(self, tmp_path):
        md = "| A | B |\n|---|---|\n| 1 | 2 |\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        tbl = doc.tables[0]
        data_row = tbl.rows[1]
        cell_texts = [c.text for c in data_row.cells]
        assert "1" in cell_texts
        assert "2" in cell_texts


# ---------------------------------------------------------------------------
# Test 7: Korean text preserves
# ---------------------------------------------------------------------------

class TestKoreanText:
    def test_build_korean_text_preserves(self, tmp_path):
        md = "# 한국어 제목\n\n본문에 한국어 내용이 포함됩니다. 가나다라마바사.\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        full_text = " ".join(p.text for p in doc.paragraphs)
        assert "한국어 제목" in full_text
        assert "가나다라마바사" in full_text

    def test_korean_in_bullet_list(self, tmp_path):
        md = "- 한국어 항목 가\n- 한국어 항목 나\n"
        out = _tmp_docx(tmp_path)
        build(md, out)
        doc = _docx_pkg.Document(str(out))
        texts = [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]
        assert "한국어 항목 가" in texts


# ---------------------------------------------------------------------------
# Test 8: title is set in core_properties
# ---------------------------------------------------------------------------

class TestTitleProperty:
    def test_build_sets_title_when_provided(self, tmp_path):
        out = _tmp_docx(tmp_path)
        build("# 내용\n본문.\n", out, title="테스트 제안서")
        doc = _docx_pkg.Document(str(out))
        assert doc.core_properties.title == "테스트 제안서"

    def test_build_no_title_does_not_crash(self, tmp_path):
        out = _tmp_docx(tmp_path)
        build("# 내용\n본문.\n", out)  # no title
        doc = _docx_pkg.Document(str(out))
        assert doc is not None


# ---------------------------------------------------------------------------
# Test 9: validate raises DocxValidationError on corrupt file
# ---------------------------------------------------------------------------

class TestValidate:
    def test_validate_raises_on_corrupt_file(self, tmp_path):
        corrupt = tmp_path / "corrupt.docx"
        corrupt.write_bytes(b"this is not a zip file at all")
        with pytest.raises(DocxValidationError):
            validate(corrupt)

    def test_validate_passes_on_valid_docx(self, tmp_path):
        out = _tmp_docx(tmp_path)
        build("# 유효한 문서\n내용.\n", out)
        validate(out)  # should not raise

    def test_validate_error_message_contains_filename(self, tmp_path):
        corrupt = tmp_path / "mybadfile.docx"
        corrupt.write_bytes(b"garbage")
        with pytest.raises(DocxValidationError) as exc_info:
            validate(corrupt)
        assert "mybadfile.docx" in str(exc_info.value)
