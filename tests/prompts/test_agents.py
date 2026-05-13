"""Tests for the per-agent profile modules under prompts/agents/."""


def test_planning_profile_shape():
    from prompts.agents.planning_agent import PLANNING_AGENT_PROFILE
    assert PLANNING_AGENT_PROFILE["name"] == "planning"
    assert isinstance(PLANNING_AGENT_PROFILE["system_prompt"], str)
    assert len(PLANNING_AGENT_PROFILE["system_prompt"]) > 100
    assert isinstance(PLANNING_AGENT_PROFILE["tools"], list)
    assert len(PLANNING_AGENT_PROFILE["tools"]) >= 8
    tool_names = {t["name"] for t in PLANNING_AGENT_PROFILE["tools"]}
    assert "notion_search" in tool_names
    assert "g2b_search_bids" in tool_names
    assert "ask_user_question" in tool_names


def test_design_profile_shape():
    from prompts.agents.design_agent import DESIGN_AGENT_PROFILE
    assert DESIGN_AGENT_PROFILE["name"] == "design"
    assert isinstance(DESIGN_AGENT_PROFILE["system_prompt"], str)
    assert "디자인" in DESIGN_AGENT_PROFILE["system_prompt"]
    assert "Figma" in DESIGN_AGENT_PROFILE["system_prompt"]
    tool_names = {t["name"] for t in DESIGN_AGENT_PROFILE["tools"]}
    assert tool_names == {"ask_user_question", "web_search", "web_fetch"}
