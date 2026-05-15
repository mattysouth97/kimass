"""Verifies the agent router and profile system was removed in Phase 1."""

import importlib


def test_agent_router_module_does_not_exist():
    try:
        importlib.import_module("services.agent_router")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.agent_router should be deleted in Phase 1")


def test_agent_uses_single_profile_no_router():
    from services import agent
    src = open(agent.__file__, encoding="utf-8").read()
    assert "agent_router" not in src
    assert "classify(" not in src
    assert "planning_agent" not in src
    assert "design_agent" not in src
