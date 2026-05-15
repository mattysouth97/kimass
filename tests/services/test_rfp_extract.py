"""
Unit tests for services/rfp_extract.py

Coverage:
- raw_text branch: all heuristics run on input string directly
- hwpx_path branch: delegates to hwpx_runner.text_extract
- hwp_path branch: subprocess exit 0, exit 2 (manual paste), exit non-zero (RuntimeError)
- Korean date formats: YYYY-MM-DD, YYYY.MM.DD, YYYY년 MM월 DD일
- Section detection
- Path traversal rejection (Blocker D)
"""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ok_proc(stdout: str = "", stderr: str = "") -> MagicMock:
    m = MagicMock()
    m.returncode = 0
    m.stdout = stdout
    m.stderr = stderr
    return m


def _fail_proc(returncode: int, stderr: str = "오류") -> MagicMock:
    m = MagicMock()
    m.returncode = returncode
    m.stdout = ""
    m.stderr = stderr
    return m


# ---------------------------------------------------------------------------
# raw_text branch
# ---------------------------------------------------------------------------

class TestRawTextBranch:
    def test_full_text_returned_unchanged(self):
        from services.rfp_extract import extract_rfp

        text = "Ⅰ. 사업 개요\n이 사업은 AI 기반입니다.\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["full_text"] == text

    def test_detects_agency(self):
        from services.rfp_extract import extract_rfp

        text = "발주기관: 한국정보화진흥원\n마감: 2026-12-31\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert "한국정보화진흥원" in result["detected_fields"]["agency"]

    def test_detects_budget(self):
        from services.rfp_extract import extract_rfp

        text = "사업규모: 5억원\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert "5억원" in result["detected_fields"]["budget"]

    def test_detects_scope(self):
        from services.rfp_extract import extract_rfp

        text = "사업범위: AI 기반 분석 플랫폼 구축\n사업규모: 5억원\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert "AI" in result["detected_fields"]["scope"]

    def test_sections_detected_from_roman_numeral_headings(self):
        from services.rfp_extract import extract_rfp

        text = "Ⅰ. 사업 개요\n개요 내용입니다.\nⅡ. 추진 배경\n배경 내용입니다.\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert len(result["sections"]) >= 2
        titles = [s["title"] for s in result["sections"]]
        assert any("사업 개요" in t for t in titles)

    def test_sections_empty_when_no_headings(self):
        from services.rfp_extract import extract_rfp

        text = "이것은 제목이 없는 텍스트입니다.\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["sections"] == []

    def test_full_rfp_sample(self):
        from services.rfp_extract import extract_rfp

        text = (
            "Ⅰ. 사업 개요\n"
            "이 사업은 ...\n"
            "발주기관: 한국정보화진흥원\n"
            "사업범위: AI 기반 분석 플랫폼 구축\n"
            "마감: 2026-12-31\n"
            "사업규모: 5억원\n"
        )
        result = extract_rfp(text, source_kind="raw_text")
        assert result["full_text"] == text
        assert result["detected_fields"]["deadline"] == "2026-12-31"
        assert "한국정보화진흥원" in result["detected_fields"]["agency"]
        assert "AI" in result["detected_fields"]["scope"]
        assert "5억원" in result["detected_fields"]["budget"]
        assert len(result["sections"]) >= 1


# ---------------------------------------------------------------------------
# Korean date format variants
# ---------------------------------------------------------------------------

class TestKoreanDateFormats:
    def test_date_format_yyyy_mm_dd(self):
        from services.rfp_extract import extract_rfp

        text = "마감: 2026-05-13\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["detected_fields"]["deadline"] == "2026-05-13"

    def test_date_format_yyyy_dot_mm_dot_dd(self):
        from services.rfp_extract import extract_rfp

        text = "제출기한: 2026.05.13\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["detected_fields"]["deadline"] == "2026.05.13"

    def test_date_format_yyyy_korean(self):
        from services.rfp_extract import extract_rfp

        text = "마감: 2026년 5월 13일\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["detected_fields"]["deadline"] == "2026년 5월 13일"

    def test_deadline_none_when_no_keyword(self):
        from services.rfp_extract import extract_rfp

        # Date exists but no 마감/제출기한 keyword nearby — should NOT be captured
        text = "이 사업은 2026-05-13에 시작합니다.\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["detected_fields"]["deadline"] is None


# ---------------------------------------------------------------------------
# hwpx_path branch
# ---------------------------------------------------------------------------

