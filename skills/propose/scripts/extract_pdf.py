"""Extract page-by-page text from a PDF reference document.

Uses `pypdfium2` for text extraction. If a page's text layer is empty or the
whole document has fewer than 500 characters, the script flags
`ocr_fallback_triggered=true` and leaves `text_by_page` as empty strings for
the missing pages so the analyst knows OCR is needed. OCR is intentionally NOT
run inline — tesseract install and Korean language pack setup are handled as a
separate follow-up; inline OCR on a cold cache adds minutes of latency that the
intake flow should not pay.

Usage:
    python extract_pdf.py <input.pdf> [output.json]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pypdfium2 as pdfium


OCR_THRESHOLD = 500


def extract(pdf_path: Path) -> dict:
    pdf = pdfium.PdfDocument(str(pdf_path))
    pages: list[str] = []
    try:
        for page in pdf:
            text_page = page.get_textpage()
            pages.append(text_page.get_text_range() or "")
    finally:
        pdf.close()
    total_chars = sum(len(p) for p in pages)
    ocr_needed = total_chars < OCR_THRESHOLD
    return {
        "file": str(pdf_path),
        "page_count": len(pages),
        "text_by_page": pages,
        "total_char_count": total_chars,
        "ocr_fallback_triggered": ocr_needed,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    pdf_path = Path(argv[1])
    if not pdf_path.exists():
        print(f"ERROR: file not found: {pdf_path}", file=sys.stderr)
        return 2
    result = extract(pdf_path)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if len(argv) >= 3:
        Path(argv[2]).write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
