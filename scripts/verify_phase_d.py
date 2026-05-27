"""Phase D manual verification — W1 RFP L0→L4 orchestrator (offline).

Runs five offline checks of the Phase D propose_l0_l4() pipeline using
scripted _FakeAnthropic responses (no real API calls).

Steps:
  1. Clean L0→L4 path      — all gates pass, final_md produced, blocked=False
  2. Dirty-compliance fail  — compliance returns unmet items, blocked=True
  3. Dirty-evaluation fail  — evaluation returns criterion coverage < 0.5, blocked=True
  4. Gate-override unlocks  — same dirty-compliance but gate_override=True, final_md produced
  5. Infra-failed gate      — compliance LLM raises RuntimeError, gate is advisory (non-blocking)

Usage (offline — no API key required):
  .venv/Scripts/python.exe scripts/verify_phase_d.py

Live mode (real API, future extension):
  .venv/Scripts/python.exe scripts/verify_phase_d.py --confirm-live
  NOTE: live mode is not yet implemented (NotImplementedError).
"""
from __future__ import annotations

import os
import sys

# Korean Windows consoles default to cp949 which can't encode em-dash, emoji,
# or some CJK extensions. Force stdout/stderr to UTF-8 (mirrors app.py:20-22).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# Project-root must be on sys.path BEFORE importing local packages — script-mode
# invocation (python scripts/verify_phase_d.py) doesn't add it automatically.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import argparse  # noqa: E402

from services.propose_orchestrator import propose_l0_l4  # noqa: E402


# ---------------------------------------------------------------------------
# _FakeAnthropic — scripted response client
# ---------------------------------------------------------------------------

class _FakeAnthropic:
    """Scripted fake for the Anthropic client.

    Pass a list of text strings; each call to messages.create() pops the
    first entry and returns it as a single-block response.  An empty list
    returns "".  If an entry is the sentinel string "RAISE", raises
    RuntimeError("network down") instead of returning a response — used by
    Step 5 to simulate a compliance-gate LLM failure.
    """

    def __init__(self, texts):
        self._texts = list(texts)
        self.messages = self

    def create(self, **kwargs):
        text = self._texts.pop(0) if self._texts else ""
        if text == "RAISE":
            raise RuntimeError("network down")
        block = type("Block", (), {"text": text})()
        return type("Resp", (), {"content": [block]})()


# ---------------------------------------------------------------------------
# _SAMPLE_INTAKE — minimal extract_rfp output used as orchestrator input
# ---------------------------------------------------------------------------

_SAMPLE_INTAKE: dict = {
    "sections": [
        {
            "title": "사업 개요",
            "content": "본 사업은 스마트 빌딩 에너지 관리 시스템(BEMS) 구축 사업입니다. "
                       "발주기관은 한국에너지공단이며 총 사업 규모는 3억 원입니다.",
        },
        {
            "title": "기술 요구사항",
            "content": "- 실시간 에너지 모니터링 대시보드 구축\n"
                       "- AI 기반 에너지 최적화 알고리즘 적용\n"
                       "- 기존 BAS 시스템과의 연동 인터페이스 제공",
        },
        {
            "title": "평가표",
            "content": "기술 평가 70점 / 가격 평가 30점\n"
                       "기술 평가 세부: 시스템 구성(30), 기술력(25), 사업 이해도(15)",
        },
        {
            "title": "제출 요건",
            "content": "제안서 제출 기한: 2026-06-30\n발주처: 한국에너지공단\n분량: A4 50매 이내",
        },
    ],
    "detected_fields": {
        "발주처": "한국에너지공단",
        "제출 기한": "2026-06-30",
        "사업 규모": "3억 원",
    },
}

# ---------------------------------------------------------------------------
# Scripted L1 strategy response (shared across steps)
# ---------------------------------------------------------------------------

