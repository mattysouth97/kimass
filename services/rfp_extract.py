"""
RFP file/text ingestion module.

Accepts a path to a .hwp/.hwpx file or a raw Korean text string.
Extracts full text, splits into sections, and detects common RFP fields.
"""

import base64
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from services import hwpx_runner

_log = logging.getLogger("kimbiseo.rfp_extract")

_ALLOWED_INTAKE_PREFIX = Path(tempfile.gettempdir()).resolve()

# Native PDF intake via Anthropic document blocks. The Messages API accepts
# PDFs up to 32MB base64-encoded / 100 pages; base64 inflates ~33%, so we cap
# the raw file at 20MB and fall back to the pypdfium2 subprocess above that.
_NATIVE_PDF_MAX_BYTES = 20 * 1024 * 1024
_NATIVE_PDF_MODEL = "claude-sonnet-4-5"

_anthropic_client = None


def _get_client():
    """Lazy Anthropic client singleton. Patchable in tests."""
    global _anthropic_client
    if _anthropic_client is None:
        from anthropic import Anthropic

        _anthropic_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


def _extract_pdf_native(path: Path) -> "str | None":
    """Extract PDF text via Anthropic's native document support.

    Sends the PDF as a base64 ``document`` content block so Claude reads it
    visually — tables become markdown, charts and scanned pages are
    understood, layout is preserved. This is the primary PDF intake path.

    Returns the extracted text on success, or ``None`` on ANY failure
    (oversized file, missing API key, API error, empty result) so the caller
    falls back to the pypdfium2 subprocess. Never raises.
    """
    try:
        size = path.stat().st_size
        if size > _NATIVE_PDF_MAX_BYTES:
            _log.info(
                "PDF %.1fMB exceeds native-intake cap (%dMB) — using subprocess fallback",
                size / (1024 ** 2), _NATIVE_PDF_MAX_BYTES // (1024 ** 2),
            )
            return None
        b64 = base64.standard_b64encode(path.read_bytes()).decode("ascii")
        resp = _get_client().messages.create(
            model=_NATIVE_PDF_MODEL,
            max_tokens=16384,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "application/pdf",
                                "data": b64,
                            },
                        },
                        {
                            "type": "text",
                            "text": (
                                "이 PDF 문서의 모든 텍스트를 페이지 순서대로 추출하세요. "
                                "표는 마크다운 표 형식으로 변환하고, 제목·항목 구조를 유지하세요. "
                                "설명이나 요약 없이 추출된 본문만 출력하세요."
                            ),
                        },
                    ],
                }
            ],
        )
        parts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
        text = "".join(parts).strip()
        if not text:
            _log.warning("Native PDF extraction returned empty text — falling back")
            return None
        _log.info("Native PDF extraction OK: %d chars", len(text))
        return text
    except Exception as exc:  # noqa: BLE001
        _log.warning(
            "Native PDF extraction failed (%s) — falling back to subprocess: %s",
            type(exc).__name__, exc,
        )
        return None


def _validate_intake_path(path_str: str) -> Path:
    """Resolve and confirm the path is under the system temp dir (where
    Slack file downloads land). Reject path traversal attempts."""
    resolved = Path(path_str).resolve()
    try:
        resolved.relative_to(_ALLOWED_INTAKE_PREFIX)
    except ValueError:
        raise ValueError(
            f"파일 경로가 허용된 인테이크 디렉터리 외부입니다: {resolved}. "
            "Slack 첨부 파일을 다시 업로드해 주세요."
        )
    return resolved


_PROJECT_ROOT = Path(__file__).resolve().parent.parent  # services/.. = project root
_DEFAULT_PROPOSE_DIR = _PROJECT_ROOT / "skills" / "propose" / "references"

PROPOSE_SCRIPTS_DIR = Path(
    os.environ.get("KIMBISEO_PROPOSE_REFERENCES_DIR", str(_DEFAULT_PROPOSE_DIR))
).parent / "scripts"

# ---------------------------------------------------------------------------
# Compiled patterns
# ---------------------------------------------------------------------------

_DEADLINE_PATTERNS = [
    re.compile(r"(\d{4}-\d{1,2}-\d{1,2})"),
    re.compile(r"(\d{4}\.\d{1,2}\.\d{1,2})"),
    re.compile(r"(\d{4}년\s*\d{1,2}월\s*\d{1,2}일)"),
]
_AGENCY_PATTERN = re.compile(r"발주기관[:：]?\s*([^\n]+)")
_SCOPE_PATTERN = re.compile(
    r"사업범위[:：]?\s*(.{1,200}?)(?=\n|사업|예산|평가)", re.DOTALL
)
_EVALUATION_PATTERN = re.compile(
    r"평가항목[:：\n]?\s*(.{1,500}?)(?=\n\n|\Z)", re.DOTALL
)
_BUDGET_PATTERN = re.compile(
    r"(?:사업규모|예산|총사업비)[:：]?\s*([\d,]+\s*(?:억원|만원|원))"
)