class TestHwpxPathBranch:
    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.hwpx_runner")
    def test_calls_text_extract(self, mock_hwpx, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwpx")
        mock_hwpx.text_extract.return_value = "발주기관: KISTEP\n제출기한: 2026.06.30\n"
        result = extract_rfp("/tmp/test.hwpx", source_kind="hwpx_path")
        mock_hwpx.text_extract.assert_called_once()

    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.hwpx_runner")
    def test_text_extract_called_with_path_and_plain_format(self, mock_hwpx, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwpx")
        mock_hwpx.text_extract.return_value = "발주기관: KISTEP\n"
        extract_rfp("/tmp/test.hwpx", source_kind="hwpx_path")
        call_kwargs = mock_hwpx.text_extract.call_args
        # format="plain" must be passed
        assert call_kwargs[1].get("format") == "plain" or (
            len(call_kwargs[0]) > 1 and call_kwargs[0][1] == "plain"
        )

    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.hwpx_runner")
    def test_deadline_extracted_from_hwpx_text(self, mock_hwpx, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwpx")
        mock_hwpx.text_extract.return_value = "발주기관: KISTEP\n제출기한: 2026.06.30\n"
        result = extract_rfp("/tmp/test.hwpx", source_kind="hwpx_path")
        assert result["detected_fields"]["deadline"] == "2026.06.30"

    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.hwpx_runner")
    def test_full_text_returned(self, mock_hwpx, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwpx")
        mock_hwpx.text_extract.return_value = "본문입니다.\n"
        result = extract_rfp("/tmp/test.hwpx", source_kind="hwpx_path")
        assert result["full_text"] == "본문입니다.\n"


# ---------------------------------------------------------------------------
# hwp_path branch
# ---------------------------------------------------------------------------

class TestHwpPathBranch:
    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.subprocess.run")
    def test_exit_2_returns_manual_paste_sentinel(self, mock_run, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwp")
        mock_run.return_value = _fail_proc(returncode=2, stderr="needs manual paste")
        result = extract_rfp("/tmp/test.hwp", source_kind="hwp_path")
        assert result == {
            "requires_manual_paste": True,
            "full_text": "",
            "sections": [],
            "detected_fields": {},
        }

    @patch("services.rfp_extract._validate_intake_path")
    @patch("services.rfp_extract.subprocess.run")
    def test_nonzero_exit_raises_runtime_error(self, mock_run, mock_validate):
        from services.rfp_extract import extract_rfp
        from pathlib import Path

        mock_validate.return_value = Path("/tmp/test.hwp")
        mock_run.return_value = _fail_proc(returncode=1, stderr="처리 불가")
        with pytest.raises(RuntimeError, match="RFP 추출 실패"):
            extract_rfp("/tmp/test.hwp", source_kind="hwp_path")

    @patch("services.rfp_extract.subprocess.run")
    def test_exit_0_reads_json_and_returns_text(self, mock_run, tmp_path):
        from services.rfp_extract import extract_rfp

        hwp_path = tmp_path / "doc.hwp"
        hwp_path.touch()
        out_json = hwp_path.with_suffix(".extract.json")
        out_json.write_text(
            json.dumps({"text": "발주기관: 국토부\n마감: 2026-09-01\n"}),
            encoding="utf-8",
        )
        mock_run.return_value = _ok_proc()
        result = extract_rfp(str(hwp_path), source_kind="hwp_path")
        assert result["full_text"] == "발주기관: 국토부\n마감: 2026-09-01\n"
        assert result["detected_fields"]["deadline"] == "2026-09-01"

    @patch("services.rfp_extract.subprocess.run")
    def test_subprocess_called_with_encoding_utf8(self, mock_run, tmp_path):
        from services.rfp_extract import extract_rfp

        hwp_path = tmp_path / "doc.hwp"
        hwp_path.touch()
        out_json = hwp_path.with_suffix(".extract.json")
        out_json.write_text(json.dumps({"text": ""}), encoding="utf-8")
        mock_run.return_value = _ok_proc()
        extract_rfp(str(hwp_path), source_kind="hwp_path")
        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    @patch("services.rfp_extract.subprocess.run")
    def test_subprocess_called_with_capture_output(self, mock_run, tmp_path):
        from services.rfp_extract import extract_rfp

        hwp_path = tmp_path / "doc.hwp"
        hwp_path.touch()
        out_json = hwp_path.with_suffix(".extract.json")
        out_json.write_text(json.dumps({"text": ""}), encoding="utf-8")
        mock_run.return_value = _ok_proc()
        extract_rfp(str(hwp_path), source_kind="hwp_path")
        _, kwargs = mock_run.call_args
        assert kwargs.get("capture_output") is True


# ---------------------------------------------------------------------------
# pdf_path branch
# ---------------------------------------------------------------------------

class TestPdfPathBranch:
    # Native PDF intake is tried first; these tests force it to return None
    # (fallback) so the subprocess branch is exercised in isolation.
    @patch("services.rfp_extract._extract_pdf_native", return_value=None)
    @patch("services.rfp_extract.subprocess.run")
    def test_extract_rfp_pdf_path_calls_extract_pdf_script(self, mock_run, _mock_native, tmp_path):
        pdf = tmp_path / "rfp.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout='{"text": "발주처: 한국해양교통안전공단\\n제출 기한: 2026년 6월 30일"}',
            stderr="",
        )
        with patch("services.rfp_extract._validate_intake_path", return_value=pdf):
            from services.rfp_extract import extract_rfp
            result = extract_rfp(source_kind="pdf_path", source_value=str(pdf))

        assert "한국해양교통안전공단" in result["full_text"]
        call_argv = mock_run.call_args[0][0]
        assert any("extract_pdf.py" in arg for arg in call_argv)

    @patch("services.rfp_extract._extract_pdf_native", return_value=None)
    @patch("services.rfp_extract.subprocess.run")
    def test_extract_rfp_pdf_path_raises_on_subprocess_failure(self, mock_run, _mock_native, tmp_path):
        pdf = tmp_path / "rfp.pdf"
        pdf.write_bytes(b"corrupt")
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="extract_pdf crashed")
        with patch("services.rfp_extract._validate_intake_path", return_value=pdf):
            from services.rfp_extract import extract_rfp
            with pytest.raises(RuntimeError, match="PDF 추출 실패"):
                extract_rfp(source_kind="pdf_path", source_value=str(pdf))


class TestNativePdfIntake:
    """Revision 1 — Anthropic native PDF document-block intake."""

    def _fake_client(self, text: str):
        """Build a MagicMock Anthropic client whose messages.create returns *text*."""
        block = MagicMock()
        block.type = "text"
        block.text = text
        resp = MagicMock()
        resp.content = [block]
        client = MagicMock()
        client.messages.create.return_value = resp
        return client

    def test_native_pdf_used_first_when_it_succeeds(self, tmp_path):
        """When native extraction succeeds, the subprocess is never called."""
        pdf = tmp_path / "rfp.pdf"
        pdf.write_bytes(b"%PDF-1.7 realish")
        client = self._fake_client("발주기관: 한국전력공사\n| 항목 | 배점 |\n|---|---|\n| 기술 | 80 |")

        with patch("services.rfp_extract._validate_intake_path", return_value=pdf), \
             patch("services.rfp_extract._get_client", return_value=client), \
             patch("services.rfp_extract.subprocess.run") as mock_run:
            from services.rfp_extract import extract_rfp
            result = extract_rfp(source_kind="pdf_path", source_value=str(pdf))

        assert "한국전력공사" in result["full_text"]
        assert "배점" in result["full_text"]  # markdown table preserved
        mock_run.assert_not_called()  # subprocess fallback skipped

    def test_native_pdf_falls_back_to_subprocess_on_api_error(self, tmp_path):
        """An Anthropic API exception must trigger the subprocess fallback, not crash."""
        pdf = tmp_path / "rfp.pdf"
        pdf.write_bytes(b"%PDF-1.7 realish")
        client = MagicMock()
        client.messages.create.side_effect = RuntimeError("API down")

        with patch("services.rfp_extract._validate_intake_path", return_value=pdf), \
             patch("services.rfp_extract._get_client", return_value=client), \
             patch("services.rfp_extract.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout='{"text": "fallback text 발주처"}', stderr="",
            )
            from services.rfp_extract import extract_rfp
            result = extract_rfp(source_kind="pdf_path", source_value=str(pdf))

        assert "fallback text" in result["full_text"]
        mock_run.assert_called_once()  # fell back to subprocess

    def test_native_pdf_skipped_when_file_oversized(self, tmp_path):
        """Files over the native cap go straight to the subprocess (no API call)."""
        import services.rfp_extract as _rfp
        pdf = tmp_path / "big.pdf"
        pdf.write_bytes(b"%PDF-1.7 " + b"x" * 1024)

        with patch("services.rfp_extract._validate_intake_path", return_value=pdf), \
             patch.object(_rfp, "_NATIVE_PDF_MAX_BYTES", 100), \
             patch("services.rfp_extract._get_client") as mock_get_client, \
             patch("services.rfp_extract.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout='{"text": "subprocess path 발주처"}', stderr="",
            )
            from services.rfp_extract import extract_rfp
            result = extract_rfp(source_kind="pdf_path", source_value=str(pdf))

        assert "subprocess path" in result["full_text"]
        mock_get_client.assert_not_called()  # never built a client for an oversized file
        mock_run.assert_called_once()

    def test_native_pdf_empty_result_falls_back(self, tmp_path):
        """An empty extraction result must fall back rather than return ''."""
        pdf = tmp_path / "rfp.pdf"
        pdf.write_bytes(b"%PDF-1.7 realish")
        client = self._fake_client("   ")  # whitespace-only

        with patch("services.rfp_extract._validate_intake_path", return_value=pdf), \
             patch("services.rfp_extract._get_client", return_value=client), \
             patch("services.rfp_extract.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout='{"text": "real fallback 발주처"}', stderr="",
            )
            from services.rfp_extract import extract_rfp
            result = extract_rfp(source_kind="pdf_path", source_value=str(pdf))

        assert "real fallback" in result["full_text"]
        mock_run.assert_called_once()


# ---------------------------------------------------------------------------
# Section detection edge cases
# ---------------------------------------------------------------------------

class TestSectionDetection:
    def test_arabic_numeral_headings(self):
        from services.rfp_extract import extract_rfp

        text = "1. 목적\n목적 내용.\n2. 범위\n범위 내용.\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert len(result["sections"]) == 2

    def test_bracket_headings(self):
        from services.rfp_extract import extract_rfp

        text = "[목적]\n이 사업의 목적은...\n[제출]\n제출 방법은...\n"
        result = extract_rfp(text, source_kind="raw_text")
        assert len(result["sections"]) == 2

    def test_section_content_is_stripped(self):
        from services.rfp_extract import extract_rfp

        text = "1. 개요\n   공백이 포함된 내용입니다.   \n"
        result = extract_rfp(text, source_kind="raw_text")
        assert result["sections"][0]["content"] == "공백이 포함된 내용입니다."


# ---------------------------------------------------------------------------
# Invalid source_kind
# ---------------------------------------------------------------------------

class TestInvalidSourceKind:
    def test_raises_value_error(self):
        from services.rfp_extract import extract_rfp

        with pytest.raises(ValueError):
            extract_rfp("some text", source_kind="unknown_kind")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Path traversal protection (Blocker D)
# ---------------------------------------------------------------------------

class TestPathTraversalProtection:
    def test_extract_rfp_rejects_path_traversal(self):
        """Relative traversal paths are rejected with a Korean message."""
        from services.rfp_extract import extract_rfp

        with pytest.raises(ValueError, match="허용된 인테이크 디렉터리 외부"):
            extract_rfp("../../etc/passwd", source_kind="hwpx_path")

    def test_extract_rfp_rejects_absolute_path_outside_tempdir(self):
        """Absolute paths outside temp dir are rejected."""
        from services.rfp_extract import extract_rfp

        with pytest.raises(ValueError, match="허용된 인테이크 디렉터리 외부"):
            extract_rfp("C:/Windows/System32/config/SAM", source_kind="hwp_path")

    def test_extract_rfp_rejects_absolute_path_outside_tempdir_hwpx(self):
        """hwpx_path variant also rejects paths outside temp dir."""
        from services.rfp_extract import extract_rfp

        with pytest.raises(ValueError, match="허용된 인테이크 디렉터리 외부"):
            extract_rfp("C:/Users/Nam/.env", source_kind="hwpx_path")

    @patch("services.rfp_extract.hwpx_runner")
    def test_extract_rfp_accepts_path_inside_tempdir(self, mock_hwpx, tmp_path):
        """A .hwpx file written inside tempdir is accepted."""
        from services.rfp_extract import extract_rfp, _ALLOWED_INTAKE_PREFIX

        # Write a real file inside the system temp dir
        hwpx_file = _ALLOWED_INTAKE_PREFIX / "test_intake.hwpx"
        hwpx_file.write_bytes(b"dummy hwpx content")
        try:
            mock_hwpx.text_extract.return_value = "발주기관: 테스트\n"
            result = extract_rfp(str(hwpx_file), source_kind="hwpx_path")
            assert result["full_text"] == "발주기관: 테스트\n"
        finally:
            hwpx_file.unlink(missing_ok=True)
