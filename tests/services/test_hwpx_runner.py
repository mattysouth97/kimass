"""
Unit tests for services/hwpx_runner.py

All subprocess.run calls are mocked. Tests verify:
- argv shape for each public function
- timeout propagation
- encoding='utf-8' / errors='replace' kwargs
- HwpxValidationError raised on non-zero exit
- HwpxValidationError raised on TimeoutExpired
- _validate_hwpx_output gate (size / ZIP magic / mimetype branches)
- page_guard is called inside build()
"""

import io
import os
import struct
import subprocess
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

# Ensure SKILL_DIR is deterministic in tests regardless of environment
_FAKE_SKILL_DIR = "/fake/hwpx-core"
os.environ.setdefault("HWPX_CORE_SKILL_DIR", _FAKE_SKILL_DIR)

# Import after env is set so SKILL_DIR picks up the fake path
import importlib
import services.hwpx_runner as _mod

# Re-import with the env var set so SKILL_DIR is stable
if str(_mod.SKILL_DIR) != _FAKE_SKILL_DIR:
    # Module may have been loaded before env was patched; reload to stabilise
    importlib.reload(_mod)

from services.hwpx_runner import (
    SKILL_DIR,
    HwpxValidationError,
    _run,
    _validate_hwpx_output,
    analyze_template,
    build,
    md_parser,
    page_guard,
    text_extract,
    validate,
    xml_writer,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ok_proc(stdout: str = "", stderr: str = "") -> MagicMock:
    """Return a mock CompletedProcess with returncode=0."""
    m = MagicMock()
    m.returncode = 0
    m.stdout = stdout
    m.stderr = stderr
    return m


def _fail_proc(returncode: int = 1, stderr: str = "error text") -> MagicMock:
    m = MagicMock()
    m.returncode = returncode
    m.stdout = ""
    m.stderr = stderr
    return m


def _make_valid_hwpx(tmp_path: Path) -> Path:
    """Build a minimal valid .hwpx (ZIP with mimetype first, size > 4096)."""
    out = tmp_path / "valid.hwpx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        # Pad to push size > 4096
        zf.writestr("padding", "x" * 4096)
    out.write_bytes(buf.getvalue())
    return out


# ---------------------------------------------------------------------------
# HwpxValidationError
# ---------------------------------------------------------------------------

class TestHwpxValidationError:
    def test_attrs(self):
        err = HwpxValidationError(stage="build", exit_code=2, stderr_tail="bad")
        assert err.stage == "build"
        assert err.exit_code == 2
        assert err.stderr_tail == "bad"

    def test_message_contains_stage_and_exit(self):
        err = HwpxValidationError(stage="validate", exit_code=1, stderr_tail="oops")
        assert "validate" in str(err)
        assert "exit=1" in str(err)

    def test_stderr_tail_truncated_to_200(self):
        long_err = "x" * 500
        err = HwpxValidationError(stage="s", exit_code=0, stderr_tail=long_err)
        # The last 200 chars of long_err appear in the message
        assert "x" * 200 in str(err)
        assert len(str(err)) < 600  # not the full 500 raw chars in message

    def test_is_runtime_error(self):
        assert isinstance(HwpxValidationError("s"), RuntimeError)


# ---------------------------------------------------------------------------
# _run
# ---------------------------------------------------------------------------

class TestRun:
    def test_ok_returns_result(self):
        proc = _ok_proc(stdout="hello")
        with patch("subprocess.run", return_value=proc) as mock_run:
            result = _run(["python", "foo.py"], timeout_s=30, stage="test")
        assert result.stdout == "hello"

    def test_passes_encoding_utf8(self):
        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            _run(["python", "foo.py"], timeout_s=30, stage="test")
        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"

    def test_passes_errors_replace(self):
        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            _run(["python", "foo.py"], timeout_s=30, stage="test")
        _, kwargs = mock_run.call_args
        assert kwargs.get("errors") == "replace"

    def test_passes_capture_output(self):
        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            _run(["python", "foo.py"], timeout_s=30, stage="test")
        _, kwargs = mock_run.call_args
        assert kwargs.get("capture_output") is True

    def test_passes_timeout(self):
        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            _run(["python", "foo.py"], timeout_s=42, stage="test")
        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 42

    def test_nonzero_raises_hwpx_error(self):
        with patch("subprocess.run", return_value=_fail_proc(returncode=3, stderr="fail")):
            with pytest.raises(HwpxValidationError) as exc_info:
                _run(["python", "foo.py"], timeout_s=30, stage="build")
        assert exc_info.value.stage == "build"
        assert exc_info.value.exit_code == 3

    def test_timeout_raises_hwpx_error_stage_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 30)):
            with pytest.raises(HwpxValidationError) as exc_info:
                _run(["python", "foo.py"], timeout_s=30, stage="validate")
        assert exc_info.value.stage == "timeout"
        assert exc_info.value.exit_code == 0


