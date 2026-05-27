"""frame.py must reproduce the legacy frame constants byte-for-byte."""
from __future__ import annotations

from pathlib import Path

from prompts.capabilities import frame

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def _golden(name: str) -> str:
    return (_DIR / f"section_{name}.txt").read_text(encoding="utf-8")


def test_header_matches_legacy():
    assert frame.HEADER == _golden("header")


def test_slack_formatting_matches_legacy():
    assert frame.SLACK_FORMATTING == _golden("slack_formatting")


def test_block_kit_matches_legacy():
    assert frame.BLOCK_KIT == _golden("block_kit")


def test_footer_matches_legacy():
    assert frame.FOOTER == _golden("footer")
