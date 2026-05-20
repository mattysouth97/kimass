"""Lint a Markdown proposal draft for unsourced factual claims.

A "factual-claim paragraph" is one that contains at least one of:
    - a number (e.g., 12, 3.5, 2026)
    - a percentage (e.g., 15%)
    - a currency amount (원, ₩, KRW, $, USD)
    - a date-like token (e.g., 2026-04-15, 2026년 4월)
    - a named-entity hint (capitalized multi-word or 한글 proper-noun pattern)

Such paragraphs MUST contain at least one [src: artifact#locator] token on the
same paragraph. Exits 1 when unsourced_ratio >= threshold (default 0.10),
making the linter usable as a CI gate or a pre-export check inside /propose.

Usage:
    python citation_lint.py <input.md> [--threshold 0.10]

Output JSON shape:
    {
      "total_paragraphs": int,
      "factual_paragraphs": int,
      "placeholder_paragraphs": int,
      "flagged_paragraphs": int,
      "unsourced_ratio": float,
      "threshold": float,
      "flagged_excerpts": [{"line_no": int, "excerpt": str, "reason": str}]
    }
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


CITATION_RE = re.compile(r"\[src:\s*[^\]]+\]")
NUMBER_RE = re.compile(r"(?<!\w)\d[\d,]*(?:\.\d+)?(?!\w)")
PERCENT_RE = re.compile(r"\d+(?:\.\d+)?\s*%")
CURRENCY_RE = re.compile(r"(원|₩|KRW|\$|USD|억|만원)")
DATE_RE = re.compile(r"(\d{4}[-./]\d{1,2}(?:[-./]\d{1,2})?|\d{4}년\s*\d{1,2}월)")
KOREAN_PROPER_RE = re.compile(r"[가-힣]{2,}(?:공사|공단|구청|시청|부|청|원|위원회|주식회사|\(주\))")
PLACEHOLDER_RE = re.compile(r"\(예시\)|(?<!\w)ILLUSTRATIVE(?!\w)")


def _is_factual(paragraph: str) -> str | None:
    if PERCENT_RE.search(paragraph):
        return "contains percentage"
    if CURRENCY_RE.search(paragraph):
        return "contains currency term"
    if DATE_RE.search(paragraph):
        return "contains date"
    if KOREAN_PROPER_RE.search(paragraph):
        return "names a Korean proper noun / entity"
    if NUMBER_RE.search(paragraph):
        return "contains a numeric claim"
    return None


def _is_structural(paragraph: str) -> bool:
    """Skip markdown headings and blockquote ANALYST-FILL placeholders.

    Headings are labels, not claims. Blockquotes marked ANALYST FILL are
    acknowledged TBDs the analyst will resolve, and are already self-flagged.
    """
    stripped = paragraph.lstrip()
    if stripped.startswith("#"):
        return True
    if stripped.startswith(">") and "ANALYST FILL" in stripped:
        return True
    return False


def lint(markdown_text: str) -> dict:
    raw_lines = markdown_text.splitlines()
    paragraphs: list[tuple[int, str]] = []
    buf: list[str] = []
    buf_start = 0
    for idx, line in enumerate(raw_lines, start=1):
        if line.strip():
            if not buf:
                buf_start = idx
            buf.append(line)
        else:
            if buf:
                paragraphs.append((buf_start, "\n".join(buf)))
                buf = []
    if buf:
        paragraphs.append((buf_start, "\n".join(buf)))

    factual = 0
    placeholder = 0
    flagged: list[dict] = []
    for line_no, para in paragraphs:
        if _is_structural(para):
            continue
        reason = _is_factual(para)
        if reason is None:
            continue
        has_citation = bool(CITATION_RE.search(para))
        if not has_citation and PLACEHOLDER_RE.search(para):
            # Explicit illustrative/draft marker — not a load-bearing claim;
            # excluded from the factual denominator AND the flagged set.
            placeholder += 1
            continue
        factual += 1
        if not has_citation:
            excerpt = para.strip()[:180]
            flagged.append({"line_no": line_no, "excerpt": excerpt, "reason": reason})

    unsourced_ratio = (len(flagged) / factual) if factual else 0.0
    return {
        "total_paragraphs": len(paragraphs),
        "factual_paragraphs": factual,
        "placeholder_paragraphs": placeholder,
        "flagged_paragraphs": len(flagged),
        "unsourced_ratio": round(unsourced_ratio, 4),
        "flagged_excerpts": flagged,
    }


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("markdown_path")
    parser.add_argument("--threshold", type=float, default=0.10)
    args = parser.parse_args(argv[1:])

    md_path = Path(args.markdown_path)
    if not md_path.exists():
        print(f"ERROR: file not found: {md_path}", file=sys.stderr)
        return 2

    result = lint(md_path.read_text(encoding="utf-8"))
    result["threshold"] = args.threshold
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
    sys.stdout.write("\n")
    return 0 if result["unsourced_ratio"] < args.threshold else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
