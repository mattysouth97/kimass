"""Tests for the Capability dataclass."""
from __future__ import annotations

from prompts.capabilities.base import Capability


def test_capability_is_frozen_and_holds_all_fields():
    cap = Capability(
        name="demo",
        prompt_section="## Demo",
        tools=[{"name": "demo_tool"}],
        dispatch_factory=lambda ctx: {"demo_tool": lambda inp: None},
    )
    assert cap.name == "demo"
    assert cap.prompt_section == "## Demo"
    assert cap.tools == [{"name": "demo_tool"}]
    assert callable(cap.dispatch_factory)
    # frozen → assignment raises
    import dataclasses
    import pytest
    with pytest.raises(dataclasses.FrozenInstanceError):
        cap.name = "other"
