"""Phase C manual verification (programmatic equivalent of spec §6.3).

Runs four checks of the post-refactor W7 (deep_research) pipeline:

  1. Clean-sources path        — full pipeline against live Anthropic + Notion.
  2. Dirty-citation advisory   — crafted gate failure; gate reports, write proceeds.
  3. Forced gate infra failure — KIMBISEO_DR_GATE_FORCE_ERROR=citation env var.
  4. Structural parity         — Step 1's and Step 3's KMS pages have the same
                                  body shape and Source=Slack.

SIDE EFFECTS — this script makes real API calls. By default it refuses to run.
Pass --confirm-live to acknowledge cost (≈$0.20–$0.40 in Anthropic tokens) and
KMS pollution (each non-blocked step creates one Notion KMS page; delete or
keep them per your judgment).

  .venv/Scripts/python.exe scripts/verify_phase_c.py --confirm-live

Step 2 verifies the advisory-gate contract: a failed L3 gate is recorded into
the KMS page as a verification warning and never blocks the write (flywheel:
raw-write, no bot-side curation). The blocking + [강제 기록] override design
this script originally checked was retired in favour of advisory gates.
"""
from __future__ import annotations

import os
import sys

# Korean Windows consoles default to cp949 which can't encode em-dash, emoji,
# or some CJK extensions. Force stdout/stderr to UTF-8 (mirrors app.py:20-22).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# Project-root must be on sys.path BEFORE importing local packages — script-mode
# invocation (python scripts/verify_phase_c.py) doesn't add it automatically.
# Mirrors the convention used by scripts/diag_g2b.py et al.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

# Defer service imports until after dotenv so module-level env reads see .env
from services import deep_research, dr_gates  # noqa: E402


def _progress_print(p) -> None:
    print(f"  [progress {p.round_num}/{p.total}] {p.status}")


def _print_result(label: str, result) -> None:
    print(f"\n--- {label} ---")
    print(f"  synthesis: {len(result.synthesis)} chars")
    print(f"  sources:   {len(result.sources)} hits")
    print(f"  gates:")
    for g in result.gates:
        err = f" error={g.error!r}" if g.error else ""
        print(f"    - {g.name}: passed={g.passed} failures={g.failures}{err}")
    if result.kms_page is not None:
        url = getattr(result.kms_page, "url", "(no url attr)")
        print(f"  kms_page:  {url}")
    else:
        print(f"  kms_page:  None (blocked or write failed)")
    print(f"  partial:   {result.partial}")
    print(f"  error:     {result.error}")


def step_1_clean_sources():
    print("\n" + "=" * 70)
    print("Step 1 — Clean-sources path (live Anthropic + Notion)")
    print("=" * 70)
    print("Query: 'BEMS 시장 동향 2026년 한국'")
    result = deep_research.deep_research(
        query="BEMS 시장 동향 2026년 한국",
        ctx={"user_id": "phase_c_verification"},
        progress_callback=_progress_print,
        tier="normal",
    )
    _print_result("Step 1 result", result)
    assert result.kms_page is not None, "Step 1: expected KMS write to succeed"
    assert not result.partial or result.error is None or "gate_block" not in (result.error or ""), \
        "Step 1: expected no gate-block on a clean query"
    print("  ✓ Step 1 PASS — KMS page created")
    return result


