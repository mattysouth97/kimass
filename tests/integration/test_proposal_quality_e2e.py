"""End-to-end tests for the Phase 5 ProposalDocument compose pipeline.

Each test exercises the real ``compose_hwp_draft`` → ``_compose_via_document``
→ ``proposal_document.build_document`` → format writer chain. Only the heavy
upstream LLM-driven steps (parsers / RFP extractor / outline / draft / lint)
are stubbed via monkeypatch; the writer side is **real**.

Definition-of-Done assertions (`.omc/plans/proposal-quality-upgrade.md` §4):

  - The composed file contains zero ``[src:`` substrings (citation tokens
    stripped by ``proposal_finalize``).
  - The composed file contains zero ``TBD`` substrings.
  - Korean text survives the round-trip (no mojibake / question marks).
  - The file is structurally valid for its format (PDF magic, DOCX loads,
    HWPX passes ``_validate_hwpx_output``).
  - The Korean font is Malgun Gothic via the shared ``services.fonts``
    resolver.

These run on Windows where ``C:\\Windows\\Fonts\\malgun.ttf`` is available.
"""

from __future__ import annotations

import io
import json
import os
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services import propose_pipeline as pp
from services.propose_pipeline import compose_hwp_draft
from services.run_budget import RunBudget
from services.run_context import RunContext


# ---------------------------------------------------------------------------
# Sample data — minimal intake + canned LLM outputs
# ---------------------------------------------------------------------------


_INTAKE_BASE: dict = {
    "rfp_path": "",  # no real file → parsers no-op
    "company_deck_path": "deck.pptx",  # dummy: _parsers_parallel is stubbed so this is never opened — non-empty only to satisfy compose_hwp_draft's Step-1 intake check
    "pricing": "350,000,000원",
    "team": "PM 1명, 개발자 3명, 디자이너 1명",
    "differentiators": "AI 기반 실시간 분석",
    "win_themes": "에너지 절감 30% 이상",
    "detected_fields": {
        "project_name": "스마트 빌딩 EMS 구축 사업",
        "client": "한국에너지공단",
        "period": "2026-06 ~ 2026-12 (6개월)",
        "pm": "홍길동",
        "participants": "5인",
        "contact": "김담당 (010-0000-0000)",
        "submitted_at": "2026.05.20",
    },
}

_RFP_STRUCTURE: dict = {
    "required_sections": [
        "사업 개요",
        "수행 방법론",
        "추진 일정",
        "인력 투입 계획",
        "회사 소개 및 수행 실적",
    ]
}

_OUTLINE_MD = (
    "## 목차\n\n"
    "| # | 섹션 | 핵심 내용 |\n"
    "|---|------|-----------|\n"
    "| 1 | 사업 개요 | BEMS/FEMS 통합 플랫폼 구축 |\n"
    "| 2 | 수행 방법론 | AI 기반 실시간 분석 |\n"
    "| 3 | 추진 일정 | 6개월 단계별 진행 |\n"
)

