"""core capability — the always-on ask_user_question tool."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import core

_TOOLS = Path(__file__).resolve().parents[2] / "fixtures" / "legacy" / "tools_off.json"


def test_core_declares_ask_user_question_with_legacy_schema():
    cap = core.get_capability(Config())
    assert cap is not None
    names = [t["name"] for t in cap.tools]
    assert names == [core.ASK_USER_TOOL] == ["ask_user_question"]
    legacy = {t["name"]: t for t in json.loads(_TOOLS.read_text(encoding="utf-8"))}
    assert cap.tools[0] == legacy["ask_user_question"]


def test_core_has_no_prompt_section_and_no_handlers():
    cap = core.get_capability(Config())
    assert cap.prompt_section == ""
    assert cap.dispatch_factory(None) == {}
