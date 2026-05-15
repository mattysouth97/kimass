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
    "notion_query_projects",
    "web_search",
    "web_fetch",
    "ask_user_question",
    # KMS tools (Phase 1 always-on)
    "deep_research",
    "kms_record_slack_thread",
    "kms_record_research_session",
    "kms_query",
    "kms_find_page",
}

_RFP_NAMES = {
    "extract_rfp",
    "compose_hwpx_draft",
    "upload_hwpx_to_thread",
    "upload_docx_to_thread",
    "upload_pdf_to_thread",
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
    assert len(prompts.tools.NOTION_TOOLS) == 21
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


def test_extract_rfp_schema_matches_function_signature(monkeypatch):
    """Schema 'required' fields must be valid kwargs for extract_rfp."""
    import inspect
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    importlib.reload(prompts.tools)
    from services.rfp_extract import extract_rfp
    sig = inspect.signature(extract_rfp)
    for tool in prompts.tools.NOTION_TOOLS:
        if tool["name"] == "extract_rfp":
            for required in tool["input_schema"].get("required", []):
                assert required in sig.parameters, (
                    f"schema requires '{required}' but extract_rfp has {list(sig.parameters)}"
                )
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.tools)


def test_writer_mode_registers_4_rfp_tools(monkeypatch):
    """Writer mode registers 5 RFP-specific tools (slack_search_history removed in Phase 1)."""
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    importlib.reload(prompts.tools)
    names = {t["name"] for t in prompts.tools.NOTION_TOOLS}
    assert len(names) == 21
    assert "compose_hwpx_draft" in names
    assert "extract_rfp" in names
    assert "upload_hwpx_to_thread" in names
    assert "upload_pdf_to_thread" in names
    assert "web_search" in names
    assert "slack_search_history" not in names
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    importlib.reload(prompts.tools)


def test_writer_mode_system_prompt_has_writer_section(monkeypatch):
    """Writer mode includes the Korean RFP Writer section, NOT the autonomous one."""
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    importlib.reload(prompts.system_kr)
    sp = prompts.system_kr.SYSTEM_PROMPT_KR
    assert "Korean RFP Writer 워크플로우" in sp
    assert "디스커버리 인터뷰" in sp
    assert "구조 확정" in sp
    # The autonomous RFP→HWPX section must NOT be present in writer mode
    assert "RFP→HWPX 워크플로우" not in sp
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    importlib.reload(prompts.system_kr)


def test_both_modes_simultaneously_raises_mutex_error(monkeypatch):
    """Setting both flags at import time raises a clear RuntimeError."""
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    import prompts.tools
    with pytest.raises(RuntimeError, match="동시에 활성화할 수 없습니다"):
        importlib.reload(prompts.tools)
    # Teardown: restore clean state
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    importlib.reload(prompts.tools)


def test_autonomous_mode_system_prompt_still_works(monkeypatch):
    """Regression: autonomous mode still gets its existing section."""
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    importlib.reload(prompts.system_kr)
    sp = prompts.system_kr.SYSTEM_PROMPT_KR
    assert "RFP→HWPX 워크플로우" in sp
    assert "Korean RFP Writer 워크플로우" not in sp
    # Change D: trimmed clarifying questions phrasing
    assert "최대 2개" in sp, "trimmed-questions phrasing missing from autonomous mode prompt"
    assert "2~3개" not in sp, "old 2~3개 questions phrasing must not appear in autonomous mode prompt"
    # Teardown
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    importlib.reload(prompts.system_kr)


def test_deep_research_schema_matches_function_signature():
    import inspect
    from services.deep_research import deep_research
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "deep_research")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(deep_research).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_record_slack_thread_schema_matches_function_signature():
    import inspect
    from services.notion_kb import kms_record_slack_thread
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kms_record_slack_thread")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_record_slack_thread).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_record_research_session_schema_matches_function_signature():
    import inspect
    from services.notion_kb import kms_record_research_session
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kms_record_research_session")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_record_research_session).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_query_schema_matches_function_signature():
    import inspect
    from services.notion_kb import kms_query
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kms_query")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_query).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_find_page_schema_matches_function_signature():
    import inspect
    from services.notion_kb import kms_find_page
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kms_find_page")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_find_page).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_new_kms_tools_in_inventory():
    """Sanity-check: the five new KMS tools are registered alongside legacy NOTION_TOOLS."""
    from prompts.tools import NOTION_TOOLS
    tool_names = {t["name"] for t in NOTION_TOOLS}
    expected = {"deep_research", "kms_record_slack_thread",
                "kms_record_research_session", "kms_query", "kms_find_page"}
    assert expected.issubset(tool_names), f"missing: {expected - tool_names}"
