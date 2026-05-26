"""Phase D L2 — 5 parallel section agents (W1 RFP, Task T3).

Per section (사업이해 / 기술제안 / 수행계획 / 관리방안 / 회사역량) a
SectionAgent owns a specialised system prompt; `draft_section()` runs the
LLM call and returns section markdown. `draft_all_sections_parallel()` fans
out across all 5 via `ThreadPoolExecutor` (decision D1 — one module, registry
pattern; conflict C3 in the adoption plan — each agent stays under the
per-call output cap by emitting only one section, never the full document).

Per-section LLM failures are isolated: the failing slug still appears in the
output dict, carrying a `[확인 필요]` placeholder so the orchestrator (T7)
sees the gap explicitly rather than missing the key.
"""
from __future__ import annotations

import concurrent.futures as _cf
import logging
import os
from dataclasses import dataclass
from typing import Any

from services.proposal_data import RequirementsLedger, _MISSING
from services.proposal_l1_strategist import (
    StrategyOutput,
    W1_SECTIONS,
    WinTheme,
)

log = logging.getLogger(__name__)

_anthropic_client: Any = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


@dataclass(frozen=True)
class SectionAgent:
    slug: str
    system_prompt: str


def _make_prompt(slug: str, guidance: str) -> str:
    return (
        "당신은 한국 공공 RFP 제안서의 "
        f"**{slug}** 섹션을 작성하는 컨설턴트입니다.\n\n"
        f"{guidance}\n\n"
        "출력 형식:\n"
        f"- ## {slug}  (섹션 제목, 1줄)\n"
        "- ### 소제목  (제공된 outline 순서대로)\n"
        "- 각 소제목 아래 1–2 단락의 본문\n"
        "- 본문 끝에 참고한 원장 항목을 (REQ-xxxxxxxx) 형식으로 인용\n\n"
        "마크다운만 출력. 코드 펜스 / 백틱 블록 표시 금지. 한국어로 작성."
    )


SECTION_AGENTS: dict[str, SectionAgent] = {
    "사업이해": SectionAgent(slug="사업이해", system_prompt=_make_prompt(
        "사업이해",
        "발주처의 사업 배경, 핵심 과제, 기대 효과를 정확하게 파악하고 있음을 보여주세요. "
        "RFP의 정성적 맥락(법령, 정책, 시장 동향)을 인용하고, 본 사업이 발주처에 갖는 "
        "의미를 1-2개의 핵심 포인트로 정리하세요.",
    )),
    "기술제안": SectionAgent(slug="기술제안", system_prompt=_make_prompt(
        "기술제안",
        "본 사업의 기술적 솔루션을 구체적으로 제시하세요. 아키텍처(시스템 구성도 텍스트 설명), "
        "핵심 기술 스택, 통합 방안, 보안·성능 차별화 포인트를 다루세요. 각 요구사항(REQ-xxxx)이 "
        "어떤 기술 컴포넌트로 충족되는지 명시적으로 매핑하세요.",
    )),
    "수행계획": SectionAgent(slug="수행계획", system_prompt=_make_prompt(
        "수행계획",
        "단계별 일정, 투입 인력 계획, 주요 마일스톤, 산출물 정의를 다루세요. 월별 또는 분기별 "
        "일정 흐름을 텍스트로 표현하고, 단계 사이의 검토·승인 게이트를 명시하세요.",
    )),
    "관리방안": SectionAgent(slug="관리방안", system_prompt=_make_prompt(
        "관리방안",
        "품질관리, 리스크 관리, 의사소통 관리, 변경 관리 절차를 다루세요. 사전 식별된 주요 "
        "리스크와 그 대응 방안을 표 또는 항목 형태로 정리하세요.",
    )),
    "회사역량": SectionAgent(slug="회사역량", system_prompt=_make_prompt(
        "회사역량",
        "유사 사업 수행 실적, 조직 구성, 핵심 인력 역량, 보유 자격·인증을 강조하세요. "
        "정량 지표(N건의 사업 수행, M년 업력 등)를 우선 활용하세요.",
    )),
}


