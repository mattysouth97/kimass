"""Tests for the KMS-aware system prompt rules."""

import importlib


def test_web_first_rule_present_by_default(monkeypatch):
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    # Default is web-first
    prompt = sk.SYSTEM_PROMPT_KR
    # Look for explicit web-first language
    assert "web_search" in prompt or "deep_research" in prompt
    assert "우선" in prompt or "먼저" in prompt
    # Should mention KMS_PRIMARY env flag for the future flip
    assert "KIMBISEO_KMS_PRIMARY" in prompt


def test_no_pre_synthesis_rule_present():
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    # The rule must mention NOT summarizing before KMS writes
    assert "요약하지" in prompt or "synthesize" in prompt.lower() or "raw" in prompt.lower() or "PageReviser" in prompt or "KMSLinter" in prompt


def test_block_kit_decision_rule_present():
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    assert "Block Kit" in prompt or "blocks" in prompt
    assert "mrkdwn" in prompt
    # Structure vs conversational decision
    assert ("구조화" in prompt) or ("structured" in prompt.lower())


def test_kms_first_when_primary_flag_set(monkeypatch):
    """When KIMBISEO_KMS_PRIMARY=1, system prompt should instruct KMS-first."""
    monkeypatch.setenv("KIMBISEO_KMS_PRIMARY", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    # When primary is on, instruct kms_query/kms_find_page first
    assert "kms_query" in prompt or "kms_find_page" in prompt
    # Cleanup
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY")
    importlib.reload(sk)


def test_rfp_section_absent_when_env_unset(monkeypatch):
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    assert "compose_hwpx_draft" not in sk.SYSTEM_PROMPT_KR


def test_rfp_section_present_when_env_set(monkeypatch):
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    assert "compose_hwpx_draft" in sk.SYSTEM_PROMPT_KR
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE")
    importlib.reload(sk)


def test_deep_research_tier_routing_guidance_present(monkeypatch):
    """_KMS_RULES_SECTION must teach Claude when to pick tier='deep' vs 'normal'."""
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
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


def test_system_prompt_does_not_mention_cut_tools_default(monkeypatch):
    """Default-mode prompt must not teach Claude to call removed tools."""
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in default-mode system prompt"


def test_system_prompt_does_not_mention_cut_tools_rfp_mode(monkeypatch):
    """RFP-mode prompt (which includes the 9-step pipeline + writer methodology) must also be clean."""
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in RFP-mode system prompt"
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE")
    importlib.reload(sk)


def test_system_prompt_does_not_mention_cut_tools_writer_mode(monkeypatch):
    """Writer-mode prompt also includes section-tool tables; must be clean."""
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_KMS_PRIMARY", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    prompt = sk.SYSTEM_PROMPT_KR
    for cut in _CUT_TOOLS:
        assert cut not in prompt, f"Cut tool '{cut}' still referenced in writer-mode system prompt"
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE")
    importlib.reload(sk)
