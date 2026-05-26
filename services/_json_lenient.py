"""Shared fence-tolerant JSON loader.

The planning + gate prompts ask the model for "strict JSON only", but Sonnet
periodically wraps its output in ```json fences anyway. Stripping a leading /
trailing fence before json.loads keeps the calling pipeline from silently
dropping into degraded fallback mode.

Centralised here after the third occurrence (services.deep_research,
services.proposal_l1_strategist, services.proposal_l3_compliance). Older
modules with inline copies can migrate when next touched — refactoring them
purely for DRY would risk test pollution per CLAUDE.md.
"""
from __future__ import annotations

import json as _json
import re as _re

_FENCE_RE = _re.compile(r"^```(?:json)?\s*|\s*```\s*$", _re.DOTALL)


def loads_lenient(raw: str):
    """json.loads tolerant of markdown code fences wrapping the JSON payload.

    Raises json.JSONDecodeError on genuinely malformed JSON (post-fence-strip)
    so callers can distinguish "model returned garbage" from "model returned
    valid JSON wrapped in a fence." Empty / whitespace input also raises.
    """
    cleaned = _FENCE_RE.sub("", (raw or "").strip()).strip()
    return _json.loads(cleaned)
