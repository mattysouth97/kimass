"""research capability — web + KMS + deep_research; kms_primary branch."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import research as research_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_research_section_web_first_matches_legacy():
    cap = research_cap.get_capability(Config(kms_primary=False))
    assert cap.prompt_section == (_DIR / "section_kms_rules.txt").read_text(encoding="utf-8")


def test_research_section_kms_primary_matches_legacy():
    cap = research_cap.get_capability(Config(kms_primary=True))
    assert cap.prompt_section == (_DIR / "section_kms_rules_primary.txt").read_text(encoding="utf-8")


def test_research_declares_seven_tools_with_legacy_schemas():
    cap = research_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    expected = ["web_search", "web_fetch", "deep_research",
                "kms_record_slack_thread", "kms_record_research_session",
                "kms_query", "kms_find_page"]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_research_dispatch_has_a_handler_per_tool():
    cap = research_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id="C", slack_client=object(), budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {t["name"] for t in cap.tools}
