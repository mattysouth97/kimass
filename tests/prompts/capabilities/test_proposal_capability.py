"""proposal capability — mode-gated section + 5 RFP tools + intake-cache dispatch."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import Config
from prompts.capabilities import proposal as proposal_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_proposal_off_returns_none():
    assert proposal_cap.get_capability(Config(proposal_mode="off")) is None


def test_proposal_autonomous_section_appears_in_legacy_prompt():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    assert cap is not None
    golden = (_DIR / "system_prompt_autonomous.txt").read_text(encoding="utf-8")
    assert cap.prompt_section and cap.prompt_section in golden


def test_proposal_interactive_section_appears_in_legacy_prompt():
    cap = proposal_cap.get_capability(Config(proposal_mode="interactive"))
    golden = (_DIR / "system_prompt_interactive.txt").read_text(encoding="utf-8")
    assert cap.prompt_section and cap.prompt_section in golden


def test_proposal_declares_five_rfp_tools_with_legacy_schemas():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_autonomous.json").read_text(encoding="utf-8"))}
    expected = ["extract_rfp", "compose_hwpx_draft", "upload_hwpx_to_thread",
                "upload_docx_to_thread", "upload_pdf_to_thread"]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_proposal_dispatch_wires_uploads_with_channel():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    ctx = RunContext(thread_ts="t", channel_id="C1", slack_client=object(), budget=RunBudget())
    dispatch = cap.dispatch_factory(ctx)
    assert {t["name"] for t in cap.tools} <= set(dispatch)
    # With a channel, the upload handlers must be the REAL lambdas, not
    # _raising_stubs. The real lambda reads inp["pdf_path"] → KeyError on an
    # empty dict; a stub would raise RuntimeError. This distinguishes them
    # without hitting Slack.
    with pytest.raises(KeyError):
        dispatch["upload_pdf_to_thread"]({})


def test_proposal_dispatch_stubs_uploads_without_channel():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    dispatch = cap.dispatch_factory(ctx)
    assert "upload_pdf_to_thread" in dispatch
    with pytest.raises(RuntimeError, match="channel_id"):
        dispatch["upload_pdf_to_thread"]({"pdf_path": "x"})
