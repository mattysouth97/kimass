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
    assert "ask_user_question" in tool_names
    assert "figma_get_file" in tool_names
    assert "figma_post_comment" in tool_names


def test_competitor_profile_shape():
    from prompts.agents.competitor_agent import COMPETITOR_AGENT_PROFILE
    assert COMPETITOR_AGENT_PROFILE["name"] == "competitor"
    assert isinstance(COMPETITOR_AGENT_PROFILE["system_prompt"], str)
    assert "경쟁사" in COMPETITOR_AGENT_PROFILE["system_prompt"]
    assert isinstance(COMPETITOR_AGENT_PROFILE["tools"], list)
    tool_names = {t["name"] for t in COMPETITOR_AGENT_PROFILE["tools"]}
    # research toolset — reused verbatim from NOTION_TOOLS
    assert "web_search" in tool_names
    assert "web_fetch" in tool_names
    assert "g2b_search_bids" in tool_names
    assert "notion_search" in tool_names
    assert "delegate_to_manus" in tool_names
    assert "ask_user_question" in tool_names
    # competitor agent is research-only — no design or drafting tools
    assert "figma_get_file" not in tool_names
    assert "compose_hwpx_draft" not in tool_names
    assert "upload_pdf_to_thread" not in tool_names