# ---------------------------------------------------------------------------
# _validate_hwpx_output
# ---------------------------------------------------------------------------

class TestValidateHwpxOutput:
    def test_valid_file_passes(self, tmp_path):
        hwpx = _make_valid_hwpx(tmp_path)
        _validate_hwpx_output(hwpx)  # should not raise

    def test_too_small_raises_size(self, tmp_path):
        small = tmp_path / "small.hwpx"
        small.write_bytes(b"PK\x03\x04" + b"x" * 10)
        with pytest.raises(HwpxValidationError) as exc_info:
            _validate_hwpx_output(small)
        assert exc_info.value.stage == "size"

    def test_bad_magic_raises_zip_magic(self, tmp_path):
        bad = tmp_path / "bad.hwpx"
        bad.write_bytes(b"\x00\x00\x00\x00" + b"x" * 5000)
        with pytest.raises(HwpxValidationError) as exc_info:
            _validate_hwpx_output(bad)
        assert exc_info.value.stage == "zip_magic"

    def test_mimetype_not_first_raises(self, tmp_path):
        out = tmp_path / "bad_mime.hwpx"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("content.xml", "<root/>")
            zf.writestr("mimetype", "application/hwp+zip")
            zf.writestr("padding", "x" * 4096)
        out.write_bytes(buf.getvalue())
        with pytest.raises(HwpxValidationError) as exc_info:
            _validate_hwpx_output(out)
        assert exc_info.value.stage == "mimetype_first"

    def test_wrong_mimetype_content_raises(self, tmp_path):
        out = tmp_path / "wrong_mime.hwpx"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
            zf.writestr("padding", "x" * 4096)
        out.write_bytes(buf.getvalue())
        with pytest.raises(HwpxValidationError) as exc_info:
            _validate_hwpx_output(out)
        assert exc_info.value.stage == "mimetype_content"


# ---------------------------------------------------------------------------
# build()
# ---------------------------------------------------------------------------

