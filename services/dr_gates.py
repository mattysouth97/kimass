"""L3 advisory gates for W7 (Deep Research).

Per docs/superpowers/specs/2026-05-18-agentic-framework-adoption-design.md
§3.4 / §5: gates are advisory. Two failure modes:

1. Evidence failure (e.g., unsourced claim) → passed=False; caller may
   block the L4 KMS write and surface a [강제 기록] override button.
2. Gate-infra failure (e.g., LLM down) → passed=True, error=<reason>;
   the KMS write proceeds.

Env-flag testing hook: set KIMBISEO_DR_GATE_FORCE_ERROR={citation|contradiction}
to force the named gate into the infra-error path. Used by tests + manual
verification §6.3 step 4.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class GateResult:
    name: str
    passed: bool
    failures: list = field(default_factory=list)
    error: str | None = None


def _is_forced_error(gate_name: str) -> bool:
    return os.environ.get("KIMBISEO_DR_GATE_FORCE_ERROR", "") == gate_name


def citation_check(*, findings: str, sources: list) -> GateResult:
    """Verify every cited claim in `findings` traces to a real source URL."""
    if _is_forced_error("citation"):
        return GateResult(
            name="citation", passed=True, failures=[],
            error="force_error (KIMBISEO_DR_GATE_FORCE_ERROR=citation)",
        )
    # Real check lands in Task 3
    return GateResult(name="citation", passed=True, failures=[])


def contradiction_check(*, findings: str, sources: list) -> GateResult:
    """Surface conflicting evidence across sources."""
    if _is_forced_error("contradiction"):
        return GateResult(
            name="contradiction", passed=True, failures=[],
            error="force_error (KIMBISEO_DR_GATE_FORCE_ERROR=contradiction)",
        )
    # Real check lands in Task 4
    return GateResult(name="contradiction", passed=True, failures=[])
