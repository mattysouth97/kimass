"""Phase D L3 — Evaluation Gate (W1 RFP, Task T6).

LLM-as-judge over (extracted_rfp, draft_md). Scores how well the draft
covers each 평가 criterion in the RFP's 평가표/평가기준. If the RFP lacks a
parseable 평가표, falls back to the standard Korean public-RFP weighting of
기술 70% / 가격 30% (decision D3).

GateResult per the convention in services.dr_gates:

  - Weighted total ≥ pass threshold (default 0.6)  → passed=True
  - Any individual criterion below low-coverage cutoff (default 0.5)
    → passed=False, failures list each weak criterion + its score
  - LLM / JSON-parse infra failure                  → passed=True, error=…

The returned `CriterionScore` list is attached to the gate as a structured
side-channel via the failures field for downstream UI use.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from services._json_lenient import loads_lenient
from services.dr_gates import GateResult

log = logging.getLogger(__name__)

# Standard Korean public-RFP weighting fallback when no 평가표 in the RFP
# (decision D3 in the Phase D plan).
BOILERPLATE_CRITERIA: tuple[tuple[str, float], ...] = (
    ("기술 평가", 0.7),
    ("가격 평가", 0.3),
)

PASS_THRESHOLD = 0.6   # weighted-total minimum for the gate to pass
LOW_COVERAGE_CUTOFF = 0.5  # any criterion below this is a failure entry

_anthropic_client: Any = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


@dataclass(frozen=True)
class CriterionScore:
    name: str
    weight: float
    coverage: float
    evidence_snippet: str


_SYSTEM = (
    "당신은 한국 공공 RFP 평가자입니다. 주어진 RFP 본문과 제안서 초안을 비교하여 "
    "다음을 수행하세요:\n\n"
    "1. RFP에서 **평가표 또는 평가기준** 섹션을 찾아 각 평가 항목(name)과 가중치(weight, 0~1)를 "
    "추출하세요. 명시된 평가표가 없으면 표준 분배(기술 평가 0.7, 가격 평가 0.3)를 사용하고 "
    "used_boilerplate=true로 표시하세요.\n"
    "2. 각 평가 항목에 대해 제안서 초안이 얼마나 잘 다루는지 0.0–1.0 사이의 coverage 점수로 "
    "채점하세요 (0.0=전혀 다루지 않음, 1.0=완벽히 충족).\n"
    "3. 각 항목마다 초안에서 근거가 되는 한 문장 인용(evidence_snippet)을 포함. 근거가 "
    "없으면 '[누락]'.\n\n"
    "**엄격한 JSON만 반환하세요 — 산문, 마크다운 펜스, 코드블록 금지.**\n"
    "스키마:\n"
    '{"criteria": [{"name": "...", "weight": 0.7, "coverage": 0.85, "evidence_snippet": "..."}],'
    ' "used_boilerplate": false}'
)


def _serialize_rfp(extracted_rfp: dict) -> str:
    """Render the RFP sections as model-friendly markdown."""
    if not isinstance(extracted_rfp, dict):
        return "(빈 RFP)"
    sections = extracted_rfp.get("sections") or []
    if not isinstance(sections, list):
        sections = []
    parts: list[str] = []
    for s in sections:
        if not isinstance(s, dict):
            continue
        parts.append(f"## {s.get('title') or '제목 없음'}")
        parts.append(str(s.get("content") or "(빈 내용)"))
        parts.append("")
    return "\n".join(parts) if parts else "(빈 RFP)"


def evaluation_gate(
    extracted_rfp: dict,
    draft_md: str,
    *,
    client: Any = None,
) -> GateResult:
    """L3 Evaluation Gate — LLM-as-judge over 평가표 ↔ draft.

    Returns a GateResult; the structured `CriterionScore` list is exposed via
    `result.failures` as formatted strings — the orchestrator can re-parse if
    needed, but the human-readable form is what surfaces in the gate report.
    """
    if client is None:
        client = _get_anthropic_client()

    rfp_text = _serialize_rfp(extracted_rfp)
    user_msg = (
        f"# RFP 본문\n{rfp_text}\n\n"
        f"# 제안서 초안\n{draft_md or '(빈 초안)'}"
    )

    try:
        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=2000,
            system=_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
        if not raw:
            # Empty body — no criteria assessment available; advisory pass.
            return GateResult(name="evaluation", passed=True, failures=[])
        data = loads_lenient(raw)
    except Exception as e:
        log.warning("evaluation_gate infra error: %s", e)
        return GateResult(name="evaluation", passed=True, failures=[], error=str(e))

    scores = _parse_scores(data)
    if not scores:
        # Model returned no parseable criteria — substitute boilerplate, zero coverage.
        scores = [
            CriterionScore(name=n, weight=w, coverage=0.0, evidence_snippet="[누락]")
            for n, w in BOILERPLATE_CRITERIA
        ]

    weighted_total = sum(s.weight * s.coverage for s in scores)
    weak = [s for s in scores if s.coverage < LOW_COVERAGE_CUTOFF]

    failures: list[str] = []
    if weighted_total < PASS_THRESHOLD or weak:
        for s in (weak or scores):
            failures.append(
                f"{s.name} (weight={s.weight:.2f}, coverage={s.coverage:.2f}): "
                f"{s.evidence_snippet}"
            )

    passed = weighted_total >= PASS_THRESHOLD and not weak
    return GateResult(name="evaluation", passed=passed, failures=failures)


def _parse_scores(data: Any) -> list[CriterionScore]:
    """Extract CriterionScore entries from the model's JSON. Tolerant of
    missing or wrong-type fields."""
    if not isinstance(data, dict):
        return []
    raw_list = data.get("criteria")
    if not isinstance(raw_list, list):
        return []
    out: list[CriterionScore] = []
    for c in raw_list:
        if not isinstance(c, dict):
            continue
        try:
            weight = float(c.get("weight") or 0.0)
            coverage = float(c.get("coverage") or 0.0)
        except (TypeError, ValueError):
            weight, coverage = 0.0, 0.0
        out.append(CriterionScore(
            name=str(c.get("name") or "?"),
            weight=max(0.0, min(1.0, weight)),
            coverage=max(0.0, min(1.0, coverage)),
            evidence_snippet=str(c.get("evidence_snippet") or "[누락]"),
        ))
    return out
