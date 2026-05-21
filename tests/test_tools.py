"""Smoke checks for the tool schema declarations.

After the capability migration (2026-05-21) the agent tool list is composed
by prompts.capabilities.registry.build_tools(...). These tests build the tool
list directly from a Config rather than the deleted prompts.tools shim.
"""

import inspect

from config import Config
from prompts.capabilities import registry


def _tools_for(mode: str) -> list[dict]:
    """Build the agent tool list for the given proposal mode."""
    return registry.build_tools(registry.active_capabilities(Config(proposal_mode=mode)))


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


def test_expected_tools_declared_legacy_mode():
    tools = _tools_for("off")
    names = {t["name"] for t in tools}
    assert names == _LEGACY_NAMES
    assert len(names) == len(tools)


def test_expected_tools_declared_rfp_mode():
    tools = _tools_for("autonomous")
    names = {t["name"] for t in tools}
    assert names == _ALL_NAMES
    assert len(names) == len(tools)
    assert len(tools) == 21


def test_every_tool_has_required_anthropic_fields():
    for tool in _tools_for("autonomous"):
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert tool["input_schema"]["type"] == "object"
        assert "properties" in tool["input_schema"]


def test_system_prompt_has_rfp_section():
    prompt = registry.build_system_prompt(
        registry.active_capabilities(Config(proposal_mode="autonomous"))
    )
    assert "## RFP→HWPX 워크플로우" in prompt


def test_system_prompt_omits_rfp_section_in_legacy_mode():
    prompt = registry.build_system_prompt(
        registry.active_capabilities(Config(proposal_mode="off"))
    )
    assert "## RFP→HWPX 워크플로우" not in prompt


def test_extract_rfp_schema_matches_function_signature():
    """Schema 'required' fields must be valid kwargs for extract_rfp."""
    from services.rfp_extract import extract_rfp
    sig = inspect.signature(extract_rfp)
    for tool in _tools_for("autonomous"):
        if tool["name"] == "extract_rfp":
            for required in tool["input_schema"].get("required", []):
                assert required in sig.parameters, (
                    f"schema requires '{required}' but extract_rfp has {list(sig.parameters)}"
                )


def test_writer_mode_registers_4_rfp_tools():
    """Writer mode registers 5 RFP-specific tools (slack_search_history removed in Phase 1)."""
    names = {t["name"] for t in _tools_for("interactive")}
    assert len(names) == 21
    assert "compose_hwpx_draft" in names
    assert "extract_rfp" in names
    assert "upload_hwpx_to_thread" in names
    assert "upload_pdf_to_thread" in names
    assert "web_search" in names
    assert "slack_search_history" not in names


def test_writer_mode_system_prompt_has_writer_section():
    """Writer mode includes the Korean RFP Writer section, NOT the autonomous one."""
    sp = registry.build_system_prompt(
        registry.active_capabilities(Config(proposal_mode="interactive"))
    )
    assert "Korean RFP Writer 워크플로우" in sp
    assert "디스커버리 인터뷰" in sp
    assert "구조 확정" in sp
    # The autonomous RFP→HWPX section must NOT be present in writer mode
    assert "RFP→HWPX 워크플로우" not in sp


def test_autonomous_mode_system_prompt_still_works():
    """Regression: autonomous mode still gets its existing section."""
    sp = registry.build_system_prompt(
        registry.active_capabilities(Config(proposal_mode="autonomous"))
    )
    assert "RFP→HWPX 워크플로우" in sp
    assert "Korean RFP Writer 워크플로우" not in sp
    # Change D: trimmed clarifying questions phrasing
    assert "최대 2개" in sp, "trimmed-questions phrasing missing from autonomous mode prompt"
    assert "2~3개" not in sp, "old 2~3개 questions phrasing must not appear in autonomous mode prompt"


def test_deep_research_schema_matches_function_signature():
    from services.deep_research import deep_research

    schema = next(t for t in _tools_for("off") if t["name"] == "deep_research")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(deep_research).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_record_slack_thread_schema_matches_function_signature():
    from services.notion_kb import kms_record_slack_thread

    schema = next(t for t in _tools_for("off") if t["name"] == "kms_record_slack_thread")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_record_slack_thread).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_record_research_session_schema_matches_function_signature():
    from services.notion_kb import kms_record_research_session

    schema = next(t for t in _tools_for("off") if t["name"] == "kms_record_research_session")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_record_research_session).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_query_schema_matches_function_signature():
    from services.notion_kb import kms_query

    schema = next(t for t in _tools_for("off") if t["name"] == "kms_query")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_query).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kms_find_page_schema_matches_function_signature():
    from services.notion_kb import kms_find_page

    schema = next(t for t in _tools_for("off") if t["name"] == "kms_find_page")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(kms_find_page).parameters.keys())
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_new_kms_tools_in_inventory():
    """Sanity-check: the five new KMS tools are registered alongside legacy tools."""
    tool_names = {t["name"] for t in _tools_for("off")}
    expected = {"deep_research", "kms_record_slack_thread",
                "kms_record_research_session", "kms_query", "kms_find_page"}
    assert expected.issubset(tool_names), f"missing: {expected - tool_names}"