_STRATEGY_JSON = """{
  "win_themes": [
    {
      "name": "AI 기반 에너지 자동화",
      "rationale": "AI 최적화 알고리즘으로 에너지 절감 20% 달성 가능. 발주처 핵심 니즈 충족.",
      "linked_req_ids": ["REQ-0001", "REQ-0002"]
    },
    {
      "name": "원활한 레거시 연동",
      "rationale": "기존 BAS 시스템 연동 경험 다수 보유. 마이그레이션 리스크 최소화.",
      "linked_req_ids": ["REQ-0003"]
    }
  ],
  "section_outlines": [
    {"section_slug": "사업이해", "headings": ["사업 배경", "현황 분석", "핵심 과제"]},
    {"section_slug": "기술제안", "headings": ["시스템 아키텍처", "AI 엔진", "연동 방안"]},
    {"section_slug": "수행계획", "headings": ["단계별 일정", "WBS", "산출물 목록"]},
    {"section_slug": "관리방안", "headings": ["품질 관리", "리스크 관리", "커뮤니케이션"]},
    {"section_slug": "회사역량", "headings": ["주요 실적", "투입 인력", "기술 인증"]}
  ]
}"""

# Scripted L2 section markdowns (one per section, 5 total)
_SECTION_MD = {
    "사업이해": "## 사업이해\n\n### 사업 배경\n한국에너지공단의 BEMS 구축 사업은 에너지 효율화 정책의 일환입니다.\n\n### 현황 분석\n현재 수동 관리 체계에서 자동화 시스템으로의 전환이 요구됩니다.\n\n### 핵심 과제\n실시간 모니터링과 AI 최적화의 통합이 핵심 과제입니다. (REQ-0001)",
    "기술제안": "## 기술제안\n\n### 시스템 아키텍처\nCloud-native 아키텍처 기반의 확장 가능한 플랫폼을 제안합니다.\n\n### AI 엔진\n머신러닝 기반 에너지 최적화 알고리즘을 적용합니다. (REQ-0002)\n\n### 연동 방안\nREST API 및 MQTT 프로토콜로 기존 BAS와 연동합니다. (REQ-0003)",
    "수행계획": "## 수행계획\n\n### 단계별 일정\n1단계(착수, 1M) → 2단계(구축, 4M) → 3단계(안정화, 1M).\n\n### WBS\n상세 WBS는 별첨 참조.\n\n### 산출물 목록\n요구사항정의서, 설계서, 소스코드, 운영매뉴얼.",
    "관리방안": "## 관리방안\n\n### 품질 관리\nISO 9001 기반 품질 관리 체계를 운영합니다.\n\n### 리스크 관리\n매주 리스크 레지스터를 업데이트합니다.\n\n### 커뮤니케이션\n주간 보고 및 월간 PMO 회의로 투명하게 진행합니다.",
    "회사역량": "## 회사역량\n\n### 주요 실적\nBEMS 구축 프로젝트 10건 이상 성공 완료.\n\n### 투입 인력\nPMP 인증 PM 1명, 개발자 4명, QA 1명.\n\n### 기술 인증\nISO 27001, ISMS-P 인증 보유.",
}

# Ordered list matching draft_all_sections_parallel's ThreadPoolExecutor order.
# W1_SECTIONS order: 사업이해, 기술제안, 수행계획, 관리방안, 회사역량
_SECTION_RESPONSES = [
    _SECTION_MD["사업이해"],
    _SECTION_MD["기술제안"],
    _SECTION_MD["수행계획"],
    _SECTION_MD["관리방안"],
    _SECTION_MD["회사역량"],
]

# L3 clean responses
_COMPLIANCE_CLEAN = '{"unmet": []}'
_EVALUATION_HIGH = (
    '{"criteria": ['
    '{"name": "기술 평가", "weight": 0.7, "coverage": 0.9, "evidence_snippet": "AI 기반 에너지 최적화 알고리즘을 적용합니다."},'
    '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8, "evidence_snippet": "총 사업 규모 3억 원."}'
    '], "used_boilerplate": false}'
)