class TestBuild:
    def _patch_validate_and_page_guard(self):
        """Return a context manager tuple that stubs _validate_hwpx_output and validate."""
        return (
            patch("services.hwpx_runner._validate_hwpx_output"),
            patch("services.hwpx_runner.validate"),
        )

    def test_argv_shape_template(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run, \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            build(template="base", section_xml_path=section, output_path=output)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("build_hwpx.py")
        assert "--template" in argv
        assert "base" in argv
        assert "--section" in argv
        assert str(section) in argv
        assert "--output" in argv
        assert str(output) in argv
        assert "--header" not in argv

    def test_argv_includes_header_when_provided(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        header = tmp_path / "hdr.xml"
        header.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run, \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            build(template="report", section_xml_path=section,
                  output_path=output, header_xml_path=header)

        argv = mock_run.call_args[0][0]
        assert "--header" in argv
        assert str(header) in argv

    def test_timeout_propagated(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run, \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            build(template="base", section_xml_path=section,
                  output_path=output, timeout_s=120)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 120

    def test_encoding_utf8(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run, \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            build(template="base", section_xml_path=section, output_path=output)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_calls_validate_hwpx_output(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()), \
             patch("services.hwpx_runner._validate_hwpx_output") as mock_vho, \
             patch("services.hwpx_runner.validate"):
            build(template="base", section_xml_path=section, output_path=output)

        mock_vho.assert_called_once_with(output)

    def test_calls_validate(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()), \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate") as mock_val:
            build(template="base", section_xml_path=section, output_path=output)

        mock_val.assert_called_once_with(output)

    def test_returns_output_path(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()), \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            result = build(template="base", section_xml_path=section, output_path=output)

        assert result == output

    def test_nonzero_subprocess_raises(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_fail_proc(2, "build failed")):
            with pytest.raises(HwpxValidationError) as exc_info:
                build(template="base", section_xml_path=section, output_path=output)
        assert exc_info.value.stage == "build"

    def test_timeout_raises(self, tmp_path):
        section = tmp_path / "sec.xml"
        section.touch()
        output = tmp_path / "out.hwpx"

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 300)):
            with pytest.raises(HwpxValidationError) as exc_info:
                build(template="base", section_xml_path=section, output_path=output)
        assert exc_info.value.stage == "timeout"


# ---------------------------------------------------------------------------
# validate()
# ---------------------------------------------------------------------------

class TestValidate:
    def test_argv_shape(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            validate(hwpx)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("validate.py")
        assert str(hwpx) in argv
        assert "--strict" not in argv

    def test_strict_flag(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            validate(hwpx, strict=True)

        argv = mock_run.call_args[0][0]
        assert "--strict" in argv

    def test_timeout_propagated(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            validate(hwpx, timeout_s=45)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 45

    def test_encoding_utf8(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            validate(hwpx)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_nonzero_raises(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_fail_proc(1, "invalid hwpx")):
            with pytest.raises(HwpxValidationError) as exc_info:
                validate(hwpx)
        assert exc_info.value.stage == "validate"

    def test_timeout_raises(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 60)):
            with pytest.raises(HwpxValidationError) as exc_info:
                validate(hwpx)
        assert exc_info.value.stage == "timeout"


# ---------------------------------------------------------------------------
# page_guard()
# ---------------------------------------------------------------------------

class TestPageGuard:
    def test_argv_shape(self, tmp_path):
        ref = tmp_path / "ref.hwpx"
        ref.touch()
        out = tmp_path / "out.hwpx"
        out.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            page_guard(reference=ref, output=out)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("page_guard.py")
        assert "--reference" in argv
        assert str(ref) in argv
        assert "--output" in argv
        assert str(out) in argv

    def test_timeout_propagated(self, tmp_path):
        ref = tmp_path / "ref.hwpx"
        ref.touch()
        out = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            page_guard(reference=ref, output=out, timeout_s=90)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 90

    def test_encoding_utf8(self, tmp_path):
        ref = tmp_path / "ref.hwpx"
        ref.touch()
        out = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            page_guard(reference=ref, output=out)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_nonzero_raises(self, tmp_path):
        ref = tmp_path / "ref.hwpx"
        ref.touch()
        out = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_fail_proc(1)):
            with pytest.raises(HwpxValidationError) as exc_info:
                page_guard(reference=ref, output=out)
        assert exc_info.value.stage == "page_guard"

    def test_timeout_raises(self, tmp_path):
        ref = tmp_path / "ref.hwpx"
        ref.touch()
        out = tmp_path / "out.hwpx"

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 60)):
            with pytest.raises(HwpxValidationError) as exc_info:
                page_guard(reference=ref, output=out)
        assert exc_info.value.stage == "timeout"


# ---------------------------------------------------------------------------
# text_extract()
# ---------------------------------------------------------------------------

class TestTextExtract:
    def test_argv_shape_plain(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc(stdout="extracted")) as mock_run:
            result = text_extract(hwpx)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("text_extract.py")
        assert str(hwpx) in argv
        assert "--markdown" not in argv
        assert result == "extracted"

    def test_argv_shape_markdown(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc(stdout="# heading")) as mock_run:
            result = text_extract(hwpx, format="markdown")

        argv = mock_run.call_args[0][0]
        assert "--markdown" in argv
        assert result == "# heading"

    def test_timeout_propagated(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            text_extract(hwpx, timeout_s=33)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 33

    def test_encoding_utf8(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            text_extract(hwpx)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_nonzero_raises(self, tmp_path):
        hwpx = tmp_path / "test.hwpx"
        hwpx.touch()

        with patch("subprocess.run", return_value=_fail_proc(2)):
            with pytest.raises(HwpxValidationError) as exc_info:
                text_extract(hwpx)
        assert exc_info.value.stage == "text_extract"


# ---------------------------------------------------------------------------
# md_parser()
# ---------------------------------------------------------------------------

class TestMdParser:
    def test_argv_shape(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            result = md_parser(md, out_json)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("md_parser.py")
        # md_parser.py's CLI is `[--output OUTPUT] input` — the input is a
        # positional, the output is an OPTION. Regression guard: the output
        # path must be preceded by --output, not passed as a 2nd positional
        # (that bug caused `md_parser failed (exit=2): unrecognized arguments`).
        assert str(md) in argv
        assert "--output" in argv
        assert argv[argv.index("--output") + 1] == str(out_json)
        # input path is positional (not preceded by a flag)
        assert argv[2] == str(md)
        assert result == out_json

    def test_timeout_propagated(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            md_parser(md, out_json, timeout_s=55)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 55

    def test_encoding_utf8(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            md_parser(md, out_json)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_returns_out_path(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", return_value=_ok_proc()):
            result = md_parser(md, out_json)

        assert result == out_json

    def test_nonzero_raises(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", return_value=_fail_proc(1)):
            with pytest.raises(HwpxValidationError) as exc_info:
                md_parser(md, out_json)
        assert exc_info.value.stage == "md_parser"

    def test_timeout_raises(self, tmp_path):
        md = tmp_path / "input.md"
        md.touch()
        out_json = tmp_path / "parsed.json"

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 60)):
            with pytest.raises(HwpxValidationError) as exc_info:
                md_parser(md, out_json)
        assert exc_info.value.stage == "timeout"


# ---------------------------------------------------------------------------
# xml_writer()
# ---------------------------------------------------------------------------

class TestXmlWriter:
    def test_argv_shape_no_style(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            result = xml_writer(parsed, out_xml)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("xml_writer.py")
        assert "--input" in argv
        assert str(parsed) in argv
        assert "--output" in argv
        assert str(out_xml) in argv
        assert "--style-config" not in argv
        assert result == out_xml

    def test_argv_shape_with_style(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"
        style = tmp_path / "styles.json"
        style.touch()

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            xml_writer(parsed, out_xml, style_config_path=style)

        argv = mock_run.call_args[0][0]
        assert "--style-config" in argv
        assert str(style) in argv

    def test_wrap_section_flag(self, tmp_path):
        """wrap_section=True adds --wrap-section (needed so the output is a
        complete <hs:sec> body for build()'s --section override)."""
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            xml_writer(parsed, out_xml, wrap_section=True)
        assert "--wrap-section" in mock_run.call_args[0][0]

        # default: no --wrap-section
        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            xml_writer(parsed, out_xml)
        assert "--wrap-section" not in mock_run.call_args[0][0]

    def test_timeout_propagated(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            xml_writer(parsed, out_xml, timeout_s=75)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 75

    def test_encoding_utf8(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            xml_writer(parsed, out_xml)

        _, kwargs = mock_run.call_args
        assert kwargs.get("encoding") == "utf-8"
        assert kwargs.get("errors") == "replace"

    def test_nonzero_raises(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", return_value=_fail_proc(1)):
            with pytest.raises(HwpxValidationError) as exc_info:
                xml_writer(parsed, out_xml)
        assert exc_info.value.stage == "xml_writer"

    def test_timeout_raises(self, tmp_path):
        parsed = tmp_path / "parsed.json"
        parsed.touch()
        out_xml = tmp_path / "fragment.xml"

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 60)):
            with pytest.raises(HwpxValidationError) as exc_info:
                xml_writer(parsed, out_xml)
        assert exc_info.value.stage == "timeout"


# ---------------------------------------------------------------------------
# build() — base-only invocation (no template / no section override)
# ---------------------------------------------------------------------------

class TestBuildBaseOnly:
    def test_base_only_argv_omits_template_and_section(self, tmp_path):
        """build(output_path=...) with no template/section produces a bare
        base-template .hwpx — used as the analyze_template() input."""
        output = tmp_path / "base.hwpx"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run, \
             patch("services.hwpx_runner._validate_hwpx_output"), \
             patch("services.hwpx_runner.validate"):
            result = build(output_path=output)

        argv = mock_run.call_args[0][0]
        assert argv[1].endswith("build_hwpx.py")
        assert "--output" in argv
        assert str(output) in argv
        assert "--template" not in argv
        assert "--section" not in argv
        assert "--header" not in argv
        assert result == output


# ---------------------------------------------------------------------------
# analyze_template()
# ---------------------------------------------------------------------------

class TestAnalyzeTemplate:
    def test_argv_shape(self, tmp_path):
        hwpx = tmp_path / "base.hwpx"
        hwpx.touch()
        style_map = tmp_path / "styles.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            result = analyze_template(hwpx, style_map)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("analyze_template.py")
        assert argv[2] == str(hwpx)  # input is positional
        assert "--style-map" in argv
        assert argv[argv.index("--style-map") + 1] == str(style_map)
        assert result == style_map

    def test_forces_utf8_child_io(self, tmp_path):
        """analyze_template.py prints a Korean report; the child stdout must be
        forced to UTF-8 or it crashes under Windows cp949 after writing the
        style map — turning a success into a non-zero exit."""
        hwpx = tmp_path / "base.hwpx"
        hwpx.touch()
        style_map = tmp_path / "styles.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            analyze_template(hwpx, style_map)

        _, kwargs = mock_run.call_args
        assert kwargs.get("env", {}).get("PYTHONIOENCODING") == "utf-8"

    def test_timeout_propagated(self, tmp_path):
        hwpx = tmp_path / "base.hwpx"
        hwpx.touch()
        style_map = tmp_path / "styles.json"

        with patch("subprocess.run", return_value=_ok_proc()) as mock_run:
            analyze_template(hwpx, style_map, timeout_s=42)

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 42

    def test_nonzero_raises(self, tmp_path):
        hwpx = tmp_path / "base.hwpx"
        hwpx.touch()
        style_map = tmp_path / "styles.json"

        with patch("subprocess.run", return_value=_fail_proc(1)):
            with pytest.raises(HwpxValidationError) as exc_info:
                analyze_template(hwpx, style_map)
        assert exc_info.value.stage == "analyze_template"

    def test_timeout_raises(self, tmp_path):
        hwpx = tmp_path / "base.hwpx"
        hwpx.touch()
        style_map = tmp_path / "styles.json"

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 60)):
            with pytest.raises(HwpxValidationError) as exc_info:
                analyze_template(hwpx, style_map)
        assert exc_info.value.stage == "timeout"
