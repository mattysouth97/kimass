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

import json
import logging
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_anthropic_client = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client

_CITATION_RE = re.compile(r"\(출처:\s*([^)]+?)\)")


def _strip_www_prefix(host: str) -> str:
    """Remove a literal leading 'www.' prefix.

    NOT str.lstrip('www.') — that strips any leading run of {w, .} characters
    and mangles real domains ('weforum.org' -> 'eforum.org').
    """
    return host[4:] if host.startswith("www.") else host


def _domain_of(url: str) -> str:
    try:
        netloc = urlparse(url).netloc.lower()
        return _strip_www_prefix(netloc)
    except Exception:
        return ""


def _source_domain_set(sources: list) -> set[str]:
    """Extract the set of domains present in a sources list."""
    domains: set[str] = set()
    for s in sources:
        url = s.get("url") if isinstance(s, dict) else getattr(s, "url", "")
        d = _domain_of(url)
        if d:
            domains.add(d)
    return domains


def strip_unsourced_citations(findings: str, sources: list) -> str:
    """Remove (출처: <domain>) tokens whose domain isn't in sources.

    Self-clean step run before the L3 citation gate. Without this pass the
    gate fires on every real Korean-energy-domain query because the
    synthesis model adds plausible "common knowledge" citations
    (e.g. kpmg.com, kisti.re.kr) that aren't in the source list — see
    Phase C manual verification §6.3 evidence.

    Multi-domain citations like "(출처: foo.com, bar.com)" are split per
    domain; sourced ones are re-emitted as separate parentheses, unsourced
    ones dropped. If no domain in a citation parenthetical survives, the
    whole token is removed from the text. The gate remains as a backstop
    for residual issues the regex can't reach.
    """
    if not findings:
        return findings

    source_domains = _source_domain_set(sources)

    def _normalize(token: str) -> str:
        # Lower-case, strip a leading www., drop any path the LLM may have added.
        return _strip_www_prefix(token.strip().lower()).split("/")[0]

    def _replace(m: "re.Match") -> str:
        raw = m.group(1)
        domains = [_normalize(d) for d in raw.split(",")]
        kept = [d for d in domains if d and d in source_domains]
        if not kept:
            return ""
        # Re-emit as one parenthetical per kept domain (matches the
        # tightened synthesis prompt's preferred format).
        return " ".join(f"(출처: {d})" for d in kept)

    cleaned = _CITATION_RE.sub(_replace, findings)
    # Collapse the double-spaces left behind when we stripped a citation
    # that had a leading space; trim trailing space before punctuation too.
    cleaned = re.sub(r"  +", " ", cleaned)
    cleaned = re.sub(r" +([.,;:!?])", r"\1", cleaned)
    return cleaned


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
        raw = _strip_www_prefix(m.group(1).strip().lower())
        cited = raw.split("/")[0]  # drop any path component the LLM may have included
        if cited and cited not in source_domains:
            if cited not in unsourced:
                unsourced.append(cited)

    return GateResult(
        name="citation",
        passed=not unsourced,
        failures=unsourced,
    )


_CONTRADICTION_SYSTEM = (
    "You are an evidence reviewer. Given findings and source URLs, identify "
    "direct contradictions between sources. ALWAYS respond with a strict JSON "
    "object containing a 'conflicts' array. If no contradictions exist, the "
    "array MUST be empty — never respond with empty content or omit the field. "
    "Schema:\n"
    '  {"conflicts": [{"summary": "<one-sentence>", "source_a": "<url>", "source_b": "<url>"}]}\n'
    "OR if nothing conflicts:\n"
    '  {"conflicts": []}\n'
    "Do not include prose, markdown fences, or any text outside the JSON object."
)


def contradiction_check(*, findings: str, sources: list) -> GateResult:
    """Surface conflicting evidence across sources."""
    if _is_forced_error("contradiction"):
        return GateResult(
            name="contradiction", passed=True, failures=[],
            error="force_error (KIMBISEO_DR_GATE_FORCE_ERROR=contradiction)",
        )

    src_summary = "\n".join(
        f"- {(s.get('url') if isinstance(s, dict) else getattr(s, 'url', ''))}: "
        f"{((s.get('snippet') if isinstance(s, dict) else getattr(s, 'snippet', '')) or '')[:300]}"
        for s in sources[:8]
    )
    user_msg = f"FINDINGS:\n{findings[:4000]}\n\nSOURCES:\n{src_summary}"

    try:
        client = _get_anthropic_client()
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1000,
            system=_CONTRADICTION_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
        if not raw:
            # Model emitted no text — treat as "no contradictions found"
            return GateResult(name="contradiction", passed=True, failures=[])
        # Strip markdown fences in case the model wraps its JSON output
        raw = re.sub(r'^```(?:json)?\s*|\s*```\s*$', '', raw, flags=re.DOTALL).strip()
        data = json.loads(raw)
        conflicts = data.get("conflicts", [])
        failures = [c.get("summary", "") for c in conflicts if c.get("summary")]
        return GateResult(
            name="contradiction",
            passed=not failures,
            failures=failures,
        )
    except Exception as e:
        log.warning("contradiction_check infra error: %s", e)
        return GateResult(
            name="contradiction", passed=True, failures=[],
            error=str(e),
        )