# L3 dirty responses
_COMPLIANCE_DIRTY = (
    '{"unmet": [{"req_id": "REQ-0001", "requirement": "실시간 에너지 모니터링 대시보드", "evidence_snippet": "[누락]"}]}'
)
_EVALUATION_WEAK = (
    '{"criteria": ['
    '{"name": "기술 평가", "weight": 0.7, "coverage": 0.2, "evidence_snippet": "[누락]"},'
    '{"name": "가격 평가", "weight": 0.3, "coverage": 0.8, "evidence_snippet": "총 사업 규모 3억 원."}'
    '], "used_boilerplate": false}'
)


def _make_clean_responses() -> list[str]:
    """8 responses for a fully clean run: L1 + 5xL2 + compliance + evaluation."""
    return [_STRATEGY_JSON] + _SECTION_RESPONSES + [_COMPLIANCE_CLEAN, _EVALUATION_HIGH]


# ---------------------------------------------------------------------------
# Step functions
# ---------------------------------------------------------------------------

def step_1_clean_path():
    print("\n" + "=" * 70)
    print("Step 1 — Clean L0→L4 path")
    print("=" * 70)

    client = _FakeAnthropic(_make_clean_responses())
    out = propose_l0_l4(_SAMPLE_INTAKE, client=client)

    assert out["blocked"] is False, \
        f"Step 1: expected blocked=False, got {out['blocked']}"
    assert out["final_md"], \
        "Step 1: expected non-empty final_md"
    assert len(out["gate_results"]) == 3, \
        f"Step 1: expected 3 gate results, got {len(out['gate_results'])}"
    for g in out["gate_results"]:
        assert g.passed is True, \
            f"Step 1: expected gate '{g.name}' to pass, got passed={g.passed} failures={g.failures}"

    print(f"  blocked={out['blocked']}, final_md={len(out['final_md'])} chars")
    for g in out["gate_results"]:
        print(f"  gate {g.name}: passed={g.passed} failures={g.failures}")
    print("  ✓ Step 1 PASS — clean path: all gates passed, final_md produced")


def step_2_dirty_compliance_fail():
    print("\n" + "=" * 70)
    print("Step 2 — Dirty-compliance fail")
    print("=" * 70)

    responses = [_STRATEGY_JSON] + _SECTION_RESPONSES + [_COMPLIANCE_DIRTY, _EVALUATION_HIGH]
    client = _FakeAnthropic(responses)
    out = propose_l0_l4(_SAMPLE_INTAKE, client=client)

    assert out["blocked"] is True, \
        f"Step 2: expected blocked=True, got {out['blocked']}"
    assert out["final_md"] is None, \
        f"Step 2: expected final_md=None when blocked, got {out['final_md']!r}"

    compliance_gate = next((g for g in out["gate_results"] if g.name == "compliance"), None)
    assert compliance_gate is not None, "Step 2: compliance gate result missing"
    assert compliance_gate.passed is False, \
        f"Step 2: expected compliance gate passed=False, got {compliance_gate.passed}"
    assert compliance_gate.failures, \
        "Step 2: expected at least one compliance failure entry"

    print(f"  blocked={out['blocked']}, final_md={out['final_md']}")
    print(f"  compliance: passed={compliance_gate.passed} failures={compliance_gate.failures}")
    print("  ✓ Step 2 PASS — dirty compliance: blocked=True, final_md=None")


def step_3_dirty_evaluation_fail():
    print("\n" + "=" * 70)
    print("Step 3 — Dirty-evaluation fail")
    print("=" * 70)

    responses = [_STRATEGY_JSON] + _SECTION_RESPONSES + [_COMPLIANCE_CLEAN, _EVALUATION_WEAK]
    client = _FakeAnthropic(responses)
    out = propose_l0_l4(_SAMPLE_INTAKE, client=client)

    assert out["blocked"] is True, \
        f"Step 3: expected blocked=True, got {out['blocked']}"

    eval_gate = next((g for g in out["gate_results"] if g.name == "evaluation"), None)
    assert eval_gate is not None, "Step 3: evaluation gate result missing"
    assert eval_gate.passed is False, \
        f"Step 3: expected evaluation gate passed=False, got {eval_gate.passed}"
    assert eval_gate.failures, \
        "Step 3: expected at least one evaluation failure (weak criterion)"
    # Verify the weak criterion (coverage=0.2) is in the failure list
    assert any("0.20" in f for f in eval_gate.failures), \
        f"Step 3: expected coverage=0.20 in failures list, got {eval_gate.failures}"

    print(f"  blocked={out['blocked']}")
    print(f"  evaluation: passed={eval_gate.passed} failures={eval_gate.failures}")
    print("  ✓ Step 3 PASS — dirty evaluation: blocked=True, weak criterion flagged")