# Korean RFP heading pattern: roman numerals, arabic numerals, or bracketed labels
_HEADING_RE = re.compile(
    r"^(\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]\.|[0-9]+\.|\[[^\]]+\])\s*[^\n]+)$",
    re.MULTILINE,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_rfp(
    source_value: "str | bytes",
    source_kind: Literal["hwp_path", "hwpx_path", "pdf_path", "raw_text"],
) -> dict:
    """Extract structured information from an RFP document.

    Args:
        source_value: File path string or raw text string depending on source_kind.
        source_kind: One of 'hwp_path', 'hwpx_path', 'pdf_path', or 'raw_text'.

    Returns:
        dict with keys:
            full_text (str)
            sections (list of {title, content})
            detected_fields ({deadline, agency, scope, evaluation, budget})
        On hwp_path exit-code 2 (manual paste required):
            {requires_manual_paste: True, full_text: '', sections: [], detected_fields: {}}

    Raises:
        RuntimeError: When hwp subprocess exits non-zero (not 2).
        ValueError: On unknown source_kind or path outside allowed intake dir.
    """
    if source_kind == "raw_text":
        full_text = source_value
    elif source_kind == "hwpx_path":
        path = _validate_intake_path(str(source_value))
        full_text = hwpx_runner.text_extract(path, format="plain")
    elif source_kind == "pdf_path":
        path = _validate_intake_path(str(source_value))
        # Primary: Anthropic native PDF intake — Claude reads the document
        # visually (tables → markdown, charts/scanned pages understood).
        # Fallback: pypdfium2 subprocess — text-layer only, but no API cost
        # and handles PDFs over the API's size/page limits.
        full_text = _extract_pdf_native(path)
        if full_text is None:
            # Force the subprocess interpreter to emit UTF-8 on stdout. Without
            # this, Korean Windows installs default to CP949 for sys.stdout in
            # spawned children, and any halfwidth CJK punctuation in the PDF
            # (e.g. U+FF62 「) crashes the script with UnicodeEncodeError before
            # the JSON payload ever reaches us.
            child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROPOSE_SCRIPTS_DIR / "extract_pdf.py"),
                    str(path),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120,
                env=child_env,
            )
            if result.returncode != 0:
                raise RuntimeError(f"PDF 추출 실패: {result.stderr[:200]}")
            parsed = json.loads(result.stdout)
            # extract_pdf.py returns text_by_page (list[str]); join into one body.
            # Keep a "text" key fallback for older script versions that returned
            # a flat string.
            full_text = parsed.get("text") or "\n\n".join(parsed.get("text_by_page", []))
    elif source_kind == "hwp_path":
        path = _validate_intake_path(str(source_value))
        full_text = _run_extract_hwp(str(path))
        if full_text is None:  # exit-2 sentinel
            return {
                "requires_manual_paste": True,
                "full_text": "",
                "sections": [],
                "detected_fields": {},
            }
    else:
        raise ValueError(f"알 수 없는 source_kind: {source_kind}")

    sections = _split_sections(full_text)
    detected = _detect_fields(full_text)
    return {"full_text": full_text, "sections": sections, "detected_fields": detected}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _run_extract_hwp(hwp_path: "str | Path") -> "str | None":
    """Run propose/scripts/extract_hwp.py on a binary .hwp file.

    Returns:
        Extracted text string on success.
        None when exit code is 2 (manual paste required).

    Raises:
        RuntimeError: On any non-zero exit code other than 2.
    """
    hwp_path = Path(hwp_path)
    out_json = hwp_path.with_suffix(".extract.json")
    argv = [
        "python",
        str(PROPOSE_SCRIPTS_DIR / "extract_hwp.py"),
        str(hwp_path),
        str(out_json),
    ]
    # Same CP949-stdout pitfall as the PDF subprocess — see the env-var note
    # at the pdf_path branch. extract_hwp.py writes JSON to a file, but any
    # Korean diagnostic on stderr would still crash without UTF-8 forcing.
    result = subprocess.run(
        argv,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if result.returncode == 2:
        return None  # manual-paste fallback sentinel
    if result.returncode != 0:
        stderr_tail = (result.stderr or "")[-200:]
        raise RuntimeError(f"RFP 추출 실패: {stderr_tail}")
    data = json.loads(out_json.read_text(encoding="utf-8"))
    return data.get("text", "")


def _split_sections(text: str) -> list:
    """Split text into sections by common Korean RFP headings.

    Returns:
        List of {title: str, content: str} dicts.
        Empty list when no headings are found.
    """
    matches = list(_HEADING_RE.finditer(text))
    sections = []
    for i, m in enumerate(matches):
        title = m.group(1).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        content = text[start:end].strip()
        sections.append({"title": title, "content": content})
    return sections


def _detect_fields(text: str) -> dict:
    """Run Korean heuristics to extract common RFP fields.

    Returns:
        dict with keys: deadline, agency, scope, evaluation, budget.
        Values are str when found, None otherwise.
    """
    detected: dict = {
        "deadline": None,
        "agency": None,
        "scope": None,
        "evaluation": None,
        "budget": None,
    }

    # Deadline: search within a window around 마감|제출기한
    for kw_match in re.finditer(r"마감|제출기한", text):
        window_start = max(0, kw_match.start() - 20)
        window_end = kw_match.end() + 80
        window = text[window_start:window_end]
        for pat in _DEADLINE_PATTERNS:
            dm = pat.search(window)
            if dm:
                detected["deadline"] = dm.group(1)
                break
        if detected["deadline"]:
            break

    m = _AGENCY_PATTERN.search(text)
    if m:
        detected["agency"] = m.group(1).strip()

    m = _SCOPE_PATTERN.search(text)
    if m:
        detected["scope"] = m.group(1).strip()

    m = _EVALUATION_PATTERN.search(text)
    if m:
        detected["evaluation"] = m.group(1).strip()

    m = _BUDGET_PATTERN.search(text)
    if m:
        detected["budget"] = m.group(1).strip()

    return detected
