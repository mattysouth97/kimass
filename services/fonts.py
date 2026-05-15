"""Shared Korean (CJK) font resolution for proposal output writers.

Single source of truth used by pdf_writer.py, chart_render.py and any other
component that needs to embed Hangul glyphs. Resolution order:

    1. KIMBISEO_PDF_FONT_PATH env var (absolute path to a .ttf/.ttc)
    2. Windows: C:/Windows/Fonts/malgun.ttf (Malgun Gothic — ships with
       every Korean-capable Windows install)
    3. Linux: Noto Sans CJK locations (install via `fonts-noto-cjk`)
    4. macOS: AppleSDGothicNeo

`FontResolutionError` is the canonical class; `PdfFontError` remains as a
backward-compatible alias so existing imports in pdf_writer keep working.
"""

import os
from pathlib import Path


class FontResolutionError(RuntimeError):
    """Raised when no CJK-capable font can be resolved."""


# Backward-compat alias — pdf_writer.py still re-exports this name.
PdfFontError = FontResolutionError


# Candidate (regular, bold) font paths by platform — first existing wins.
# bold may be None; it then falls back to the regular file.
FONT_CANDIDATES: list[tuple[str, str | None]] = [
    (r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\malgunbd.ttf"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
    ("/System/Library/Fonts/AppleSDGothicNeo.ttc", None),
]


def resolve_korean_fonts(
    candidates: list[tuple[str, str | None]] | None = None,
) -> tuple[str, str]:
    """Return (regular_path, bold_path). bold_path falls back to regular.

    Honors the KIMBISEO_PDF_FONT_PATH override (used for both styles).
    `candidates` lets callers (e.g. tests) inject a custom search list while
    still exercising the same env-override / file-existence logic.
    Raises FontResolutionError if nothing usable is found.
    """
    override = os.environ.get("KIMBISEO_PDF_FONT_PATH", "").strip()
    if override:
        if not Path(override).is_file():
            raise FontResolutionError(
                f"KIMBISEO_PDF_FONT_PATH가 가리키는 파일이 없습니다: {override}"
            )
        return override, override

    search = candidates if candidates is not None else FONT_CANDIDATES
    for regular, bold in search:
        if Path(regular).is_file():
            bold_path = bold if (bold and Path(bold).is_file()) else regular
            return regular, bold_path

    raise FontResolutionError(
        "PDF 출력을 위한 한글 폰트를 찾지 못했습니다. KIMBISEO_PDF_FONT_PATH "
        "환경 변수에 .ttf/.ttc 경로를 지정하거나, Linux에서는 `fonts-noto-cjk` "
        "패키지를 설치하세요."
    )
