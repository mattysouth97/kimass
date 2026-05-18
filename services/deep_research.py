"""DR-B multi-step deep research loop with progress callbacks.

Four rounds:
1. broad_search          — web_search with many results
2. deep_fetch            — web_fetch top sources (best-effort; no dedicated fetch fn available)
   (2.5 — deep tier only — cross-reference KMS via kms_query)
3. synthesize            — LLM synthesis call
4. capture_to_kms        — write raw structured page to KMS via kms_record_research_session

Each round is fronted by a progress_callback so the user sees motion in Slack.
Partial results from earlier rounds are preserved if a later round fails — Round 4
ALWAYS runs to ensure at least a source list reaches KMS.

Wall-clock soft cap defaults to 300 seconds (5 minutes).

Note on web_search API: services.web_search exports web_search(query, max_results, locale)
returning list[dict] with keys: title, url, snippet, fetched_at.
There is no separate fetch() function — deep_fetch uses additional search calls
with more specific queries per source URL as a best-effort enrichment step.
"""
from __future__ import annotations

import concurrent.futures as _cf
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from services import dr_gates as _dr_gates_mod
from services import notion_kb
from services import web_search as _web_search_module

log = logging.getLogger(__name__)

WALL_CLOCK_CAP_SECONDS = 300

import json as _json

_anthropic_client = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import os, anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


_DECOMPOSE_SYSTEM = (
    "You are a research planner. Given a Korean or English query, return a JSON array "
    "of 2–5 sub-questions that, when answered together, fully answer the original query. "
    "If the query is already atomic, return a single-element array. "
    "Respond with strict JSON only — no prose, no markdown fences."
)


