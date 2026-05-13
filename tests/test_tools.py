"""Smoke checks for the tool schema declarations."""

import importlib
import os

import pytest

import prompts.tools
import prompts.system_kr

_LEGACY_NAMES = {
    "notion_search",
    "notion_read_page",
    "notion_create_page",
    "notion_append_blocks",
    "g2b_search_bids",
    "notion_query_database",
    "notion_update_page_properties",
    "ask_user_question",
}

_RFP_NAMES = {
    "extract_rfp",
    "compose_hwpx_draft",
    "upload_hwpx_to_thread",
    "web_search",
    "slack_search_history",
}

_ALL_NAMES = _LEGACY_NAMES | _RFP_NAMES


def test_expected_tools_declared_legacy_mode(monkeypatch):
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.tools)
    names = {t["name"] for t in prompts.tools.NOTION_TOOLS}
    assert names == _LEGACY_NAMES
    assert len(names) == len(prompts.tools.NOTION_TOOLS)
    # Teardown: reload without the env var so state is clean
    importlib.reload(prompts.tools)


def test_expected_tools_declared_rfp_mode(monkeypatch):
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    importlib.reload(prompts.tools)
    names = {t["name"] for t in prompts.tools.NOTION_TOOLS}
    assert names == _ALL_NAMES
    assert len(names) == len(prompts.tools.NOTION_TOOLS)
    assert len(prompts.tools.NOTION_TOOLS) == 13
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.tools)


def test_every_tool_has_required_anthropic_fields(monkeypatch):
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    importlib.reload(prompts.tools)
    for tool in prompts.tools.NOTION_TOOLS:
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert tool["input_schema"]["type"] == "object"
        assert "properties" in tool["input_schema"]
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.tools)


def test_system_prompt_has_rfp_section(monkeypatch):
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    importlib.reload(prompts.system_kr)
    assert "## RFP→HWPX 워크플로우" in prompts.system_kr.SYSTEM_PROMPT_KR
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.system_kr)


def test_system_prompt_omits_rfp_section_in_legacy_mode(monkeypatch):
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.system_kr)
    assert "## RFP→HWPX 워크플로우" not in prompts.system_kr.SYSTEM_PROMPT_KR
    # Teardown
    importlib.reload(prompts.system_kr)
