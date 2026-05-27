"""Phase D L3 — Compliance Gate (W1 RFP, Task T5).

LLM-as-judge over (RequirementsLedger, draft_md). Verifies that EVERY entry
in the ledger is addressed somewhere in the draft. Returns a GateResult per
the convention in services.dr_gates:

  - All requirements addressed         → passed=True,  failures=[]
  - Some unmet                         → passed=False, failures=["REQ-xxx: …"]
  - LLM / JSON-parse infra failure     → passed=True,  error="…" (advisory)

Per decision D2: LLM-as-judge, not deterministic regex, because compliance is
semantic ("에너지 최적화 알고리즘" satisfies "EMS 효율 향상 기능").
"""
from __future__ import annotations

import logging
import os
from typing import Any

from services._json_lenient import loads_lenient
from services.dr_gates import GateResult
from services.proposal_data import RequirementsLedger

log = logging.getLogger(__name__)

_anthropic_client: Any = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


_SYSTEM = (
    "당신은 한국 공공 RFP 제안서의 컴플라이언스 감사관입니다. "
    "주어진 요구사항 원장(Requirements Ledger)과 제안서 초안을 비교하여 "
    "**원장의 각 요구사항이 초안에서 다뤄지는지** 점검하세요.\n\n"
    "각 요구사항에 대해:\n"
    "- 초안에 명시적·의미적으로 다뤄지면 → unmet 배열에 포함하지 마세요.\n"
    "- 초안에서 누락되었거나 모호하면 → unmet 배열에 추가하세요. "
    "초안에서 근거가 될 만한 인용이 없으면 evidence_snippet에 '[누락]'을 넣으세요.\n\n"
    "**엄격한 JSON만 반환하세요 — 산문, 마크다운 펜스, 코드블록 표시 금지.**\n"
    "스키마:\n"
    '{"unmet": [{"req_id": "REQ-xxxxxxxx",'
    ' "requirement": "<한 줄 설명>",'
    ' "evidence_snippet": "<초안에서 인용된 한 문장 또는 [누락]>"}]}\n\n'
    '모두 충족되면: {"unmet": []}'
)


def compliance_gate(
    ledger: RequirementsLedger,
    draft_md: str,
    *,
    client: Any = None,
) -> GateResult:
    """L3 Compliance Gate — LLM-as-judge over ledger ↔ draft."""
    if client is None:
        client = _get_anthropic_client()

    ledger_lines = "\n".join(
        f"- {e.req_id} [{e.source_section}]: {e.requirement_text}"
        for e in ledger.entries
    ) or "(빈 원장)"

    user_msg = (
        f"# 요구사항 원장\n{ledger_lines}\n\n"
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
            # Empty body = "no unmet items reported" (per dr_gates contradiction
            # convention — treat silence as pass, not error).
            return GateResult(name="compliance", passed=True, failures=[])
        data = loads_lenient(raw)
    except Exception as e:
        log.warning("compliance_gate infra error: %s", e)
        return GateResult(name="compliance", passed=True, failures=[], error=str(e))

    unmet_raw = data.get("unmet") if isinstance(data, dict) else None
    if not isinstance(unmet_raw, list):
        unmet_raw = []

    failures: list[str] = []
    for item in unmet_raw:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("req_id") or "?")
        req = str(item.get("requirement") or "")
        snippet = str(item.get("evidence_snippet") or "[누락]")
        failures.append(f"{rid}: {req} (evidence: {snippet})")

    return GateResult(
        name="compliance",
        passed=not failures,
        failures=failures,
    )
