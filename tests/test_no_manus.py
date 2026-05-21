"""Manus was retired (capability-registry spec, decision 3)."""
from __future__ import annotations

import subprocess

# These files contain "manus" only as string literals inside negative assertions
# (e.g. assert "delegate_to_manus" not in names) — they are guard tests, not
# Manus implementations, so they are excluded from the source-scan.
_GUARD_TEST_FILES = {
    "tests/test_no_manus.py",
    "tests/services/test_cut_tools_gone.py",
    "tests/test_system_prompt.py",
    "tests/integration/test_flywheel_e2e.py",
}


def test_no_manus_references_in_source():
    result = subprocess.run(
        ["git", "grep", "-il", "manus", "--", "*.py"],
        capture_output=True, text=True,
    )
    hits = [
        ln for ln in result.stdout.splitlines()
        if ln and ln not in _GUARD_TEST_FILES
    ]
    assert hits == [], f"Manus references remain: {hits}"