def _serialize_user_msg(
    ledger: RequirementsLedger,
    win_themes: list[WinTheme],
    headings: list[str],
    slug: str,
) -> str:
    parts: list[str] = []
    if win_themes:
        parts.append("# 승부 주제")
        for t in win_themes:
            parts.append(f"- **{t.name}** — {t.rationale}")
            if t.linked_req_ids:
                parts.append(f"  (관련: {', '.join(t.linked_req_ids)})")
        parts.append("")
    parts.append(f"# 본 섹션 개요 ({slug})")
    if headings:
        for h in headings:
            parts.append(f"- {h}")
    else:
        parts.append("(외부 outline 없음 — 섹션 컨벤션대로 자유 구성)")
    parts.append("")
    parts.append("# 관련 요구사항 (원장)")
    for e in ledger.entries:
        parts.append(f"- {e.req_id} [{e.source_section}]: {e.requirement_text}")
    return "\n".join(parts)


def draft_section(
    slug: str,
    ledger: RequirementsLedger,
    win_themes: list[WinTheme],
    outline_headings: list[str],
    *,
    client: Any = None,
    max_tokens: int = 8000,
) -> str:
    """Run one section agent. Returns the section markdown.

    `KeyError` if `slug` is not one of the 5 W1 section slugs — callers
    should dispatch via the `SECTION_AGENTS` registry, never via arbitrary
    strings.
    """
    agent = SECTION_AGENTS[slug]
    if client is None:
        client = _get_anthropic_client()
    user_msg = _serialize_user_msg(ledger, win_themes, outline_headings, slug)
    resp = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=max_tokens,
        system=agent.system_prompt,
        messages=[{"role": "user", "content": user_msg}],
    )
    return "".join(b.text for b in resp.content if hasattr(b, "text"))


def draft_all_sections_parallel(
    ledger: RequirementsLedger,
    strategy: StrategyOutput,
    *,
    client: Any = None,
    max_workers: int = 3,
) -> dict[str, str]:
    """L2 fan-out: draft all 5 W1 sections in parallel.

    Returns `{section_slug: markdown}`. A per-section LLM failure is isolated:
    the slug still appears in the result, but its value carries `[확인 필요]`
    so T7's orchestrator sees the gap explicitly and can decide whether to
    retry, surface to the user, or proceed.
    """
    headings_by_slug: dict[str, list[str]] = {slug: [] for slug in W1_SECTIONS}
    for o in strategy.section_outlines:
        if o.section_slug in headings_by_slug:
            headings_by_slug[o.section_slug] = list(o.headings)

    results: dict[str, str] = {}
    with _cf.ThreadPoolExecutor(max_workers=max_workers) as pool:
        # Resolve `draft_section` through the module globals so tests can
        # monkeypatch it (see test_draft_all_sections_parallel_isolates_per_
        # section_errors).
        future_to_slug = {
            pool.submit(
                _dispatch, slug, ledger, strategy.win_themes,
                headings_by_slug[slug], client,
            ): slug
            for slug in W1_SECTIONS
        }
        for fut in _cf.as_completed(future_to_slug):
            slug = future_to_slug[fut]
            try:
                md = fut.result()
                results[slug] = md if (md or "").strip() else f"## {slug}\n\n{_MISSING}\n"
            except Exception as e:
                log.warning("section_agent_failed slug=%s err=%s", slug, e)
                results[slug] = f"## {slug}\n\n{_MISSING}\n"
    return results


def _dispatch(slug, ledger, themes, headings, client):
    """Indirection so monkeypatching `draft_section` at module level is
    picked up by the ThreadPoolExecutor submissions."""
    return draft_section(slug, ledger, themes, headings, client=client)
