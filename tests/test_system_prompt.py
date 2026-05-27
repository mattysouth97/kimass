"""Tests for the KMS-aware system prompt rules.

After the capability migration (2026-05-21) the system prompt is composed by
prompts.capabilities.registry.build_system_prompt(...). These tests build the
prompt directly from a Config rather than the deleted prompts.system_kr shim.
"""

from config import Config
from prompts.capabilities import registry


def _prompt_for(proposal_mode: str = "off", kms_primary: bool = False) -> str:
    """Build the system prompt for the given config."""
    cfg = Config(proposal_mode=proposal_mode, kms_primary=kms_primary)
    return registry.build_system_prompt(registry.active_capabilities(cfg))


def test_web_first_rule_present_by_default():
    prompt = _prompt_for()
    # Default is web-first
    assert "web_search" in prompt or "deep_research" in prompt
    assert "우선" in prompt or "먼저" in prompt
    # Should mention KMS_PRIMARY env flag for the future flip
    assert "KIMBISEO_KMS_PRIMARY" in prompt


def test_no_pre_synthesis_rule_present():
    prompt = _prompt_for()
    # The rule must mention NOT summarizing before KMS writes
    assert "요약하지" in prompt or "synthesize" in prompt.lower() or "raw" in prompt.lower() or "PageReviser" in prompt or "KMSLinter" in prompt


def test_block_kit_decision_rule_present():
    prompt = _prompt_for()
    assert "Block Kit" in prompt or "blocks" in prompt
    assert "mrkdwn" in prompt
    # Structure vs conversational decision
    assert ("구조화" in prompt) or ("structured" in prompt.lower())


def test_kms_first_when_primary_flag_set():
    """When kms_primary is set, system prompt should instruct KMS-first."""
    prompt = _prompt_for(kms_primary=True)
    # When primary is on, instruct kms_query/kms_find_page first
    assert "kms_query" in prompt or "kms_find_page" in prompt


def test_rfp_section_absent_when_mode_off():
    assert "compose_hwpx_draft" not in _prompt_for("off")


def test_rfp_section_present_when_mode_autonomous():
    assert "compose_hwpx_draft" in _prompt_for("autonomous")


def test_deep_research_tier_routing_guidance_present():
    """The KMS rules section must teach Claude when to pick tier='deep' vs 'normal'."""
    prompt = _prompt_for()
    # Tier names must be mentioned explicitly
    assert "tier='deep'" in prompt or "tier=\"deep\"" in prompt
    assert "tier='normal'" in prompt or "tier=\"normal\"" in prompt
    # Deep tier trigger keyword (spec §3.2)
    assert "깊이 조사" in prompt or "심층" in prompt or "/김비서 research" in prompt


# Identifiers cut from the runtime — tool names (commits 0bd02e8, 1e16b4c) and
# agent-profile names (commit c860cc8). If any reappears in the system prompt,
# Claude will hallucinate tool calls or reference dead routing profiles.
_CUT_TOOLS = (
    "delegate_to_manus",
    "delegate_to_claude_code",
    "slack_search_history",
    "notion_archive_page",
    "planning_agent",
    "design_agent",
    "competitor_agent",
)


def test_system_prompt_does_not_mention_cut_tools_default():
    """Default-mode prompt must not teach Claude to call removed tools."""
    prompt = _prompt_for("off")
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in default-mode system prompt"


def test_system_prompt_does_not_mention_cut_tools_rfp_mode():
    """RFP-mode prompt (which includes the 9-step pipeline + writer methodology) must also be clean."""
    prompt = _prompt_for("autonomous")
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in RFP-mode system prompt"


def test_system_prompt_does_not_mention_cut_tools_writer_mode():
    """Writer-mode prompt also includes section-tool tables; must be clean."""
    prompt = _prompt_for("interactive")
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in writer-mode system prompt"