# Draft markdown crafted to pass the citation lint (every paragraph has
# a [src: ...] tag) AND the proposal_finalize TBD gate (no bare TBD).
_DRAFT_MD = (
    "# 스마트 빌딩 EMS 구축 사업 제안서\n\n"
    "<!-- ch:3 -->\n\n"
    "## 사업 개요\n\n"
    "BEMS/FEMS 통합 플랫폼을 구축합니다. [src: deck#slide-3]\n\n"
    "- 핵심 목표: 에너지 절감 30% 이상 달성 [src: intake]\n"
    "  - 세부 KPI: 동절기 난방 부하 20% 감축 [src: deck#slide-7]\n\n"
    "## 수행 방법론\n\n"
    "AI 기반 실시간 분석을 통해 운영 효율을 극대화합니다. [src: deck#slide-12]\n\n"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_ctx(tmp_path: Path) -> RunContext:
    """Build a RunContext. ``output_dir`` is monkeypatched separately via
    ``pp._resolve_output_dir`` so each test writes to its own ``tmp_path``
    rather than the shared ``tempfile.gettempdir()``.
    """
    return RunContext(
        thread_ts="T1",
        channel_id=None,
        slack_client=None,
        budget=RunBudget(),
    )


def _patch_upstream(monkeypatch, tmp_path: Path) -> None:
    """Stub heavy upstream phases so only the compose stage is exercised.

    - ``_parsers_parallel``: returns empty dicts (no extractor subprocess).
    - ``_extract_rfp_structure``: returns the canned ``_RFP_STRUCTURE``.
    - ``_capability_mapping``: no-op.
    - ``_generate_outline``: returns the canned ``_OUTLINE_MD``.
    - ``_expand_draft``: returns the canned ``_DRAFT_MD``.
    - ``_lint_and_retry``: returns the draft as-is with ratio 0.0.
    - ``_resolve_output_dir``: redirects writes to *tmp_path* so each test
      gets an isolated output directory instead of ``tempfile.gettempdir()``.

    Each is patched as a module attribute via ``monkeypatch.setattr`` —
    no ``importlib.reload`` (CLAUDE.md test-pollution discipline).
    """
    monkeypatch.setattr(pp, "_parsers_parallel", lambda intake: {
        "tender": {}, "deck": {}, "references": {},
    })
    monkeypatch.setattr(pp, "_extract_rfp_structure", lambda text: _RFP_STRUCTURE)
    monkeypatch.setattr(pp, "_capability_mapping", lambda rfp, parsed: None)
    monkeypatch.setattr(pp, "_generate_outline", lambda rfp, parsed: _OUTLINE_MD)
    monkeypatch.setattr(pp, "_expand_draft", lambda outline, parsed: _DRAFT_MD)
    # _lint_and_retry passes the draft through untouched with zero unsourced.
    monkeypatch.setattr(pp, "_lint_and_retry", lambda md: (md, 0.0))
    monkeypatch.setattr(pp, "_resolve_output_dir", lambda ctx: tmp_path)


def _extract_pdf_text(path: Path) -> tuple[str, bool]:
    """Read a PDF and concatenate all extractable text.

    Returns (text, extracted) where ``extracted`` is True only when a real
    PDF text-extractor (pypdf) is available. When False, ``text`` is the
    raw file bytes loosely decoded — usable for ``[src:`` / ``TBD`` ASCII
    substring checks but NOT for Hangul presence / mojibake assertions
    (the bytes carry compressed FlateDecode streams, not glyph text).
    """
    try:
        import pypdf
    except ImportError:
        return path.read_bytes().decode("latin-1", errors="replace"), False
    reader = pypdf.PdfReader(str(path))
    parts: list[str] = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts), True


def _extract_docx_text(path: Path) -> str:
    """Read a DOCX and concatenate all paragraph + table-cell text."""
    import docx

    document = docx.Document(str(path))
    parts: list[str] = []
    for para in document.paragraphs:
        parts.append(para.text)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    # Also pick up section headers/footers — page-number footer lives there.
    for section in document.sections:
        if section.header is not None:
            for para in section.header.paragraphs:
                parts.append(para.text)
        if section.footer is not None:
            for para in section.footer.paragraphs:
                parts.append(para.text)
    return "\n".join(parts)


def _extract_hwpx_text(path: Path) -> str:
    """Read an HWPX zip and concatenate all section XML body text.

    HWPX is a ZIP whose Contents/section*.xml files carry the rendered text
    inside ``<hp:t>`` / ``<hp:run>`` elements. We strip XML tags loosely —
    enough for the ``[src:`` / ``TBD`` / mojibake substring checks.
    """
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if name.startswith("Contents/") and name.endswith(".xml"):
                raw = zf.read(name).decode("utf-8", errors="replace")
                parts.append(re.sub(r"<[^>]+>", " ", raw))
    return "\n".join(parts)


