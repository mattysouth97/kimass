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
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_CITATION_RE = re.compile(r"\(출처:\s*([^)]+?)\)")


def _domain_of(url: str) -> str:
    try:
        netloc = urlparse(url).netloc
        return netloc.lower().lstrip("www.")
    except Exception:
        return ""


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

    if not findings:
        return GateResult(name="citation", passed=True, failures=[])

    source_domains = set()
    for s in sources:
        url = s.get("url") if isinstance(s, dict) else getattr(s, "url", "")
        d = _domain_of(url)
        if d:
            source_domains.add(d)

    unsourced: list = []
    for m in _CITATION_RE.finditer(findings):
        raw = m.group(1).strip().lower().lstrip("www.")
        cited = raw.split("/")[0]  # drop any path component the LLM may have included
        if cited and cited not in source_domains:
            if cited not in unsourced:
                unsourced.append(cited)

    return GateResult(
        name="citation",
        passed=not unsourced,
        failures=unsourced,
    )


def contradiction_check(*, findings: str, sources: list) -> GateResult:
    """Surface conflicting evidence across sources."""
    if _is_forced_error("contradiction"):
        return GateResult(
            name="contradiction", passed=True, failures=[],
            error="force_error (KIMBISEO_DR_GATE_FORCE_ERROR=contradiction)",
        )
    # Real check lands in Task 4
    return GateResult(name="contradiction", passed=True, failures=[])
