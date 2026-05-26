"""DR-B multi-step deep research loop with progress callbacks.

W7 L0–L4 pipeline (5 stages):
  L0 — _decompose_query      — break query into 1–5 sub-questions
  L1 — _plan_research        — per sub-question, produce search queries
  L2 — _l2_fan_out           — parallel web retrieval + synthesis + gap detection
       (L2.kms — deep tier only — cross-reference KMS via kms_query)
  L3 — advisory gates        — citation_check + contradiction_check
  L4 — _round_capture_to_kms — write structured page to KMS

Each stage emits one progress_callback so the user sees motion in Slack.
Partial results from earlier stages are preserved if a later stage fails — L4
ALWAYS runs to ensure at least a source list reaches KMS.

Wall-clock soft cap defaults to 300 seconds (5 minutes).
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
import re as _re

# The planning prompts ask for "strict JSON only", but Sonnet still wraps its
# output in ```json fences on occasion. Strip a leading/trailing fence before
# json.loads so the whole pipeline doesn't silently drop into degraded fallback
# mode. Mirrors the fence-strip in services.dr_gates.contradiction_check.
_JSON_FENCE_RE = _re.compile(r"^```(?:json)?\s*|\s*```\s*$", _re.DOTALL)


def _loads_lenient(raw: str):
    """json.loads tolerant of markdown code fences around the JSON payload."""
    cleaned = _JSON_FENCE_RE.sub("", (raw or "").strip()).strip()
    return _json.loads(cleaned)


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
        sub_qs = _loads_lenient(raw)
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
        plan = _loads_lenient(raw)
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
        data = _loads_lenient(raw)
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
    """Run the W7 L0–L4 pipeline with KMS-aligned output."""
    start = time.monotonic()
    sources: list = []
    kms_cross_ref: list = []
    synthesis: str = ""
    partial = False
    err: Optional[str] = None

    # L0 — Query decomposition
    progress_callback(ProgressUpdate(round_num=1, total=5, status="질문 분해"))
    sub_qs = _decompose_query(query)
    if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
        partial = True

    # L1 — Research plan
    plan: dict[str, list[str]] = {}
    if not partial:
        progress_callback(ProgressUpdate(round_num=2, total=5, status="조사 계획 수립"))
        plan = _plan_research(sub_qs)
        if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
            partial = True

    # L2 — Parallel retrieval + synthesis + gap detection
    if not partial:
        progress_callback(ProgressUpdate(round_num=3, total=5, status="병렬 조사 · 종합 · 갭 탐지"))
        try:
            sources = _l2_fan_out(plan)
            log.info("l2_fan_out_complete sources=%d", len(sources))
        except Exception as e:
            partial = True
            err = f"L2 fan-out: {e}"

        # L2 — KMS cross-reference (deep tier only)
        if tier == "deep" and not partial:
            try:
                kms_cross_ref = notion_kb.kms_query(filter_text=query, limit=3)
            except Exception as e:
                log.info("kms_cross_ref_failed err=%s", e)

        # L2 — Synthesis
        if not partial:
            try:
                synthesis = _round_synthesize(query, sources, [])
            except Exception as e:
                partial = True
                err = err or f"synthesize: {e}"
                synthesis = _partial_synthesis(query, sources, [])
            if not (synthesis or "").strip():
                # Empty synthesis without an exception — typically thin or empty
                # L2 sources leave the synthesis model nothing to write. Mark
                # the run partial, fall back to a source list so the KMS page is
                # still useful, and log it so the next occurrence is diagnosable.
                log.warning(
                    "synthesis_empty query=%r sources=%d — using partial fallback",
                    query[:80], len(sources),
                )
                partial = True
                synthesis = _partial_synthesis(query, sources, [])

        # L2 — Gap detection + one-shot re-retrieval
        if not partial and synthesis:
            try:
                gaps = _detect_gaps(findings=synthesis, sub_qs=sub_qs)
                if gaps:
                    gap_plan = {g: plan[g] for g in gaps if g in plan}
                    if gap_plan:
                        extra = _l2_fan_out(gap_plan)
                        sources.extend(extra)
            except Exception as e:
                log.info("gap_retry_failed err=%s", e)

        if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
            partial = True

    # L3 — advisory gates (run regardless of partial; record results)
    # Self-clean pass first: strip (출처: <domain>) tokens whose domain
    # isn't in sources, so synthesis-side hallucinations don't trigger
    # routine gate-blocks. The gate remains as a backstop for residual
    # issues the regex can't reach. See Phase C §6.3 verification evidence.
    gate_results: list = []
    if synthesis:
        synthesis = _dr_gates_mod.strip_unsourced_citations(synthesis, sources)
        progress_callback(ProgressUpdate(round_num=4, total=5, status="인용·모순 검증"))
        gate_results.append(
            _dr_gates_mod.citation_check(findings=synthesis, sources=sources)
        )
        gate_results.append(
            _dr_gates_mod.contradiction_check(findings=synthesis, sources=sources)
        )

    # L4 — assembly & KMS write.
    #
    # Gates are ADVISORY: a failed gate never blocks the write. The flywheel
    # principle (context.md §0) is raw-write to KMS with no bot-side curation —
    # a contradiction or unsourced-citation finding is evidence to *record*,
    # not a reason to discard the whole research session. Gate failures ride
    # into the KMS page as a verification-warning section so the divergence is
    # preserved. See this module's docstring: "L4 ALWAYS runs."
    evidence_failures = [g for g in gate_results if not g.passed and g.error is None]
    gate_warnings = [
        f"{g.name}: {'; '.join(g.failures)}"
        for g in evidence_failures
        if g.failures
    ]

    progress_callback(
        ProgressUpdate(
            round_num=5, total=5,
            status="캡처 및 KMS 기록" if not partial else "부분 결과 KMS 기록",
        )
    )
    kms_page = None
    try:
        kms_page = _round_capture_to_kms(
            query=query,
            synthesis=synthesis or _partial_synthesis(query, sources, []),
            sources=sources,
            kms_cross_ref=kms_cross_ref,
            ctx=ctx,
            tier=tier,
            partial=partial,
            gate_warnings=gate_warnings or None,
        )
    except Exception as e:
        log.warning("deep_research_kms_write_failed err=%s", e)
        err = err or f"L4: {e}"

    return ResearchResult(
        synthesis=synthesis,
        kms_page=kms_page,
        sources=sources,
        partial=partial,
        error=err,
        gates=gate_results,
    )


def _round_synthesize(query: str, sources: list, fetched: list) -> str:
    """LLM synthesis call. Output budgeted to 6000 tokens to stay under per-call cap.

    System prompt is strict about citation scope: only domains that appear in
    the provided source URLs may be cited. Without this constraint the model
    helpfully adds plausible-sounding citations (e.g. kpmg.com, kisti.re.kr)
    drawn from training data, which the L3 citation gate then blocks. See
    spec §6.3 verification surface for the failure-mode evidence.
    """
    client = _get_anthropic_client()
    system = (
        "당신은 한국어 리서치 어시스턴트입니다. "
        "**오직 아래에 제공된 출처들의 정보만 사용하여** 마크다운 형식의 분석을 작성하세요. "
        "제공된 출처에 없는 사실은 포함하지 마세요. 일반 상식이나 학습 시 본 데이터를 끌어들이지 마세요. "
        "## 헤딩으로 섹션을 나누고, 핵심 인사이트를 굵게 표시하세요. "
        "각 사실 옆에 (출처: 도메인) 형식으로 출처 표기하되, "
        "도메인은 반드시 제공된 출처 목록의 URL에 나타나는 도메인이어야 합니다. "
        "여러 출처가 같은 사실을 뒷받침할 때는 (출처: domain1.com) (출처: domain2.com)처럼 "
        "각 도메인을 별도의 괄호로 표기하세요 — 쉼표로 묶지 마세요. "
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

    # Sonnet 4.5 over Opus 4.7 here is deliberate: Opus tends to enrich
    # synthesis with world-knowledge citations (e.g. kpmg.com, kisti.re.kr)
    # even when the system prompt forbids citing outside the source list,
    # which the L3 citation gate then blocks on every real query. Sonnet
    # follows the constraint more literally. Cost is also ~5× lower.
    # Other stages already use Sonnet (_decompose_query, _plan_research,
    # contradiction_check); synthesis is now consistent with them.
    resp = client.messages.create(
        model="claude-sonnet-4-5",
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
    gate_warnings: "list[str] | None" = None,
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
        gate_warnings=gate_warnings,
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
