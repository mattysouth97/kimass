"""The Capability unit — one self-describing functional area of the agent.

A Capability bundles everything one area (notion, g2b, research, proposal …)
contributes to the agent: a system-prompt section, the Anthropic tool schemas
it exposes, and a factory that builds its dispatch handlers for a given run.

`dispatch_factory` is a factory rather than a bound handler map because tool
handlers close over per-request context (channel_id, slack_client, thread_ts).

This dataclass lives in its own module — not registry.py — so capability
modules can import it without importing registry.py (which imports them).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from services.run_context import RunContext


@dataclass(frozen=True)
class Capability:
    name: str
    prompt_section: str
    tools: list[dict]
    dispatch_factory: Callable[[RunContext], dict[str, Callable]]
