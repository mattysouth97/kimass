"""The Capability Registry — composes the agent's system prompt, tool list,
and dispatch map from the set of active capabilities.

build_system_prompt / build_tools are pure functions of config and are meant
to be computed once at startup. build_dispatch is per-request because handlers
close over RunContext.
"""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities import core, figma, frame, g2b, notion, proposal, research
from prompts.capabilities.base import ASK_USER_TOOL, Capability
from services.run_budget import RunBudget
from services.run_context import RunContext

# Explicit prompt layout. Upper-case keys resolve to frame.<KEY>; lower-case
# keys resolve to the prompt_section of the capability with that name (skipped
# if the capability is absent or its section is empty). This sequence
# reproduces the legacy prompts/system_kr.py assembly order exactly.
_SECTION_LAYOUT: tuple[str, ...] = (
    "HEADER",
    "SLACK_FORMATTING",
    "research",
    "BLOCK_KIT",
    "notion",
    "g2b",
    "proposal",
    "FOOTER",
)

# Ordered capability entry points. Wired incrementally across Tasks 6-11.
ALL_CAPABILITIES: list[Callable[[Config], Capability | None]] = [
    core.get_capability,
    notion.get_capability,
    g2b.get_capability,
    research.get_capability,
    proposal.get_capability,
    figma.get_capability,
]


def active_capabilities(config: Config) -> list[Capability]:
    """Every capability that is enabled for this config (None entries dropped)."""
    out: list[Capability] = []
    for get_capability in ALL_CAPABILITIES:
        cap = get_capability(config)
        if cap is not None:
            out.append(cap)
    return out


def build_system_prompt(caps: list[Capability]) -> str:
    """Assemble the system prompt: frame + capability sections, in layout order."""
    by_name = {c.name: c.prompt_section for c in caps}
    parts: list[str] = []
    for key in _SECTION_LAYOUT:
        if key.isupper():
            section = getattr(frame, key, None)
            if section is None:
                raise RuntimeError(
                    f"_SECTION_LAYOUT references frame.{key} which does not exist"
                )
            parts.append(section)
        else:
            section = by_name.get(key, "")
            if section:
                parts.append(section)
    return "\n\n".join(parts)


def build_tools(caps: list[Capability]) -> list[dict]:
    """Concatenate every active capability's tool schemas."""
    return [tool for cap in caps for tool in cap.tools]


def build_dispatch(caps: list[Capability], ctx: RunContext) -> dict[str, Callable]:
    """Merge every active capability's dispatch handlers for this run."""
    dispatch: dict[str, Callable] = {}
    for cap in caps:
        dispatch.update(cap.dispatch_factory(ctx))
    return dispatch


def validate_registry(caps: list[Capability]) -> None:
    """Startup self-check: every declared tool must have a dispatch handler.

    ask_user_question is exempt — the agent loop short-circuits it before
    dispatch, so it intentionally has no handler.
    """
    tool_names = [t["name"] for cap in caps for t in cap.tools]
    duplicates = sorted({n for n in tool_names if tool_names.count(n) > 1})
    if duplicates:
        raise RuntimeError(
            f"multiple capabilities declare the same tool name(s): {duplicates}"
        )

    probe_ctx = RunContext(thread_ts="_validate_", channel_id=None,
                           slack_client=None, budget=RunBudget())
    handlers = set(build_dispatch(caps, probe_ctx))
    declared = {t["name"] for cap in caps for t in cap.tools} - {ASK_USER_TOOL}
    missing = declared - handlers
    if missing:
        raise RuntimeError(
            f"capabilities declare tools with no dispatch handler: {sorted(missing)}"
        )
