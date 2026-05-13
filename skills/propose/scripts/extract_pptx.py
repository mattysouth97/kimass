"""Extract structured JSON from a PPTX company deck.

Usage:
    python extract_pptx.py <input.pptx> [output.json]

If output.json is omitted, JSON is written to stdout.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pptx import Presentation


def _slide_title(slide) -> str | None:
    if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
        text = slide.shapes.title.text_frame.text.strip()
        return text or None
    return None


def _bullets(slide) -> list[str]:
    bullets: list[str] = []
    for shape in slide.shapes:
        if shape == slide.shapes.title:
            continue
        if not shape.has_text_frame:
            continue
        for para in shape.text_frame.paragraphs:
            text = para.text.strip()
            if text:
                bullets.append(text)
    return bullets


def _notes(slide) -> str:
    if not slide.has_notes_slide:
        return ""
    tf = slide.notes_slide.notes_text_frame
    return tf.text.strip() if tf else ""


def _image_count(slide) -> int:
    return sum(1 for shape in slide.shapes if shape.shape_type == 13)


def extract(pptx_path: Path) -> dict:
    prs = Presentation(str(pptx_path))
    slides = []
    for idx, slide in enumerate(prs.slides, start=1):
        slides.append(
            {
                "index": idx,
                "title": _slide_title(slide),
                "bullets": _bullets(slide),
                "notes": _notes(slide),
                "image_count": _image_count(slide),
                "shape_count": len(slide.shapes),
            }
        )
    return {
        "file": str(pptx_path),
        "slide_count": len(slides),
        "slides": slides,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    pptx_path = Path(argv[1])
    if not pptx_path.exists():
        print(f"ERROR: file not found: {pptx_path}", file=sys.stderr)
        return 2
    result = extract(pptx_path)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if len(argv) >= 3:
        Path(argv[2]).write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