def _decompose_query(query: str) -> list[str]:
    """L0: break a query into a sub-question list (length 1–5)."""
    try:
        client = _get_anthropic_client()
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=800,
            system=_DECOMPOSE_SYSTEM,
            messages=[{"role": "user", "content": query}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        sub_qs = _json.loads(raw)
        if not isinstance(sub_qs, list) or not sub_qs:
            return [query]
        return [str(q) for q in sub_qs[:5]]
    except Exception as e:
        log.info("_decompose_query fallback: %s", e)
        return [query]


_PLAN_SYSTEM = (
    "You are a research planner. Given a list of sub-questions, return a JSON object "
    'mapping each sub-question (verbatim, as the key) to a list of 1–3 web-search queries '
    "that will find evidence for it. Use Korean queries for Korean sub-questions; English for English. "
    "Respond with strict JSON only."
)


def _plan_research(sub_qs: list[str]) -> dict[str, list[str]]:
    """L1: per sub-question, produce a list of search queries."""
    try:
        client = _get_anthropic_client()
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1200,
            system=_PLAN_SYSTEM,
            messages=[{"role": "user", "content": _json.dumps(sub_qs, ensure_ascii=False)}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        plan = _json.loads(raw)
        if not isinstance(plan, dict):
            raise ValueError("plan is not a dict")
        # Defensive: ensure every sub_q has at least one query
        return {q: (plan.get(q) or [q]) for q in sub_qs}
    except Exception as e:
        log.info("_plan_research fallback: %s", e)
        return {q: [q] for q in sub_qs}


def _retrieve(sub_q: str, search_queries: list[str]) -> list[dict]:
    """L2 retrieve agent: run web_search per query and aggregate hits."""
    hits: list[dict] = []
    for q in search_queries:
        try:
            results = _web_search_module.web_search(q, max_results=8)
            for r in results:
                if isinstance(r, dict):
                    hits.append(r)
                else:
                    hits.append({
                        "url": getattr(r, "url", ""),
                        "title": getattr(r, "title", ""),
                        "snippet": getattr(r, "snippet", ""),
                    })
        except Exception as e:
            log.info("_retrieve sub-query failed q=%s err=%s", q, e)
    return hits


def _l2_fan_out(plan: dict[str, list[str]]) -> list[dict]:
    """L2 fan-out: run _retrieve in parallel across sub-questions. Max 3 workers."""
    all_hits: list[dict] = []
    with _cf.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(_retrieve, sq, qs): sq for sq, qs in plan.items()}
        for fut in _cf.as_completed(futures):
            try:
                all_hits.extend(fut.result())
            except Exception as e:
                log.info("_l2_fan_out sub-q failed: %s", e)
    return all_hits


_GAP_SYSTEM = (
    "You are an evidence reviewer. Given research findings and a list of original "
    "sub-questions, return JSON {\"gaps\": [\"<sub-q with weak/missing evidence>\", ...]}. "
    "Include a sub-question only if its evidence is materially weak. Empty list is fine. "
    "Respond with strict JSON only."
)


def _detect_gaps(*, findings: str, sub_qs: list[str]) -> list[str]:
    """L2 gap-detection: identify sub-qs that need a second retrieval pass."""
    try:
        client = _get_anthropic_client()
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=500,
            system=_GAP_SYSTEM,
            messages=[{"role": "user", "content": _json.dumps({
                "findings": findings[:3000],
                "sub_qs": sub_qs,
            }, ensure_ascii=False)}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        data = _json.loads(raw)
        return [str(g) for g in data.get("gaps", []) if g in sub_qs]
    except Exception as e:
        log.info("_detect_gaps fallback: %s", e)
        return []


@dataclass
class ProgressUpdate:
    round_num: int
    total: int
    status: str
    detail: str = ""


@dataclass
class ResearchResult:
    synthesis: str
    kms_page: Optional[Any] = None
    sources: list = field(default_factory=list)
    partial: bool = False
    error: Optional[str] = None
    gates: list = field(default_factory=list)  # L3 gate outcomes (list[GateResult]; defined in services/dr_gates.py from Task 2 onwards)


def deep_research(
    *,
    query: str,
    ctx: dict,
    progress_callback: Callable[[ProgressUpdate], None],
    tier: str = "deep",
) -> ResearchResult:
    """Run the four-round DR-B loop with KMS-aligned output."""
    start = time.monotonic()
    sources: list = []
    fetched: list = []
    kms_cross_ref: list = []
    synthesis: str = ""
    partial = False
    err: Optional[str] = None

    # Round 1 — broad search
    progress_callback(ProgressUpdate(round_num=1, total=4, status="초기 조사"))
    try:
        sources = _round_broad_search(query)
    except Exception as e:
        return ResearchResult(synthesis="", partial=True, error=f"round1: {e}", sources=[])
    if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
        partial = True

    # Round 2 — deep fetch
    if not partial:
        progress_callback(ProgressUpdate(round_num=2, total=4, status="핵심 소스 심층 조사"))
        try:
            fetched = _round_deep_fetch(sources[:3])
        except Exception as e:
            partial = True
            err = f"round2: {e}"
        if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
            partial = True

    # Round 2.5 (deep tier only) — KMS cross-reference
    if tier == "deep" and not partial:
        try:
            kms_cross_ref = notion_kb.kms_query(filter_text=query, limit=3)
        except Exception as e:
            log.info("kms_cross_ref_failed err=%s", e)

    # Round 3 — synthesize
    if not partial:
        progress_callback(ProgressUpdate(round_num=3, total=4, status="종합 분석"))
        try:
            synthesis = _round_synthesize(query, sources, fetched)
        except Exception as e:
            partial = True
            err = f"round3: {e}"
            synthesis = _partial_synthesis(query, sources, fetched)

    # L3 — advisory gates (run regardless of partial; record results)
    gate_results: list = []
    if synthesis:
        gate_results.append(
            _dr_gates_mod.citation_check(findings=synthesis, sources=sources)
        )
        gate_results.append(
            _dr_gates_mod.contradiction_check(findings=synthesis, sources=sources)
        )

    # L4 — assembly & KMS write (gate-aware branching)
    # Evidence failures: passed=False AND error is None → block unless override
    evidence_failures = [g for g in gate_results if not g.passed and g.error is None]
    override = bool(ctx.get("gate_override"))

    kms_page = None
    if evidence_failures and not override:
        # Block KMS write; surface failure
        partial = True
        err = err or f"gate_block:{','.join(g.name for g in evidence_failures)}"
    else:
        progress_callback(
            ProgressUpdate(
                round_num=4, total=4,
                status="캡처 및 KMS 기록" if not partial else "부분 결과 KMS 기록",
            )
        )
        override_names = [g.name for g in evidence_failures] if override and evidence_failures else None
        try:
            kms_page = _round_capture_to_kms(
                query=query,
                synthesis=synthesis or _partial_synthesis(query, sources, fetched),
                sources=sources,
                kms_cross_ref=kms_cross_ref,
                ctx=ctx,
                tier=tier,
                partial=partial,
                gate_override=override_names,
            )
        except Exception as e:
            log.warning("deep_research_kms_write_failed err=%s", e)
            err = err or f"round4: {e}"

    return ResearchResult(
        synthesis=synthesis,
        kms_page=kms_page,
        sources=sources,
        partial=partial,
        error=err,
        gates=gate_results,
    )


def _round_broad_search(query: str) -> list:
    """Call web_search. Returns list[dict] with keys: title, url, snippet, fetched_at."""
    return _web_search_module.web_search(query, max_results=12)


def _round_deep_fetch(top_sources: list) -> list:
    """Best-effort enrichment: re-search per source to get more context.

    web_search has no dedicated fetch(); we do a targeted sub-query per source
    using the source URL as an additional search term. Results are stored as
    {"url": ..., "text": ...} dicts matching the expected interface.
    """
    results = []
    for src in top_sources:
        url = src["url"] if isinstance(src, dict) else getattr(src, "url", "")
        title = src["title"] if isinstance(src, dict) else getattr(src, "title", "")
        if not url:
            continue
        try:
            sub_results = _web_search_module.web_search(
                f'site:{_domain(url)} {title}', max_results=1
            )
            snippet = sub_results[0]["snippet"] if sub_results else ""
            results.append({"url": url, "text": snippet})
        except Exception as e:
            log.info("deep_fetch_sub_search_failed url=%s err=%s", url, e)
    return results


def _domain(url: str) -> str:
    """Extract domain from URL for site: query."""
    try:
        from urllib.parse import urlparse
        return urlparse(url).netloc
    except Exception:
        return url


def _round_synthesize(query: str, sources: list, fetched: list) -> str:
    """LLM synthesis call. Output budgeted to 6000 tokens to stay under per-call cap."""
    import os
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    system = (
        "당신은 한국어 리서치 어시스턴트입니다. "
        "주어진 출처들을 종합하여 마크다운 형식의 분석을 작성하세요. "
        "## 헤딩으로 섹션을 나누고, 핵심 인사이트를 굵게 표시하세요. "
        "각 사실 옆에 (출처: 도메인) 형식으로 출처 표기하세요. "
        "출력은 약 800~2000자 한국어로."
    )

    def _src_text(s) -> str:
        if isinstance(s, dict):
            return f"## 출처: {s.get('title', '')}\n{s.get('url', '')}\n\n{s.get('snippet', '')}"
        return f"## 출처: {getattr(s, 'title', '')}\n{getattr(s, 'url', '')}\n\n{getattr(s, 'snippet', '')}"

    sources_text = "\n\n".join(_src_text(s) for s in sources[:8])
    fetched_text = "\n\n".join(
        f"## 본문 ({f['url']})\n{f['text'][:3000]}"
        for f in fetched
    )
    user_msg = f"질문: {query}\n\n{sources_text}\n\n{fetched_text}"

    resp = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=6000,
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )
    return "".join(b.text for b in resp.content if hasattr(b, "text"))


def _round_capture_to_kms(
    *,
    query: str,
    synthesis: str,
    sources: list,
    kms_cross_ref: list,
    ctx: dict,
    tier: str,
    partial: bool,
    gate_override: "list[str] | None" = None,
) -> Any:
    """Round 4 — write raw structured research session page to KMS."""
    inputs = ["Web"]
    if tier == "deep":
        inputs.append("Notion KMS")

    source_dicts = []
    for s in sources[:8]:
        if isinstance(s, dict):
            source_dicts.append({
                "title": s.get("title", "(no title)"),
                "url": s.get("url", ""),
                "snippet": s.get("snippet", "") or "",
            })
        else:
            source_dicts.append({
                "title": getattr(s, "title", "(no title)"),
                "url": getattr(s, "url", ""),
                "snippet": getattr(s, "snippet", "") or "",
            })
    for kms_page in kms_cross_ref[:3]:
        source_dicts.append({
            "title": f"[KMS] {getattr(kms_page, 'name', '')}",
            "url": getattr(kms_page, "url", ""),
            "snippet": "Internal KMS page",
        })

    name_prefix = "[Deep Research]" if tier == "deep" else "[Research]"
    if partial:
        name_prefix = name_prefix + " (partial)"
    name = f"{name_prefix} {query[:120]}"

    return notion_kb.kms_record_research_session(
        name=name,
        query=query,
        tier=tier,
        inputs=inputs,
        triggered_by=ctx.get("user_id", ""),
        sources=source_dicts,
        raw_notes_md=synthesis,
        original_link=ctx.get("thread_url", ""),
        gate_override=gate_override,
    )


def _partial_synthesis(query: str, sources: list, fetched: list) -> str:
    """Build minimal markdown if synthesis fails — just list what was gathered."""
    lines = [f"# {query} — 부분 조사 결과", ""]
    lines.append("## 발견 소스")
    for s in sources[:5]:
        if isinstance(s, dict):
            title = s.get("title", "(no title)")
            url = s.get("url", "")
        else:
            title = getattr(s, "title", "(no title)")
            url = getattr(s, "url", "")
        lines.append(f"- [{title}]({url})")
    if fetched:
        lines.append("\n## 심층 조사된 소스 본문 (요약 실패)")
        for f in fetched[:3]:
            lines.append(f"- {f['url']}: {f['text'][:200]}…")
    return "\n".join(lines)
