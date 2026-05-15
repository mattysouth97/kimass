"""Tests for prompts.agents.design_agent — profile structure and content."""

import pytest

from prompts.agents.design_agent import DESIGN_AGENT_PROFILE

_TOOL_NAMES = {t["name"] for t in DESIGN_AGENT_PROFILE["tools"]}
_SYSTEM = DESIGN_AGENT_PROFILE["system_prompt"]

_EXPECTED_FIGMA_TOOLS = {
    "figma_get_file",
    "figma_get_nodes",
    "figma_get_image_urls",
    "figma_get_team_components",
    "figma_post_comment",
}


def test_design_agent_has_figma_tools():
    assert _EXPECTED_FIGMA_TOOLS.issubset(_TOOL_NAMES), (
        f"Missing figma tools: {_EXPECTED_FIGMA_TOOLS - _TOOL_NAMES}"
    )


def test_design_agent_keeps_ask_user_question():
    assert "ask_user_question" in _TOOL_NAMES


def test_design_agent_system_prompt_mentions_figma():
    assert "Figma" in _SYSTEM
    assert "디자인" in _SYSTEM


def test_design_agent_system_prompt_clarifies_creation_path():
    """Prompt must direct CREATE requests to delegate_to_claude_code
    (the Option-D path that replaced the broken MCP-token approach), and
    must document the fallback when delegation is disabled.
    """
    assert "delegate_to_claude_code" in _SYSTEM, (
        "System prompt should route CREATE/EDIT requests to delegate_to_claude_code"
    )
    assert "KIMBISEO_ENABLE_CC_DELEGATE" in _SYSTEM, (
        "System prompt should document the disabled-delegation fallback flag"
    )


def test_design_agent_has_delegate_tool():
    assert "delegate_to_claude_code" in _TOOL_NAMES