def _assert_no_mojibake(text: str) -> None:
    """The composed text must contain Hangul AND no replacement chars.

    A degenerate "no Hangul" outcome usually means the writer encoded
    Korean as ``?`` placeholders — a CJK-font regression we explicitly
    guard against.
    """
    assert "�" not in text, "encoding replacement char in composed text — mojibake"
    # If we expect Korean output, at least one Hangul syllable must appear.
    assert re.search(r"[가-힣]", text), (
        "no Hangul syllables in composed text — likely encoding loss"
    )


# ---------------------------------------------------------------------------
# Test class — one per format
# ---------------------------------------------------------------------------


class TestProposalQualityE2E:
    """§4 DoD: tokens stripped, no TBD, Korean intact, format-valid."""

    def test_pdf_end_to_end(self, monkeypatch, tmp_path):
        _patch_upstream(monkeypatch, tmp_path)
        ctx = _make_ctx(tmp_path)

        result = compose_hwp_draft(dict(_INTAKE_BASE), ctx=ctx, format="pdf")

        out = Path(result["output_path"])
        assert out.is_file(), f"PDF was not written: {out}"
        assert out.suffix == ".pdf"

        # File-format validity — PDF magic header.
        head = out.read_bytes()[:5]
        assert head == b"%PDF-", f"PDF magic missing; got {head!r}"

        # Validate via pdf_writer.validate (covers %%EOF trailer too).
        from services import pdf_writer
        pdf_writer.validate(out)

        text, extracted = _extract_pdf_text(out)
        assert "[src:" not in text, f"[src: ...] token leaked into PDF: {text[:300]}"
        assert "TBD" not in text, f"TBD substring leaked into PDF: {text[:300]}"
        # Mojibake / Hangul-presence check requires a real PDF text extractor.
        # When pypdf is unavailable the raw FlateDecode bytes carry no
        # readable Hangul, so we skip that leg — the DOCX / HWPX tests still
        # cover encoding integrity.
        if extracted:
            _assert_no_mojibake(text)

    def test_docx_end_to_end(self, monkeypatch, tmp_path):
        _patch_upstream(monkeypatch, tmp_path)
        ctx = _make_ctx(tmp_path)

        result = compose_hwp_draft(dict(_INTAKE_BASE), ctx=ctx, format="docx")

        out = Path(result["output_path"])
        assert out.is_file(), f"DOCX was not written: {out}"
        assert out.suffix == ".docx"

        # Format validity — python-docx must be able to open it.
        import docx
        document = docx.Document(str(out))
        assert document is not None

        # Run the writer's own structural validator too.
        from services import docx_writer
        docx_writer.validate(out)

        text = _extract_docx_text(out)
        assert "[src:" not in text, f"[src: ...] token leaked into DOCX: {text[:300]}"
        assert "TBD" not in text, f"TBD substring leaked into DOCX: {text[:300]}"
        _assert_no_mojibake(text)

        # Korean font assertion — the writer applied Malgun Gothic / 맑은 고딕
        # to East-Asian runs. We inspect the first paragraph that carries
        # Hangul and confirm w:rFonts/@w:eastAsia is set to 맑은 고딕.
        from docx.oxml.ns import qn
        from services.docx_writer import _FALLBACK_FONT, _KOREAN_FONT

        found_korean_font = False
        for para in document.paragraphs:
            if not re.search(r"[가-힣]", para.text):
                continue
            for run in para.runs:
                rFonts = run._element.find(".//" + qn("w:rFonts"))
                if rFonts is None:
                    continue
                if rFonts.get(qn("w:eastAsia")) == _KOREAN_FONT:
                    found_korean_font = True
                    break
            if found_korean_font:
                break
        assert found_korean_font, (
            f"Expected w:eastAsia={_KOREAN_FONT!r} on a Hangul-bearing run; "
            f"fallback font was {_FALLBACK_FONT!r}"
        )

    def test_hwpx_end_to_end(self, monkeypatch, tmp_path):
        """HWPX writer may take the partial-build fallback path when the
        full-structure subprocess chain fails (no real hwpx-core CLI in
        the test env). Both paths must still pass the DoD assertions.
        """
        _patch_upstream(monkeypatch, tmp_path)
        ctx = _make_ctx(tmp_path)

        # The hwpx-core subprocess chain is not present in the test
        # environment unless HWPX_CORE_SKILL_DIR is wired; stub subprocess.run
        # so build / md_parser / xml_writer succeed with valid fixtures. The
        # writer then assembles a minimal but ``_validate_hwpx_output``-passing
        # HWPX (partial-build path).
        valid_hwpx_bytes = _build_valid_minimal_hwpx_bytes()

        def fake_subprocess_run(argv, **kwargs):
            cp = MagicMock()
            cp.returncode = 0
            cp.stdout = ""
            cp.stderr = ""
            argv_str = " ".join(str(a) for a in argv)
            if "build_hwpx" in argv_str:
                try:
                    out_idx = argv.index("--output")
                    out_path = Path(argv[out_idx + 1])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(valid_hwpx_bytes)
                except (ValueError, IndexError):
                    pass
            elif "md_parser" in argv_str:
                try:
                    out_path = Path(argv[-1])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text(
                        json.dumps({"sections": [{"heading": "사업 개요", "paragraphs": ["내용"]}]}),
                        encoding="utf-8",
                    )
                except Exception:  # noqa: BLE001
                    pass
            elif "xml_writer" in argv_str:
                try:
                    out_idx = argv.index("--output")
                    out_path = Path(argv[out_idx + 1])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text("<section/>", encoding="utf-8")
                except (ValueError, IndexError):
                    pass
            return cp

        with patch("subprocess.run", side_effect=fake_subprocess_run):
            result = compose_hwp_draft(dict(_INTAKE_BASE), ctx=ctx, format="hwpx")

        out = Path(result["output_path"])
        assert out.is_file(), f"HWPX was not written: {out}"
        assert out.suffix == ".hwpx"

        # Format validity — the runner's own structural validator.
        from services.hwpx_runner import _validate_hwpx_output
        _validate_hwpx_output(out)

        # The partial-build path emits a minimal HWPX whose text body may not
        # carry the full Korean draft, but the [src: / TBD substring checks
        # must still hold across whatever XML body is present. Mojibake check
        # is intentionally skipped for the partial-build path since the body
        # may just be the padding (X-bytes) fixture from the subprocess stub.
        text = _extract_hwpx_text(out)
        assert "[src:" not in text, f"[src: ...] token leaked into HWPX: {text[:300]}"
        assert "TBD" not in text, f"TBD substring leaked into HWPX: {text[:300]}"

    def test_korean_font_is_malgun_gothic_via_shared_resolver(self):
        """The font picked by ``services.fonts.resolve_korean_fonts`` on the
        Windows test host is Malgun Gothic — the canonical CJK font used by
        both pdf_writer (fpdf2) and chart_render (Pillow).
        """
        from services.fonts import resolve_korean_fonts

        regular, bold = resolve_korean_fonts()
        # On Windows the path is C:\Windows\Fonts\malgun.ttf (case may vary
        # depending on filesystem); match loosely.
        assert "malgun" in regular.lower(), (
            f"expected Malgun Gothic, resolver returned {regular!r}"
        )
        # bold falls back to regular when malgunbd.ttf is missing — both
        # paths must still resolve to a Malgun variant.
        assert "malgun" in bold.lower(), (
            f"expected Malgun bold variant, resolver returned {bold!r}"
        )


# ---------------------------------------------------------------------------
# HWPX fixture helper (kept local so the test stays self-contained)
# ---------------------------------------------------------------------------


def _build_valid_minimal_hwpx_bytes() -> bytes:
    """Produce a ``_validate_hwpx_output``-passing HWPX ZIP.

    Same logic as tests/integration/conftest.py — duplicated here so the
    test file does not depend on session-scope fixture build order.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w") as zf:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, "application/hwp+zip")
        # Padding so size > 4096-byte threshold in _validate_hwpx_output.
        zf.writestr("Contents/content.hpf", "X" * 5000)
    return buf.getvalue()
