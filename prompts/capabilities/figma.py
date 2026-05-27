"""figma capability — Figma REST read tools.

Currently dispatch-only: there are no figma tool schemas, so the model never
calls these. Migrated for completeness — the design/Figma agent follow-on
will add schemas and a prompt section here.
"""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import figma as _figma_mod
from services.run_context import RunContext


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {
        "figma_get_file":            lambda inp: _figma_mod.get_file(**inp),
        "figma_get_nodes":           lambda inp: _figma_mod.get_nodes(**inp),
        "figma_get_image_urls":      lambda inp: _figma_mod.get_image_urls(**inp),
        "figma_get_team_components": lambda inp: _figma_mod.get_team_components(**inp),
        "figma_post_comment":        lambda inp: _figma_mod.post_comment(**inp),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="figma",
        prompt_section="",
        tools=[],
        dispatch_factory=_build_dispatch,
    )
