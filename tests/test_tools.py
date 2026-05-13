"""Smoke checks for the tool schema declarations."""

from prompts.tools import NOTION_TOOLS


def test_expected_tools_declared():
    names = {t["name"] for t in NOTION_TOOLS}
    assert names == {
        "notion_search",
        "notion_read_page",
        "notion_create_page",
        "notion_append_blocks",
        "g2b_search_bids",
        "notion_query_database",
        "notion_update_page_properties",
        "ask_user_question",
    }
    # Names must be unique — a duplicate would silently shadow in _TOOL_DISPATCH.
    assert len(names) == len(NOTION_TOOLS)


def test_every_tool_has_required_anthropic_fields():
    for tool in NOTION_TOOLS:
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert tool["input_schema"]["type"] == "object"
        assert "properties" in tool["input_schema"]