def step_4_gate_override_unlocks_l4():
    print("\n" + "=" * 70)
    print("Step 4 — Gate-override unlocks L4")
    print("=" * 70)

    responses = [_STRATEGY_JSON] + _SECTION_RESPONSES + [_COMPLIANCE_DIRTY, _EVALUATION_HIGH]
    client = _FakeAnthropic(responses)
    out = propose_l0_l4(_SAMPLE_INTAKE, gate_override=True, client=client)

    assert out["blocked"] is False, \
        f"Step 4: expected blocked=False with gate_override=True, got {out['blocked']}"
    assert out["final_md"], \
        "Step 4: expected non-empty final_md when gate_override=True"
    assert "compliance" in out["gate_overrides"], \
        f"Step 4: expected 'compliance' in gate_overrides, got {out['gate_overrides']}"

    print(f"  blocked={out['blocked']}, final_md={len(out['final_md'])} chars")
    print(f"  gate_overrides={out['gate_overrides']}")
    print("  ✓ Step 4 PASS — gate_override=True: L4 ran, compliance override recorded")


def step_5_infra_failed_gate_nonblocking():
    print("\n" + "=" * 70)
    print("Step 5 — Infra-failed gate is non-blocking")
    print("=" * 70)

    # compliance_gate is the 7th call (index 6): L1(1) + L2(5) + compliance(1)
    # evaluation_gate is the 8th call (index 7).
    # Put "RAISE" in the compliance slot; evaluation gets a clean response.
    responses = [_STRATEGY_JSON] + _SECTION_RESPONSES + ["RAISE", _EVALUATION_HIGH]
    client = _FakeAnthropic(responses)
    out = propose_l0_l4(_SAMPLE_INTAKE, client=client)

    compliance_gate = next((g for g in out["gate_results"] if g.name == "compliance"), None)
    assert compliance_gate is not None, "Step 5: compliance gate result missing"
    assert compliance_gate.passed is True, \
        (f"Step 5: infra-failed gate must report passed=True (advisory convention), "
         f"got passed={compliance_gate.passed}")
    assert compliance_gate.error is not None, \
        "Step 5: expected error field set on infra-failed compliance gate"
    assert out["blocked"] is False, \
        (f"Step 5: infra failure must NOT block — expected blocked=False, "
         f"got blocked={out['blocked']}")

    print(f"  compliance: passed={compliance_gate.passed} error={compliance_gate.error!r}")
    print(f"  blocked={out['blocked']}, final_md={'yes' if out['final_md'] else 'None'}")
    print("  ✓ Step 5 PASS — infra failure is advisory: passed=True with error, not blocked")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Phase D W1 L0→L4 verification script")
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Run against live Anthropic API (not yet implemented — raises NotImplementedError)",
    )
    args = parser.parse_args()

    if args.confirm_live:
        raise NotImplementedError(
            "--confirm-live: live-mode verification is deferred to T11. "
            "Re-run without the flag to run the offline mock suite."
        )

    print("Phase D — W1 L0→L4 offline verification (no API calls)")
    print("=" * 70)

    try:
        step_1_clean_path()
        step_2_dirty_compliance_fail()
        step_3_dirty_evaluation_fail()
        step_4_gate_override_unlocks_l4()
        step_5_infra_failed_gate_nonblocking()
    except AssertionError as exc:
        print(f"\nFAIL: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"\nERROR (unexpected): {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)

    print("\n" + "=" * 70)
    print("✓ ALL STEPS PASS — Phase D L0→L4 verification complete")
    print("=" * 70)


if __name__ == "__main__":
    main()
