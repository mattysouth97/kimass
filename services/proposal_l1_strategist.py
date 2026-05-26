"""Phase D L1 — Win-Theme Strategist (W1 RFP).

Consumes a `RequirementsLedger` plus a textual company-deck summary and asks
the model for:

  1. 3–5 win themes (승부 주제) — each with name, rationale, linked req_ids
  2. A section outline (3–5 sub-headings) for each of the 5 W1 sections:
     사업이해, 기술제안, 수행계획, 관리방안, 회사역량.

Returns a typed `StrategyOutput`. On infrastructure failure or malformed JSON,
returns an empty StrategyOutput and logs a warning — the orchestrator (T7)
falls back to a canonical outline rather than crashing.

Mirrors the JSON-fence-tolerant parse from services.deep_research (see
_loads_lenient). This is the 2nd copy of that helper; if T5/T6 also need it,
extract to a shared services/_json_lenient.py module then.
"""
from __future__ import annotations

import json as _json
import logging
import os
import re as _re
from dataclasses import dataclass, field
from typing import Any

from services.proposal_data import RequirementsLedger, _MISSING

log = logging.getLogger(__name__)

# The 5 standard W1 sections per Phase D plan §3 + decision D1.
W1_SECTIONS: tuple[str, ...] = (
    "사업이해",
    "기술제안",
    "수행계획",
    "관리방안",
    "회사역량",
)

_FENCE_RE = _re.compile(r"^```(?:json)?\s*|\s*```\s*$", _re.DOTALL)


def _loads_lenient(raw: str):
    """json.loads tolerant of markdown code fences. Mirrors services.deep_research."""
    cleaned = _FENCE_RE.sub("", (raw or "").strip()).strip()
    return _json.loads(cleaned)


_anthropic_client: Any = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


@dataclass
class WinTheme:
    name: str
    rationale: str
    linked_req_ids: list[str] = field(default_factory=list)


@dataclass
class SectionOutline:
    section_slug: str
    headings: list[str] = field(default_factory=list)


@dataclass
class StrategyOutput:
    win_themes: list[WinTheme] = field(default_factory=list)
    section_outlines: list[SectionOutline] = field(default_factory=list)


_SYSTEM = (
    "당신은 한국 공공 RFP 전략 컨설턴트입니다. "
    "주어진 요구사항 원장(Requirements Ledger)과 제안사 회사소개 요약을 바탕으로 다음을 작성하세요:\n\n"
    "1. 3–5개의 승부 주제(win themes) — 각 주제는:\n"
    "   - name: 한 줄짜리 주제명\n"
    "   - rationale: 1–2문장 근거\n"
    "   - linked_req_ids: 이 주제가 다루는 원장 ID 배열 (REQ-xxxx 형식)\n\n"
    "2. 5개 표준 섹션(사업이해, 기술제안, 수행계획, 관리방안, 회사역량)의 개요 — "
    "각 섹션마다 3–5개의 소제목(headings) 배열\n\n"
    "**엄격한 JSON만 반환하세요 — 산문, 마크다운 펜스, 코드 블록 표시 금지.**\n"
    "스키마:\n"
    '{\n'
    '  "win_themes": [{"name": "...", "rationale": "...", "linked_req_ids": ["REQ-xxxx"]}],\n'
    '  "section_outlines": [{"section_slug": "사업이해", "headings": ["...", "...", "..."]}]\n'
    '}\n\n'
    "section_slug는 정확히 다음 5개 중 하나여야 합니다: "
    "사업이해, 기술제안, 수행계획, 관리방안, 회사역량."
)


def _serialize_ledger(ledger: RequirementsLedger) -> str:
    """Render the ledger as model-friendly Markdown."""
    lines: list[str] = []
    for e in ledger.entries:
        lines.append(f"- {e.req_id} [{e.source_section}]: {e.requirement_text}")
    if ledger.detected_fields:
        lines.append("")
        lines.append("발주 정보:")
        for k, v in ledger.detected_fields.items():
            lines.append(f"- {k}: {v}")
    return "\n".join(lines) if lines else "(빈 원장)"


def strategize(
    ledger: RequirementsLedger,
    company_deck_summary: str,
    *,
    client: Any = None,
) -> StrategyOutput:
    """Run the L1 Win-Theme Strategist call.

    Returns a populated `StrategyOutput` on success. On infra error or
    malformed JSON, returns an empty `StrategyOutput()` and logs a warning —
    the orchestrator can supply a canonical outline downstream rather than
    failing the whole run.
    """
    if client is None:
        client = _get_anthropic_client()

    user_msg = (
        f"# 회사소개 요약\n{company_deck_summary or '(요약 없음)'}\n\n"
        f"# 요구사항 원장\n{_serialize_ledger(ledger)}"
    )

    try:
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=4000,
            system=_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        data = _loads_lenient(raw)
    except Exception as e:
        log.warning("strategize_failed err=%s — returning empty output", e)
        return StrategyOutput()

    return _parse_strategy_output(data)


def _parse_strategy_output(data: Any) -> StrategyOutput:
    """Convert the LLM's JSON dict into a typed StrategyOutput, tolerating
    missing or wrong-type fields. Unknown section_slugs are dropped."""
    if not isinstance(data, dict):
        return StrategyOutput()

    themes_raw = data.get("win_themes")
    themes_raw = themes_raw if isinstance(themes_raw, list) else []
    win_themes: list[WinTheme] = []
    for t in themes_raw:
        if not isinstance(t, dict):
            continue
        linked = t.get("linked_req_ids")
        linked = linked if isinstance(linked, list) else []
        win_themes.append(WinTheme(
            name=str(t.get("name") or _MISSING),
            rationale=str(t.get("rationale") or _MISSING),
            linked_req_ids=[str(x) for x in linked],
        ))

    outlines_raw = data.get("section_outlines")
    outlines_raw = outlines_raw if isinstance(outlines_raw, list) else []
    outlines: list[SectionOutline] = []
    for o in outlines_raw:
        if not isinstance(o, dict):
            continue
        slug = str(o.get("section_slug") or "")
        if slug not in W1_SECTIONS:
            continue
        headings = o.get("headings")
        headings = headings if isinstance(headings, list) else []
        outlines.append(SectionOutline(
            section_slug=slug,
            headings=[str(h) for h in headings],
        ))

    return StrategyOutput(win_themes=win_themes, section_outlines=outlines)
