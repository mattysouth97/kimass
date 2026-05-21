"""Characterization: the registry must reproduce the legacy frozen assembly.

System prompt — byte-identical (order pinned by registry._SECTION_LAYOUT).
Tool list — name->schema dict equality (legacy tool ORDER is behavior-neutral;
see the plan's Scope notes).

NOTE: These tests and the golden fixtures in tests/fixtures/legacy/ may be deleted if the frozen goldens ever block an intentional prompt or tool change.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import Config
from prompts.capabilities import registry

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"

_MODES = {
    "off": Config(proposal_mode="off"),
    "autonomous": Config(proposal_mode="autonomous"),
    "interactive": Config(proposal_mode="interactive"),
}


@pytest.mark.parametrize("mode,cfg", list(_MODES.items()))
def test_system_prompt_is_byte_identical_to_legacy(mode, cfg):
    caps = registry.active_capabilities(cfg)
    built = registry.build_system_prompt(caps)
    golden = (_DIR / f"system_prompt_{mode}.txt").read_text(encoding="utf-8")
    assert built == golden


@pytest.mark.parametrize("mode,cfg", list(_MODES.items()))
def test_tool_set_matches_legacy(mode, cfg):
    caps = registry.active_capabilities(cfg)
    built = {t["name"]: t for t in registry.build_tools(caps)}
    golden = {t["name"]: t for t in
              json.loads((_DIR / f"tools_{mode}.json").read_text(encoding="utf-8"))}
    assert built == golden


def test_validate_registry_passes_for_every_mode():
    for cfg in _MODES.values():
        registry.validate_registry(registry.active_capabilities(cfg))
