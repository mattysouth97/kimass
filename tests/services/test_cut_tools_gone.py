"""Verifies Phase 1 cut tools are no longer registered."""

import importlib


def test_manus_module_deleted():
    try:
        importlib.import_module("services.manus")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.manus should be deleted in Phase 1")


def test_claude_code_delegate_module_deleted():
    try:
        importlib.import_module("services.claude_code_delegate")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.claude_code_delegate should be deleted in Phase 1")


def test_slack_history_module_deleted():
    try:
        importlib.import_module("services.slack_history")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.slack_history should be deleted in Phase 1")


def test_cut_tools_not_in_inventory():
    from config import Config
    from prompts.capabilities import registry
    tools = registry.build_tools(registry.active_capabilities(Config()))
    tool_names = {t["name"] for t in tools}
    assert "delegate_to_manus" not in tool_names
    assert "delegate_to_claude_code" not in tool_names
    assert "slack_search_history" not in tool_names


def test_notion_archive_not_in_inventory():
    from config import Config
    from prompts.capabilities import registry
    tools = registry.build_tools(registry.active_capabilities(Config()))
    tool_names = {t["name"] for t in tools}
    assert "notion_archive_page" not in tool_names
