"""Tests for Figma MCP injection in services.agent.

Verifies that _call_anthropic() routes to beta.messages.create (with
mcp_servers) only when the Design profile is active AND FIGMA_MCP_TOKEN is
set, and falls back to messages.create in every other case.
"""

import pytest
from unittest.mock import MagicMock, patch

import services.agent as agent_mod
from services.thread_state import STORE, InMemoryThreadStateStore


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _text_block(text: str):
    b = MagicMock()
    b.type = "text"
    b.text = text
    return b


def _end_turn_response(text: str = "완료"):
    resp = MagicMock()
    resp.stop_reason = "end_turn"
    resp.content = [_text_block(text)]
    return resp


@pytest.fixture(autouse=True)
def _reset_store():
    if isinstance(STORE, InMemoryThreadStateStore):
        STORE._history.clear()
        STORE._files.clear()
    yield


# ---------------------------------------------------------------------------
# Test 1 — MCP disabled when token is unset
# ---------------------------------------------------------------------------

def test_mcp_disabled_when_token_unset(monkeypatch):
    monkeypatch.delenv("FIGMA_MCP_TOKEN", raising=False)
    monkeypatch.delenv("FIGMA_MCP_URL", raising=False)

    fake_create = MagicMock(return_value=_end_turn_response())
    fake_beta_create = MagicMock()

    monkeypatch.setattr(agent_mod._client.messages, "create", fake_create)
    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)

    agent_mod.run(user_text="Figma 시안 검토해줘", thread_ts="T-mcp1")

    fake_create.assert_called()
    fake_beta_create.assert_not_called()
    kwargs = fake_create.call_args.kwargs
    assert "mcp_servers" not in kwargs


# ---------------------------------------------------------------------------
# Test 2 — MCP enabled for Design profile when token is set
# ---------------------------------------------------------------------------

def test_mcp_enabled_when_design_profile_and_token_set(monkeypatch):
    monkeypatch.setenv("FIGMA_MCP_TOKEN", "test-figma-token")
    monkeypatch.delenv("FIGMA_MCP_URL", raising=False)

    fake_beta_create = MagicMock(return_value=_end_turn_response())
    fake_create = MagicMock()

    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)
    monkeypatch.setattr(agent_mod._client.messages, "create", fake_create)

    # "Figma 시안 검토" routes to the design profile via _classify_agent
    agent_mod.run(user_text="Figma 시안 검토해줘", thread_ts="T-mcp2")

    fake_beta_create.assert_called()
    fake_create.assert_not_called()

    kwargs = fake_beta_create.call_args.kwargs
    assert "mcp_servers" in kwargs
    assert len(kwargs["mcp_servers"]) == 1
    server = kwargs["mcp_servers"][0]
    assert server["type"] == "url"
    assert server["name"] == "figma"
    assert server["authorization_token"] == "test-figma-token"
    assert "extra_headers" in kwargs
    # Assert against the module constant rather than a hard-coded string so
    # future Anthropic header bumps don't require a test edit.
    from services.agent import _FIGMA_MCP_BETA_HEADER
    assert kwargs["extra_headers"]["anthropic-beta"] == _FIGMA_MCP_BETA_HEADER


# ---------------------------------------------------------------------------
# Test 3 — MCP not enabled for Planning profile even with token set
# ---------------------------------------------------------------------------

def test_mcp_not_enabled_for_planning_profile_even_with_token(monkeypatch):
    monkeypatch.setenv("FIGMA_MCP_TOKEN", "test-figma-token")

    fake_create = MagicMock(return_value=_end_turn_response())
    fake_beta_create = MagicMock()

    monkeypatch.setattr(agent_mod._client.messages, "create", fake_create)
    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)

    # "EMS 제안서" routes to the planning profile
    agent_mod.run(user_text="EMS 제안서 작성해줘", thread_ts="T-mcp3")

    fake_create.assert_called()
    fake_beta_create.assert_not_called()
    kwargs = fake_create.call_args.kwargs
    assert "mcp_servers" not in kwargs


# ---------------------------------------------------------------------------
# Test 4 — Default MCP URL used when only token is set
# ---------------------------------------------------------------------------

def test_default_mcp_url_used_when_only_token_set(monkeypatch):
    monkeypatch.setenv("FIGMA_MCP_TOKEN", "tok-abc")
    monkeypatch.delenv("FIGMA_MCP_URL", raising=False)

    fake_beta_create = MagicMock(return_value=_end_turn_response())
    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)
    monkeypatch.setattr(agent_mod._client.messages, "create", MagicMock())

    agent_mod.run(user_text="Figma 시안 검토해줘", thread_ts="T-mcp4")

    kwargs = fake_beta_create.call_args.kwargs
    server = kwargs["mcp_servers"][0]
    assert server["url"] == "https://mcp.figma.com/mcp"


# ---------------------------------------------------------------------------
# Test 5 — Custom MCP URL is honoured
# ---------------------------------------------------------------------------

def test_custom_mcp_url_honored(monkeypatch):
    monkeypatch.setenv("FIGMA_MCP_TOKEN", "tok-xyz")
    monkeypatch.setenv("FIGMA_MCP_URL", "https://custom.mcp.example.com/mcp")

    fake_beta_create = MagicMock(return_value=_end_turn_response())
    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)
    monkeypatch.setattr(agent_mod._client.messages, "create", MagicMock())

    agent_mod.run(user_text="Figma 시안 검토해줘", thread_ts="T-mcp5")

    kwargs = fake_beta_create.call_args.kwargs
    server = kwargs["mcp_servers"][0]
    assert server["url"] == "https://custom.mcp.example.com/mcp"


# ---------------------------------------------------------------------------
# Test 6 — mcp_tool_use block in response does not break the loop
# ---------------------------------------------------------------------------

def test_mcp_tool_use_in_response_does_not_break_loop(monkeypatch):
    monkeypatch.setenv("FIGMA_MCP_TOKEN", "tok-loop")
    monkeypatch.delenv("FIGMA_MCP_URL", raising=False)

    mcp_block = MagicMock()
    mcp_block.type = "mcp_tool_use"

    text_block = _text_block("MCP 작업이 완료되었습니다.")

    resp = MagicMock()
    resp.stop_reason = "end_turn"
    resp.content = [mcp_block, text_block]

    fake_beta_create = MagicMock(return_value=resp)
    monkeypatch.setattr(agent_mod._client.beta.messages, "create", fake_beta_create)
    monkeypatch.setattr(agent_mod._client.messages, "create", MagicMock())

    result = agent_mod.run(user_text="Figma 시안 검토해줘", thread_ts="T-mcp6")

    assert result == "MCP 작업이 완료되었습니다."
    fake_beta_create.assert_called_once()


# ---------------------------------------------------------------------------
# Test 7 — Design agent system prompt mentions Figma MCP
# ---------------------------------------------------------------------------

def test_design_agent_system_prompt_mentions_figma_mcp():
    from prompts.agents.design_agent import DESIGN_AGENT_PROFILE

    system = DESIGN_AGENT_PROFILE["system_prompt"]
    assert "MCP" in system or "MCP 도구" in system, (
        "Design agent system prompt must mention Figma MCP capabilities"
    )
