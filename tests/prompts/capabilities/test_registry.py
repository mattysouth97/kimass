"""Tests for the registry composers, exercised with hand-built capabilities."""
from __future__ import annotations

import pytest

from prompts.capabilities import frame, registry
from prompts.capabilities.base import Capability
from services.run_budget import RunBudget
from services.run_context import RunContext


def _ctx() -> RunContext:
    return RunContext(thread_ts="t", channel_id=None, slack_client=None,
                      budget=RunBudget())


def _cap(name, section="", tools=None, handlers=None) -> Capability:
    tools = tools or []
    handlers = handlers or {}
    return Capability(name=name, prompt_section=section, tools=tools,
                       dispatch_factory=lambda ctx: dict(handlers))


def test_build_system_prompt_orders_by_section_layout():
    caps = [
        _cap("notion", "NOTION-SEC"),
        _cap("research", "RESEARCH-SEC"),
        _cap("g2b", "G2B-SEC"),
    ]
    out = registry.build_system_prompt(caps)
    assert out.startswith(frame.HEADER)
    assert out.endswith(frame.FOOTER)
    assert out.index("RESEARCH-SEC") < out.index(frame.BLOCK_KIT)
    assert out.index(frame.BLOCK_KIT) < out.index("NOTION-SEC") < out.index("G2B-SEC")
    assert "\n\n" in out


def test_build_system_prompt_skips_absent_and_empty_sections():
    out = registry.build_system_prompt([_cap("core", "")])  # core has no section
    assert out == frame.HEADER + "\n\n" + frame.SLACK_FORMATTING + "\n\n" \
        + frame.BLOCK_KIT + "\n\n" + frame.FOOTER


def test_build_tools_concatenates():
    caps = [_cap("a", tools=[{"name": "t1"}]), _cap("b", tools=[{"name": "t2"}])]
    assert registry.build_tools(caps) == [{"name": "t1"}, {"name": "t2"}]


def test_build_dispatch_merges_factories():
    caps = [
        _cap("a", handlers={"t1": lambda inp: "A"}),
        _cap("b", handlers={"t2": lambda inp: "B"}),
    ]
    d = registry.build_dispatch(caps, _ctx())
    assert set(d) == {"t1", "t2"}
    assert d["t1"](None) == "A"


def test_validate_registry_raises_on_tool_without_handler():
    caps = [_cap("bad", tools=[{"name": "orphan_tool"}], handlers={})]
    with pytest.raises(RuntimeError, match="orphan_tool"):
        registry.validate_registry(caps)


def test_validate_registry_exempts_ask_user_tool():
    from prompts.capabilities.base import ASK_USER_TOOL
    caps = [_cap("core", tools=[{"name": ASK_USER_TOOL}], handlers={})]
    registry.validate_registry(caps)  # must not raise


def test_active_capabilities_drops_none():
    from config import Config
    caps = registry.active_capabilities(Config())
    assert all(c is not None for c in caps)


def test_validate_registry_raises_on_duplicate_tool_name():
    caps = [
        _cap("a", tools=[{"name": "dup"}], handlers={"dup": lambda inp: None}),
        _cap("b", tools=[{"name": "dup"}], handlers={"dup": lambda inp: None}),
    ]
    with pytest.raises(RuntimeError, match="dup"):
        registry.validate_registry(caps)


def test_build_system_prompt_raises_on_unknown_frame_key(monkeypatch):
    monkeypatch.setattr(
        registry, "_SECTION_LAYOUT", ("HEADER", "NONEXISTENT_FRAME", "FOOTER"),
    )
    with pytest.raises(RuntimeError, match="NONEXISTENT_FRAME"):
        registry.build_system_prompt([])
