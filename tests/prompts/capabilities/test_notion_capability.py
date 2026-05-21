"""notion capability — section + 7 tools + dispatch handlers."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import notion as notion_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def _ctx():
    return RunContext(thread_ts="t", channel_id="C1", slack_client=object(),
                      budget=RunBudget())


def test_notion_section_matches_legacy_golden():
    cap = notion_cap.get_capability(Config())
    assert cap.prompt_section == (_DIR / "section_notion.txt").read_text(encoding="utf-8")


def test_notion_declares_seven_tools_with_legacy_schemas():
    cap = notion_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    expected = [
        "notion_search", "notion_read_page", "notion_create_page",
        "notion_append_blocks", "notion_query_database",
        "notion_update_page_properties", "notion_query_projects",
    ]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_notion_dispatch_has_a_handler_per_tool():
    cap = notion_cap.get_capability(Config())
    dispatch = cap.dispatch_factory(_ctx())
    assert set(dispatch) == {t["name"] for t in cap.tools}
