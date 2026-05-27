"""agent.py must source prompt/tools/dispatch from the registry."""
from __future__ import annotations

import services.agent as agent
from config import Config
from prompts.capabilities import registry
from services.run_budget import RunBudget
from services.run_context import RunContext


def test_agent_module_prompt_matches_registry():
    caps = registry.active_capabilities(agent.CONFIG)
    assert agent._SYSTEM_PROMPT == registry.build_system_prompt(caps)
    assert agent._TOOLS == registry.build_tools(caps)


def test_agent_build_dispatch_keys_cover_declared_tools():
    ctx = RunContext(thread_ts="t", channel_id="C1", slack_client=object(),
                     budget=RunBudget())
    dispatch = registry.build_dispatch(agent._CAPS, ctx)
    declared = {t["name"] for c in agent._CAPS for t in c.tools}
    declared.discard("ask_user_question")  # short-circuited, no handler
    assert declared <= set(dispatch)


def test_select_model_uses_proposal_mode():
    assert agent._select_model(Config(proposal_mode="interactive")) == agent.MODEL_RFP_WRITER
    assert agent._select_model(Config(proposal_mode="autonomous")) == agent.MODEL
    assert agent._select_model(Config(proposal_mode="off")) == agent.MODEL
