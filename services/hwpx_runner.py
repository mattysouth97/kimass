"""
Single seam for invoking hwpx-core skill scripts via subprocess.

All external hwpx-core invocations go through this module. No other module
should call hwpx-core scripts directly.
"""

import os
import subprocess
import zipfile
from pathlib import Path
from typing import Literal


class HwpxValidationError(RuntimeError):
    """Raised when any hwpx-core stage fails or produces invalid output."""

    def __init__(self, stage: str, exit_code: int = 0, stderr_tail: str = ""):
        super().__init__(
            f"hwpx-core {stage} failed (exit={exit_code}): {stderr_tail[-200:]}"
        )
        self.stage = stage
        self.exit_code = exit_code
        self.stderr_tail = stderr_tail


def _glob_skill_dir() -> str:
    candidates = [
        Path.home() / ".claude" / "skills" / "hwpx-core",
        Path("c:/Users/Nam/.claude/skills/hwpx-core"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return str(candidates[0])  # default even if missing


SKILL_DIR = Path(os.environ.get("HWPX_CORE_SKILL_DIR") or _glob_skill_dir())


def _run(argv: list, timeout_s: int, stage: str) -> subprocess.CompletedProcess:
    """Run an hwpx-core script subprocess and raise HwpxValidationError on failure."""
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",  # Windows cp949 protection
        )
    except subprocess.TimeoutExpired:
        raise HwpxValidationError(stage="timeout", exit_code=0, stderr_tail="")
    if result.returncode != 0:
        raise HwpxValidationError(
            stage=stage,
            exit_code=result.returncode,
            stderr_tail=result.stderr or "",
        )
    return result


def _validate_hwpx_output(path: Path) -> None:
    """Validate a freshly-built .hwpx file meets structural requirements.

    Checks:
    - File size > 4096 bytes
    - First 4 bytes are PK\\x03\\x04 (ZIP magic)
    - First ZIP entry is 'mimetype' with content 'application/hwp+zip'
    """
    size = path.stat().st_size
    if size < 4096:
        raise HwpxValidationError(
            stage="size",
            exit_code=0,
            stderr_tail=f"file size {size} < 4096",
        )
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic != b"PK\x03\x04":
        raise HwpxValidationError(
            stage="zip_magic",
            exit_code=0,
            stderr_tail="not a ZIP file",
        )
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if not infos or infos[0].filename != "mimetype":
            first = infos[0].filename if infos else "none"
            raise HwpxValidationError(
                stage="mimetype_first",
                exit_code=0,
                stderr_tail=f"first entry: {first}",
            )
        content = zf.read("mimetype").strip()
        if content != b"application/hwp+zip":
            raise HwpxValidationError(
                stage="mimetype_content",
                exit_code=0,
                stderr_tail=content.decode("utf-8", "replace"),
            )


def build(
    template: str,
    section_xml_path: Path,
    output_path: Path,
    *,
    header_xml_path: Path | None = None,
    timeout_s: int = 300,
) -> Path:
    """Build an .hwpx file from a template and section XML.

    Args:
        template: Template name (base|gonmun|report|minutes|proposal) or path.
        section_xml_path: Path to section body XML fragment.
        output_path: Destination .hwpx path.
        header_xml_path: Optional path to header XML (overrides template header).
        timeout_s: Subprocess timeout in seconds.

    Returns:
        output_path after successful build and validation.

    Raises:
        HwpxValidationError: On subprocess failure, timeout, or invalid output.
    """
    argv = [
        "python",
        str(SKILL_DIR / "scripts" / "build_hwpx.py"),
        "--template", template,
        "--section", str(section_xml_path),
        "--output", str(output_path),
    ]
    if header_xml_path is not None:
        argv += ["--header", str(header_xml_path)]
    _run(argv, timeout_s, stage="build")
    _validate_hwpx_output(output_path)
    validate(output_path)
    return output_path


def validate(hwpx_path: Path, *, strict: bool = False, timeout_s: int = 60) -> None:
    """Run hwpx-core validate.py against an .hwpx file.

    Args:
        hwpx_path: Path to the .hwpx file.
        strict: Pass --strict flag to the validator.
        timeout_s: Subprocess timeout in seconds.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = ["python", str(SKILL_DIR / "scripts" / "validate.py"), str(hwpx_path)]
    if strict:
        argv.append("--strict")
    _run(argv, timeout_s, stage="validate")


def page_guard(reference: Path, output: Path, *, timeout_s: int = 60) -> None:
    """Run hwpx-core page_guard.py to enforce page constraints.

    Args:
        reference: Reference .hwpx used as the page-count baseline.
        output: Output .hwpx to check/trim.
        timeout_s: Subprocess timeout in seconds.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        "python",
        str(SKILL_DIR / "scripts" / "page_guard.py"),
        "--reference", str(reference),
        "--output", str(output),
    ]
    _run(argv, timeout_s, stage="page_guard")


def text_extract(
    hwpx_path: Path,
    *,
    format: Literal["plain", "markdown"] = "plain",
    timeout_s: int = 60,
) -> str:
    """Extract text content from an .hwpx file.

    Args:
        hwpx_path: Path to the .hwpx file.
        format: Output format — 'plain' or 'markdown'.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        Extracted text as a string.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = ["python", str(SKILL_DIR / "scripts" / "text_extract.py"), str(hwpx_path)]
    if format == "markdown":
        argv.append("--markdown")
    result = _run(argv, timeout_s, stage="text_extract")
    return result.stdout


def md_parser(
    md_path: Path,
    out_parsed_json_path: Path,
    *,
    timeout_s: int = 60,
) -> Path:
    """Parse a Markdown file into a structured JSON file via hwpx-core md_parser.py.

    Args:
        md_path: Path to input Markdown file.
        out_parsed_json_path: Path where parsed JSON should be written.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        out_parsed_json_path after successful parse.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        "python",
        str(SKILL_DIR / "scripts" / "md_parser.py"),
        str(md_path),
        str(out_parsed_json_path),
    ]
    _run(argv, timeout_s, stage="md_parser")
    return out_parsed_json_path


def xml_writer(
    parsed_json_path: Path,
    output_xml_path: Path,
    *,
    style_config_path: Path | None = None,
    timeout_s: int = 60,
) -> Path:
    """Convert a parsed JSON file to an HWP XML fragment via hwpx-core xml_writer.py.

    Args:
        parsed_json_path: Path to parsed JSON produced by md_parser.
        output_xml_path: Destination XML fragment path.
        style_config_path: Optional path to a styles JSON configuration file.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        output_xml_path after successful conversion.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        "python",
        str(SKILL_DIR / "scripts" / "xml_writer.py"),
        "--input", str(parsed_json_path),
        "--output", str(output_xml_path),
    ]
    if style_config_path is not None:
        argv += ["--style-config", str(style_config_path)]
    _run(argv, timeout_s, stage="xml_writer")
    return output_xml_path
