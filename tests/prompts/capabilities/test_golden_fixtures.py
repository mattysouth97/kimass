"""Guards that the legacy golden fixtures exist and are non-empty.

The golden fixtures under tests/fixtures/legacy/ are permanent committed
baselines. If one is missing or empty, restore it from git history.
"""
from __future__ import annotations

from pathlib import Path

import pytest

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"

_EXPECTED = [
    "system_prompt_off.txt", "system_prompt_autonomous.txt",
    "system_prompt_interactive.txt",
    "tools_off.json", "tools_autonomous.json", "tools_interactive.json",
    "section_header.txt", "section_slack_formatting.txt",
    "section_block_kit.txt", "section_footer.txt",
    "section_notion.txt", "section_g2b.txt", "section_kms_rules.txt",
    "section_kms_rules_primary.txt",
]


@pytest.mark.parametrize("name", _EXPECTED)
def test_golden_fixture_exists_and_non_empty(name):
    path = _DIR / name
    assert path.exists(), f"missing golden fixture {name}"
    assert path.read_text(encoding="utf-8").strip(), f"empty golden fixture {name}"
