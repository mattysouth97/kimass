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
