"""Phase D T11 — Manual real-RFP verification script.

Runs the W1 L0→L4 orchestrator against the real 행정안전부 HWPX RFP file.

Usage (from repo root):

    # Offline mode (default — no API calls, uses scripted fake responses)
    .venv\\Scripts\\python.exe scripts\\verify_phase_d_real_rfp.py

    # Specify a different RFP path
    .venv\\Scripts\\python.exe scripts\\verify_phase_d_real_rfp.py --rfp path/to/rfp.hwpx

    # Live mode — uses real Anthropic API (~$0.10–$0.40)
    .venv\\Scripts\\python.exe scripts\\verify_phase_d_real_rfp.py --confirm-live

Exit codes:  0 = all checks passed,  1 = one or more checks failed.

Note on HWPX extraction:
  services.rfp_extract.extract_rfp uses hwpx_runner which shells out to
  a ``python`` subprocess that may resolve to the system Python (lacking
  hwpx).  This script bypasses that subprocess by calling hwpx.TextExtractor
  directly and then reusing rfp_extract._split_sections / _detect_fields to
  produce an identical intake dict shape.  No service code is modified.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# UTF-8 stdout (Windows default is CP949 which mangles Korean)
# ---------------------------------------------------------------------------
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Ensure repo root is on sys.path so service imports work when run as a script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_DEFAULT_RFP = _REPO_ROOT / "refs" / "sample_rfp_2026" / "rfp_main.hwpx"

_PASS = "[PASS]"
_FAIL = "[FAIL]"

# ---------------------------------------------------------------------------
# Scripted LLM responses for offline mode
# ---------------------------------------------------------------------------

_L1_OK = (
    '{"win_themes": [{"name": "AI 행정지원 통합", "rationale": "행안부 SaaS 표준 충족",'
    ' "linked_req_ids": ["REQ-aa"]}],'
    ' "section_outlines": ['
    '{"section_slug": "사업이해", "headings": ["배경", "목표"]},'
    '{"section_slug": "기술제안", "headings": ["아키텍처", "AI 공통기반"]},'
    '{"section_slug": "수행계획", "headings": ["일정"]},'
    '{"section_slug": "관리방안", "headings": ["품질"]},'
    '{"section_slug": "회사역량", "headings": ["실적"]}]}'
)

_W1_SLUGS = ("사업이해", "기술제안", "수행계획", "관리방안", "회사역량")

_SCRIPTED_RESPONSES = [
    _L1_OK,  # L1 strategy
    *[f"## {slug}\n\n### 본문\n실제 내용 (REQ-xx)\n" for slug in _W1_SLUGS],  # L2 x5
    '{"unmet": []}',  # L3 compliance gate
    (
        '{"criteria": ['
        '{"name": "기술 평가", "weight": 0.7, "coverage": 0.85, "evidence_snippet": "ok"},'
        '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8, "evidence_snippet": "ok"}],'
        ' "used_boilerplate": false}'
    ),  # L3 evaluation gate
]


class _FakeAnthropic:
    """Multi-response stand-in Anthropic client.

    Constructor takes a list of response strings. Each call to
    ``messages.create()`` pops the next item from the front and returns a
    fake response object carrying that text.  Raises ``IndexError`` when the
    list is exhausted — that signals the script scripted too few responses.
    """

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.messages = self

    def create(self, **kwargs):  # noqa: ANN001
        if not self._responses:
            raise IndexError("_FakeAnthropic: ran out of scripted responses")
        text = self._responses.pop(0)
        block = type("Block", (), {"text": text})()
        return type("Resp", (), {"content": [block]})()


# ---------------------------------------------------------------------------
# HWPX extraction helper (bypasses hwpx_runner subprocess)
# ---------------------------------------------------------------------------


def _extract_hwpx_direct(hwpx_path: Path) -> dict:
    """Build an rfp_extract-compatible intake dict from an HWPX file.

    Uses hwpx.TextExtractor directly (in-process) instead of going through
    hwpx_runner, which shells out to a bare ``python`` that may not have hwpx
    on the system Python's site-packages.  The returned dict has the same
    shape as services.rfp_extract.extract_rfp:
        {full_text, sections, detected_fields}
    """
    from hwpx import TextExtractor
    from services.rfp_extract import _split_sections, _detect_fields  # noqa: PLC2701

    with TextExtractor(str(hwpx_path)) as ext:
        full_text = ext.extract_text(skip_empty=True)

    sections = _split_sections(full_text)
    detected = _detect_fields(full_text)
    return {"full_text": full_text, "sections": sections, "detected_fields": detected}


# ---------------------------------------------------------------------------
# Step functions
# ---------------------------------------------------------------------------

_failed: list[str] = []


def _check(label: str, ok: bool, detail: str = "") -> bool:
    if ok:
        print(f"  {_PASS} {label}")
    else:
        print(f"  {_FAIL} {label}" + (f": {detail}" if detail else ""))
        _failed.append(label)
    return ok


def step_1_locate_rfp(rfp_path: Path) -> bool:
    print("\n[Step 1] Locate RFP file")
    exists = rfp_path.exists()
    _check("RFP file exists", exists, str(rfp_path))
    if not exists:
        return False
    size_mb = rfp_path.stat().st_size / (1024 * 1024)
    _check("RFP file non-empty (>100 KB)", size_mb > 0.1, f"{size_mb:.2f} MB")
    print(f"  Path : {rfp_path}")
    print(f"  Size : {size_mb:.2f} MB")
    return exists


def step_2_extract_rfp(rfp_path: Path) -> "dict | None":
    """Extract HWPX text using hwpx.TextExtractor directly."""
    print("\n[Step 2] Extract RFP via hwpx.TextExtractor (direct in-process)")

    try:
        intake = _extract_hwpx_direct(rfp_path)
    except Exception as exc:  # noqa: BLE001
        _check("extraction succeeded", False, str(exc))
        return None

    _check("extraction returned dict", isinstance(intake, dict))
    _check(
        "full_text is non-empty str",
        isinstance(intake.get("full_text"), str) and len(intake.get("full_text", "")) > 0,
        f"len={len(intake.get('full_text', ''))}",
    )
    _check(
        "sections is non-empty list",
        isinstance(intake.get("sections"), list) and len(intake.get("sections", [])) > 0,
        f"count={len(intake.get('sections', []))}",
    )
    _check("detected_fields is dict", isinstance(intake.get("detected_fields"), dict))

    ft_len = len(intake.get("full_text", ""))
    sec_count = len(intake.get("sections", []))
    df_keys = list(intake.get("detected_fields", {}).keys())
    print(f"  full_text length : {ft_len:,} chars")
    print(f"  sections         : {sec_count}")
    print(f"  detected_fields  : {df_keys}")
    return intake


def step_3_build_ledger(intake: dict) -> "object | None":
    print("\n[Step 3] Build requirements ledger via services.proposal_data.build_requirements_ledger")
    from services.proposal_data import build_requirements_ledger

    try:
        ledger = build_requirements_ledger(intake)
    except Exception as exc:  # noqa: BLE001
        _check("build_requirements_ledger succeeded", False, str(exc))
        return None

    _check("ledger has entries", len(ledger.entries) >= 1, f"len={len(ledger.entries)}")
    entries_preview = ledger.entries[:3]
    print(f"  ledger entries   : {len(ledger.entries)}")
    for i, e in enumerate(entries_preview):
        print(f"    [{i}] req_id={e.req_id}  section='{e.source_section}'")
    return ledger


def step_4_offline_orchestrator(intake: dict) -> bool:
    print("\n[Step 4] Offline orchestrator run (fake Anthropic client)")
    from services.propose_orchestrator import propose_l0_l4, W1_SECTIONS

    client = _FakeAnthropic(list(_SCRIPTED_RESPONSES))
    try:
        out = propose_l0_l4(intake, client=client)
    except Exception as exc:  # noqa: BLE001
        _check("propose_l0_l4 completed", False, str(exc))
        return False

    _check("propose_l0_l4 completed", True)
    _check(
        "result is dict with all keys",
        set(out.keys()) >= {
            "ledger", "strategy", "sections", "full_draft_md",
            "gate_results", "blocked", "gate_overrides", "final_md",
        },
    )
    _check("blocked is False", out["blocked"] is False, f"blocked={out['blocked']}")
    _check(
        "all 5 W1 sections in result",
        set(W1_SECTIONS).issubset(set(out["sections"].keys())),
        f"keys={list(out['sections'].keys())}",
    )
    _check(
        "final_md is non-empty",
        isinstance(out.get("final_md"), str) and len(out.get("final_md", "")) > 0,
    )
    _check("ledger entries non-empty", len(out["ledger"].entries) >= 1)
    _check("3 gate results returned", len(out["gate_results"]) == 3)
    all_gates_ok = all(g.passed or g.error for g in out["gate_results"])
    _check("all gates passed or infra-advisory", all_gates_ok)

    print(f"  final_md length  : {len(out.get('final_md') or ''):,} chars")
    print(f"  gate names       : {[g.name for g in out['gate_results']]}")
    return out["blocked"] is False


def step_5_live_orchestrator(intake: dict) -> bool:
    print("\n[Step 5] Live orchestrator run (real Anthropic API)")
    print("  WARNING: This will call the Anthropic API (~$0.10–$0.40).")

    if not os.environ.get("ANTHROPIC_API_KEY"):
        _check("ANTHROPIC_API_KEY set", False, "env var missing")
        return False

    from services.propose_orchestrator import propose_l0_l4, W1_SECTIONS

    try:
        out = propose_l0_l4(intake)
    except Exception as exc:  # noqa: BLE001
        _check("propose_l0_l4 live completed", False, str(exc))
        return False

    _check("live run completed", True)
    _check(
        "all 5 W1 sections in result",
        set(W1_SECTIONS).issubset(set(out["sections"].keys())),
    )
    _check("gate_results non-empty", len(out["gate_results"]) == 3)
    _check(
        "final_md or blocked recorded",
        out["blocked"] is True
        or (isinstance(out.get("final_md"), str) and len(out.get("final_md", "")) > 0),
    )

    print(f"  blocked          : {out['blocked']}")
    print(f"  gate names       : {[g.name for g in out['gate_results']]}")
    if out.get("final_md"):
        print(f"  final_md length  : {len(out['final_md']):,} chars")
    return True


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase D T11 — verify W1 L0→L4 orchestrator against real RFP"
    )
    parser.add_argument(
        "--rfp",
        type=Path,
        default=_DEFAULT_RFP,
        metavar="PATH",
        help=f"Path to HWPX RFP file (default: {_DEFAULT_RFP})",
    )
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        default=False,
        help="Run with real Anthropic API instead of offline stub (~$0.10–$0.40)",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("Phase D T11 — W1 L0→L4 real-RFP verification")
    print("=" * 60)

    # Step 1
    if not step_1_locate_rfp(args.rfp):
        print("\n[ABORT] RFP file not found — cannot continue.")
        return 1

    # Step 2
    intake = step_2_extract_rfp(args.rfp)
    if intake is None:
        print("\n[ABORT] Extraction failed — cannot continue.")
        return 1

    # Step 3
    step_3_build_ledger(intake)

    # Step 4 or 5
    if args.confirm_live:
        step_5_live_orchestrator(intake)
    else:
        step_4_offline_orchestrator(intake)

    # Summary
    print("\n" + "=" * 60)
    if _failed:
        print(f"RESULT: {len(_failed)} check(s) FAILED: {_failed}")
        return 1
    else:
        print("RESULT: ALL CHECKS PASSED")
        return 0


if __name__ == "__main__":
    sys.exit(main())
