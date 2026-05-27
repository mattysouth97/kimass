"""g2b capability — section + g2b_search_bids tool + dispatch."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import g2b as g2b_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_g2b_section_matches_legacy_golden():
    cap = g2b_cap.get_capability(Config())
    assert cap.prompt_section == (_DIR / "section_g2b.txt").read_text(encoding="utf-8")


def test_g2b_declares_search_bids_with_legacy_schema():
    cap = g2b_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    assert [t["name"] for t in cap.tools] == ["g2b_search_bids"]
    assert cap.tools[0] == legacy["g2b_search_bids"]


def test_g2b_dispatch_has_handler():
    cap = g2b_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {"g2b_search_bids"}
