"""figma capability — dispatch-only (no schemas yet; design agent is a follow-on)."""
from __future__ import annotations

from config import Config
from prompts.capabilities import figma as figma_cap
from services.run_budget import RunBudget
from services.run_context import RunContext


def test_figma_declares_no_tools_and_no_prompt_section():
    cap = figma_cap.get_capability(Config())
    assert cap is not None
    assert cap.tools == []
    assert cap.prompt_section == ""


def test_figma_dispatch_has_five_handlers():
    cap = figma_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {
        "figma_get_file", "figma_get_nodes", "figma_get_image_urls",
        "figma_get_team_components", "figma_post_comment",
    }