def step_2_gate_block_and_override():
    print("\n" + "=" * 70)
    print("Step 2 — Gate-block + override path (programmatic)")
    print("=" * 70)
    print("Verifying citation_check fails on unsourced (출처: ...) tokens:")

    crafted_findings = "EMS 시장이 성장 중 (출처: ghost.invalid)."
    sources = [{"url": "https://example.com/different", "title": "T"}]

    cite = dr_gates.citation_check(findings=crafted_findings, sources=sources)
    print(f"  citation_check: passed={cite.passed} failures={cite.failures} error={cite.error}")
    assert cite.passed is False, "Step 2a: expected citation_check to fail on unsourced domain"
    assert "ghost.invalid" in cite.failures, "Step 2a: expected ghost.invalid in failures"
    print("  ✓ Step 2a PASS — gate correctly fails on unsourced citation")

    print("\n  ✓ Step 2b — verifying advisory-gate unit tests are green:")
    import subprocess
    py = sys.executable
    result = subprocess.run(
        [py, "-m", "pytest", "-v",
         "tests/services/test_deep_research.py::test_evidence_gate_failure_still_writes_kms_advisory",
         "tests/services/test_deep_research.py::test_gate_infra_error_does_NOT_block_kms_write"],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    print(result.stdout[-600:] if result.stdout else "(no stdout)")
    assert result.returncode == 0, "Step 2b: advisory-gate unit tests failed"
    print("  ✓ Step 2 PASS — advisory gate path verified (gate failure still writes KMS)")


def step_3_forced_infra_failure(reference_result):
    print("\n" + "=" * 70)
    print("Step 3 — KIMBISEO_DR_GATE_FORCE_ERROR=citation (live)")
    print("=" * 70)
    os.environ["KIMBISEO_DR_GATE_FORCE_ERROR"] = "citation"
    try:
        result = deep_research.deep_research(
            query="REMS 재생에너지 관리 시스템 동향",
            ctx={"user_id": "phase_c_verification"},
            progress_callback=_progress_print,
            tier="normal",
        )
        _print_result("Step 3 result", result)
        cite_gate = next((g for g in result.gates if g.name == "citation"), None)
        assert cite_gate is not None, "Step 3: citation gate result missing"
        assert cite_gate.passed is True, \
            f"Step 3: advisory contract — citation_check should report passed=True even when forced; got {cite_gate}"
        assert cite_gate.error is not None and "force_error" in cite_gate.error.lower(), \
            f"Step 3: expected force_error annotation in cite_gate.error; got {cite_gate.error}"
        assert result.kms_page is not None, \
            "Step 3: KMS write must still happen — advisory infra failure must NOT block"
        print("  ✓ Step 3 PASS — gate reports infra error AND KMS write still happens")
        return result
    finally:
        del os.environ["KIMBISEO_DR_GATE_FORCE_ERROR"]


def step_4_structural_parity(step1, step3):
    print("\n" + "=" * 70)
    print("Step 4 — Structural parity (pre-refactor shape preserved)")
    print("=" * 70)
    print("Verifying both KMS pages have:")
    print("  - same overall result shape (synthesis non-empty, gates list, kms_page object)")
    print("  - Source=Slack invariant (covered by tests/integration/test_flywheel_e2e.py)")

    for label, r in [("Step 1", step1), ("Step 3", step3)]:
        assert r.synthesis, f"{label}: synthesis empty"
        assert isinstance(r.gates, list) and len(r.gates) == 2, f"{label}: expected 2 gate results"
        assert r.kms_page is not None, f"{label}: kms_page missing"
        print(f"  ✓ {label}: synthesis={len(r.synthesis)}c, gates=2, kms_page={getattr(r.kms_page, 'url', '?')}")

    import subprocess
    py = sys.executable
    result = subprocess.run(
        [py, "-m", "pytest", "-v",
         "tests/integration/test_flywheel_e2e.py::test_phase_c_regression_kms_page_source_field_is_slack"],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    print(result.stdout[-300:] if result.stdout else "")
    assert result.returncode == 0, "Step 4: Source=Slack invariant test failed"
    print("  ✓ Step 4 PASS — Source=Slack invariant holds, both result shapes match")


def main():
    if "--confirm-live" not in sys.argv:
        print(__doc__)
        print("REFUSING — pass --confirm-live to actually run live verification.")
        sys.exit(2)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ABORT: ANTHROPIC_API_KEY missing from environment / .env")
        sys.exit(3)
    if not os.environ.get("KIMBISEO_KMS_DB_ID"):
        print("ABORT: KIMBISEO_KMS_DB_ID missing from environment / .env")
        sys.exit(3)

    print("Running Phase C verification — live services. This will create real KMS pages.")
    step1 = step_1_clean_sources()
    step_2_gate_block_and_override()
    step3 = step_3_forced_infra_failure(step1)
    step_4_structural_parity(step1, step3)

    print("\n" + "=" * 70)
    print("ALL FOUR STEPS PASSED — Phase C verification complete.")
    print("=" * 70)
    print("\nNext: tag the head commit")
    print('  git tag -a phase-c-w7-refactor -m "W7 deep_research L0-L4 refactor complete"')
    print("\nKMS pages created (delete from Notion if you don't want them):")
    print(f"  - Step 1: {getattr(step1.kms_page, 'url', '?')}")
    print(f"  - Step 3: {getattr(step3.kms_page, 'url', '?')}")


if __name__ == "__main__":
    main()
