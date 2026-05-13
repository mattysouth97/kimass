"""Extract structured text from a Korean HWP tender / RFP document.

Primary path: `pyhwp` package's `hwp5txt` CLI (installs with `pip install pyhwp`).
Fallback path (requires manual install, not attempted here):
    libreoffice --headless --convert-to txt <file.hwp>

Usage:
    python extract_hwp.py <input.hwp> [output.json]

Exit codes:
    0 = success
    2 = file not found or parse failure with clear user guidance (not an unexpected crash)

The parser detects Korean section markers as heading candidates:
    제N장 / 제N절 / N. / N) / 가. / 나. / 다. / 1) / 2) / □ / ○ / ▶ / ◎

Output JSON shape:
    {
      "file": str,
      "char_count": int,
      "text": str,
      "heading_candidates": [{"line_no": int, "text": str, "level_guess": int}]
    }
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


HEADING_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"^\s*제\s*\d+\s*장\b"), 1),
    (re.compile(r"^\s*제\s*\d+\s*절\b"), 2),
    (re.compile(r"^\s*\d+\.\s+\S"), 2),
    (re.compile(r"^\s*\d+\)\s+\S"), 3),
    (re.compile(r"^\s*[가-힣]\.\s+\S"), 3),
    (re.compile(r"^\s*[\u25A1\u25CB\u25B6\u25CE\u25A0\u25CF]\s*\S"), 3),
    (re.compile(r"^\s*[IVXLCDM]+\.\s+\S"), 1),
]


def _classify_heading(line: str) -> int | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return None
    for pattern, level in HEADING_PATTERNS:
        if pattern.search(line):
            return level
    return None


def _run_hwp5txt(hwp_path: Path) -> str:
    result = subprocess.run(
        ["hwp5txt", str(hwp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"hwp5txt exited {result.returncode}: {result.stderr.strip()[:400]}"
        )
    return result.stdout


def extract(hwp_path: Path) -> dict:
    text = _run_hwp5txt(hwp_path)
    lines = text.splitlines()
    headings = []
    for line_no, line in enumerate(lines, start=1):
        level = _classify_heading(line)
        if level is not None:
            headings.append(
                {
                    "line_no": line_no,
                    "text": line.strip(),
                    "level_guess": level,
                }
            )
    return {
        "file": str(hwp_path),
        "char_count": len(text),
        "text": text,
        "heading_candidates": headings,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    hwp_path = Path(argv[1])
    if not hwp_path.exists():
        print(f"ERROR: file not found: {hwp_path}", file=sys.stderr)
        return 2
    try:
        result = extract(hwp_path)
    except FileNotFoundError:
        print(
            "ERROR: hwp5txt is not on PATH. Install with: pip install pyhwp\n"
            "Manual fallback: open the HWP in a viewer, copy text, paste into the /propose intake.",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:
        print(
            f"ERROR: hwp5txt failed to parse {hwp_path.name}: {exc}\n"
            "Manual fallback: open the HWP in a viewer, copy text, paste into the /propose intake.\n"
            "Optional: install LibreOffice and run `soffice --headless --convert-to txt <file.hwp>` as a secondary path.",
            file=sys.stderr,
        )
        return 2
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if len(argv) >= 3:
        Path(argv[2]).write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
