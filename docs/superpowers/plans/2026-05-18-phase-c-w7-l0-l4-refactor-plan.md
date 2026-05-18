# Phase C — W7 Deep Research L0–L4 Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **EXECUTION GATE:** This plan was authored 2026-05-18. **Execution must NOT begin** until the May-16 flywheel usage pause (§8.2 of the parent spec) concludes. Confirm with the user before starting Task 1.

**Goal:** Refactor `services/deep_research.py` from a 4-round linear pipeline into a 5-layer (L0–L4) framework-aligned pipeline with two advisory L3 gates, while preserving the existing KMS-write contract (`Source: Slack`, AI Summary blank).

**Architecture:** Framework W7 (Deep Research) shape — L0 query decomposition, L1 research plan, L2 parallel retrieve + serial evaluate/synthesize/gap-detect, L3 citation + contradiction gates (advisory, blocking only on evidence failure with override), L4 KMS write. No LangGraph (deferred per spec Q2); use `concurrent.futures.ThreadPoolExecutor(max_workers=3)` for L2 fan-out.

**Tech Stack:** Python 3.11, anthropic SDK, `concurrent.futures.ThreadPoolExecutor`, pytest + `monkeypatch.setattr`. Existing modules: `services.deep_research`, `services.notion_kb`, `services.web_search`, `services.response_blocks`, `prompts.tools`.

**Source spec:** [docs/superpowers/specs/2026-05-18-agentic-framework-adoption-design.md](../specs/2026-05-18-agentic-framework-adoption-design.md)

---

## File structure

| File | Responsibility | Change |
|---|---|---|
| `services/deep_research.py` | W7 orchestrator: L0–L4 stages, progress callbacks, KMS write | **Modify** (rename rounds → L0–L4, add stages) |
| `services/dr_gates.py` | Two advisory L3 gates (citation, contradiction); `GateResult` dataclass; env-flag force-error path | **Create** |
| `services/notion_kb.py` | KMS writer | **Modify** — `kms_record_research_session` accepts optional `gate_override` kwarg appended to body |
| `tests/services/test_deep_research.py` | Renumber existing 4-round tests → 5-stage tests; add L0/L1/gates-fan-out assertions | **Modify** |
| `tests/services/test_dr_gates.py` | Gate unit tests (clean/dirty/infra-error paths) | **Create** |
| `tests/test_tools.py` | Schema-contract test for `deep_research` already exists at line 176 — verify still passes with new signature | **Verify** (no changes expected) |
| `prompts/tools.py` | `deep_research` tool description references "4단계"; update to "5단계 (L0~L4)" | **Modify** — description text only |

---

## Task ordering rationale

TDD discipline + frequent commits. Order builds bottom-up:
1. Data model (Tasks 1–2) — establish `GateResult` shape first so gate impls can use it.
2. Gates as standalone module (Tasks 3–4) — green by themselves before integration.
3. New L0/L1/L2 stages in `deep_research.py` (Tasks 5–8) — each behind its own test.
4. Wire gates into orchestrator (Task 9) + override path (Task 10).
5. Update tooling & tests (Tasks 11–12).
6. Manual verification (Task 13).

---

## Task 1: Add `GateResult` dataclass + new `ResearchResult.gates` field

**Files:**
- Modify: `services/deep_research.py:44-50` (`ResearchResult` dataclass — add `gates` field)
- Modify: `services/deep_research.py:32-50` (imports + new `GateResult` dataclass placeholder)

Note: `GateResult` will be re-imported from `services/dr_gates.py` once Task 2 creates that file. For Task 1 we add the field; the import resolves once Task 2 lands.

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_research_result_carries_gates_field():
    """ResearchResult must expose a `gates` field for L3 gate outcomes."""
    from services.deep_research import ResearchResult
    r = ResearchResult(synthesis="x")
    assert hasattr(r, "gates")
    assert r.gates == []  # default empty list
```

- [ ] **Step 2: Run test to verify it fails**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_research_result_carries_gates_field -v
```

Expected: FAIL with `AttributeError: 'ResearchResult' object has no attribute 'gates'`

- [ ] **Step 3: Add the field to `ResearchResult`**

In `services/deep_research.py`, modify the dataclass at lines 44-50:

```python
@dataclass
class ResearchResult:
    synthesis: str
    kms_page: Optional[Any] = None
    sources: list = field(default_factory=list)
    partial: bool = False
    error: Optional[str] = None
    gates: list = field(default_factory=list)  # NEW: list[GateResult] from L3
```

- [ ] **Step 4: Run test to verify it passes**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_research_result_carries_gates_field -v
```

Expected: PASS

- [ ] **Step 5: Run the full deep_research test file to confirm no regressions**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: all existing tests still PASS (6 of them).

- [ ] **Step 6: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): add ResearchResult.gates field for L3 gate outcomes"
```

---

## Task 2: Create `services/dr_gates.py` skeleton with `GateResult` dataclass + env-flag force-error path

**Files:**
- Create: `services/dr_gates.py`
- Test: `tests/services/test_dr_gates.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_dr_gates.py`:

```python
"""Tests for L3 advisory gates (citation, contradiction)."""

import os
import pytest


def test_gate_result_dataclass_shape():
    from services.dr_gates import GateResult
    g = GateResult(name="citation", passed=True, failures=[], error=None)
    assert g.name == "citation"
    assert g.passed is True
    assert g.failures == []
    assert g.error is None


def test_force_error_env_flag_returns_passed_true_with_error(monkeypatch):
    """KIMBISEO_DR_GATE_FORCE_ERROR=citation → citation_check returns passed=True + error set.

    Advisory contract: gate infra failure must NEVER block; the L4 KMS write proceeds.
    """
    monkeypatch.setenv("KIMBISEO_DR_GATE_FORCE_ERROR", "citation")
    from services.dr_gates import citation_check

    result = citation_check(findings="ignored", sources=[])
    assert result.passed is True
    assert result.error is not None
    assert "force_error" in result.error.lower()
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'services.dr_gates'`

- [ ] **Step 3: Create `services/dr_gates.py` with the minimal implementation**

```python
"""L3 advisory gates for W7 (Deep Research).

Per spec §3.4 / §5: gates are advisory. Two failure modes:
1. Evidence failure (e.g., unsourced claim) → passed=False; caller may block KMS write
2. Gate-infra failure (e.g., LLM down) → passed=True, error=<reason>; KMS write proceeds

Env-flag testing hook: set KIMBISEO_DR_GATE_FORCE_ERROR={citation|contradiction}
to force the named gate into the infra-error path. Used by tests + manual
verification §6.3 step 4.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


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
    # Real check lands in Task 3
    return GateResult(name="citation", passed=True, failures=[])


def contradiction_check(*, findings: str, sources: list) -> GateResult:
    """Surface conflicting evidence across sources."""
    if _is_forced_error("contradiction"):
        return GateResult(
            name="contradiction", passed=True, failures=[],
            error="force_error (KIMBISEO_DR_GATE_FORCE_ERROR=contradiction)",
        )
    # Real check lands in Task 4
    return GateResult(name="contradiction", passed=True, failures=[])
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: both tests PASS.

- [ ] **Step 5: Commit**

```
git add services/dr_gates.py tests/services/test_dr_gates.py
git commit -m "feat(dr_gates): GateResult dataclass + skeleton gates with force-error hook"
```

---

## Task 3: Implement `citation_check` — flag claims whose `(출처: domain)` references don't appear in sources

**Files:**
- Modify: `services/dr_gates.py::citation_check`
- Test: `tests/services/test_dr_gates.py` (append)

**Behavior:** `_round_synthesize` already emits "(출처: 도메인)" inline citations (see `services/deep_research.py:186`). The citation gate extracts every `(출처: ...)` token from `findings` and checks each named domain appears in at least one source URL. Unsourced domains → `passed=False` + `failures=[<unsourced domain>]`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/services/test_dr_gates.py`:

```python
def test_citation_check_passes_when_all_citations_have_sources():
    from services.dr_gates import citation_check
    findings = "BEMS 시장은 성장 중 (출처: example.com)"
    sources = [{"url": "https://example.com/article", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_citation_check_fails_when_citation_has_no_source():
    from services.dr_gates import citation_check
    findings = "사실 1 (출처: trusted.com). 사실 2 (출처: ghost.net)."
    sources = [{"url": "https://trusted.com/x", "title": "T"}]
    result = citation_check(findings=findings, sources=sources)
    assert result.passed is False
    assert "ghost.net" in result.failures
    assert result.error is None


def test_citation_check_empty_findings_passes():
    """Nothing to check → no failures (passed=True)."""
    from services.dr_gates import citation_check
    result = citation_check(findings="", sources=[])
    assert result.passed is True
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: `test_citation_check_fails_when_citation_has_no_source` FAILS (current stub returns passed=True unconditionally). The other two will pass even with the stub.

- [ ] **Step 3: Replace the stub `citation_check` in `services/dr_gates.py`**

```python
import re
from urllib.parse import urlparse

_CITATION_RE = re.compile(r"\(출처:\s*([^)]+?)\)")


def _domain_of(url: str) -> str:
    try:
        netloc = urlparse(url).netloc
        return netloc.lower().lstrip("www.")
    except Exception:
        return ""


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
        cited = m.group(1).strip().lower().lstrip("www.")
        if cited and cited not in source_domains:
            if cited not in unsourced:
                unsourced.append(cited)

    return GateResult(
        name="citation",
        passed=not unsourced,
        failures=unsourced,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: all citation tests PASS. Force-error test still PASS (no regression).

- [ ] **Step 5: Commit**

```
git add services/dr_gates.py tests/services/test_dr_gates.py
git commit -m "feat(dr_gates): citation_check flags claims with unsourced (출처:) tokens"
```

---

## Task 4: Implement `contradiction_check` — LLM-as-judge over findings + sources

**Files:**
- Modify: `services/dr_gates.py::contradiction_check`
- Test: `tests/services/test_dr_gates.py` (append)

**Behavior:** Make one Anthropic call (Sonnet, budget ≤1K output tokens per spec §9 risk #4). System prompt asks for conflicts in JSON: `{"conflicts": [{"summary": "...", "source_a": "url", "source_b": "url"}, ...]}`. Empty list → passed=True. Any LLM error → passed=True + error=str(e) (advisory contract).

- [ ] **Step 1: Write the failing tests**

Append to `tests/services/test_dr_gates.py`:

```python
def test_contradiction_check_passes_when_llm_returns_empty_conflicts(monkeypatch):
    """Clean findings → LLM returns {"conflicts":[]} → passed=True."""
    from services import dr_gates

    class _FakeResp:
        content = [type("B", (), {"text": '{"conflicts": []}'})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[{"url": "https://a.com"}])
    assert result.passed is True
    assert result.failures == []
    assert result.error is None


def test_contradiction_check_fails_with_conflicts_from_llm(monkeypatch):
    from services import dr_gates

    payload = (
        '{"conflicts": ['
        '{"summary": "Source A says X, Source B says not-X",'
        ' "source_a": "https://a.com", "source_b": "https://b.com"}]}'
    )

    class _FakeResp:
        content = [type("B", (), {"text": payload})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is False
    assert len(result.failures) == 1
    assert "Source A says X" in result.failures[0]


def test_contradiction_check_llm_error_returns_passed_true_with_error(monkeypatch):
    """Advisory contract — LLM failure does NOT block."""
    from services import dr_gates

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("network down")

    monkeypatch.setattr(dr_gates, "_get_anthropic_client", lambda: _FakeClient())
    result = dr_gates.contradiction_check(findings="x", sources=[])
    assert result.passed is True  # ← advisory: do not block
    assert result.error is not None
    assert "network down" in result.error
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: the three new contradiction tests FAIL (current stub returns passed=True with no LLM call).

- [ ] **Step 3: Replace the stub `contradiction_check` in `services/dr_gates.py`**

Add at module top:

```python
import json

_anthropic_client = None


def _get_anthropic_client():
    """Lazy singleton — patched by tests."""
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client
```

Replace `contradiction_check`:

```python
_CONTRADICTION_SYSTEM = (
    "You are an evidence reviewer. Given a set of findings and source URLs, "
    "identify direct contradictions between sources. Respond with strict JSON: "
    '{"conflicts": [{"summary": "...", "source_a": "<url>", "source_b": "<url>"}, ...]}. '
    "If no contradictions, return {\"conflicts\": []}. Do not include any other text."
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
        f"{(s.get('snippet') if isinstance(s, dict) else getattr(s, 'snippet', ''))[:300]}"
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
        raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_dr_gates.py -v
```

Expected: all 7 gate tests PASS.

- [ ] **Step 5: Commit**

```
git add services/dr_gates.py tests/services/test_dr_gates.py
git commit -m "feat(dr_gates): contradiction_check via LLM-as-judge with advisory error handling"
```

---

## Task 5: Add L0 `_decompose_query` stage to `deep_research.py`

**Files:**
- Modify: `services/deep_research.py` (insert `_decompose_query` after `_round_broad_search`; keep `_round_broad_search` for now — Task 7 wires it as part of L2)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:** Single LLM call returning a JSON list of 1–5 sub-questions. If LLM returns 0 or 1, fallback path: return `[query]` (legacy single-query behavior per spec §5).

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_decompose_query_returns_subquestion_list(monkeypatch):
    """L0 decomposes a question into a 1–5 element sub-question list."""
    from services import deep_research

    class _FakeResp:
        content = [type("B", (), {"text": '["sub_q_1", "sub_q_2", "sub_q_3"]'})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("BEMS 시장 동향")
    assert isinstance(sub_qs, list)
    assert sub_qs == ["sub_q_1", "sub_q_2", "sub_q_3"]


def test_decompose_query_falls_back_to_single_q_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("nope")

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("BEMS")
    assert sub_qs == ["BEMS"]


def test_decompose_query_caps_at_five_subquestions(monkeypatch):
    """Risk #1 mitigation: cap sub-questions at 5 to prevent latency balloon."""
    from services import deep_research

    payload = '["q1", "q2", "q3", "q4", "q5", "q6", "q7"]'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("x")
    assert len(sub_qs) == 5
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_decompose_query_returns_subquestion_list -v
```

Expected: FAIL with `AttributeError: module 'services.deep_research' has no attribute '_decompose_query'`

- [ ] **Step 3: Implement `_decompose_query` + lazy Anthropic client in `services/deep_research.py`**

Add near the top of the file (after `WALL_CLOCK_CAP_SECONDS = 300`):

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 3 new L0 tests PASS; 6 existing round-tests still PASS.

- [ ] **Step 5: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): L0 _decompose_query with fallback + 5-sub-q cap"
```

---

## Task 6: Add L1 `_plan_research` stage

**Files:**
- Modify: `services/deep_research.py` (insert `_plan_research` after `_decompose_query`)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:** One LLM call. Input: sub-question list. Output: `dict[sub_q, list[search_query]]`. Fallback: if LLM fails or returns unexpected shape, return `{sub_q: [sub_q] for sub_q in sub_qs}` (use each sub-q itself as its sole search query).

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_plan_research_returns_queries_per_subquestion(monkeypatch):
    from services import deep_research

    payload = '{"sq1": ["q1a", "q1b"], "sq2": ["q2a"]}'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    plan = deep_research._plan_research(["sq1", "sq2"])
    assert plan == {"sq1": ["q1a", "q1b"], "sq2": ["q2a"]}


def test_plan_research_falls_back_to_identity_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("down")
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    plan = deep_research._plan_research(["sq1", "sq2"])
    assert plan == {"sq1": ["sq1"], "sq2": ["sq2"]}
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_plan_research_returns_queries_per_subquestion -v
```

Expected: FAIL with AttributeError.

- [ ] **Step 3: Implement `_plan_research` in `services/deep_research.py`**

Add after `_decompose_query`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 2 new L1 tests PASS; everything else still PASS.

- [ ] **Step 5: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): L1 _plan_research with identity fallback"
```

---

## Task 7: Refactor L2 — extract `_retrieve` (per sub-q) for parallel fan-out

**Files:**
- Modify: `services/deep_research.py` (add `_retrieve` + `_evaluate_sources` + `_detect_gaps`; keep `_round_broad_search` as a deprecation alias for the existing tests)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:** `_retrieve(sub_q, search_qs)` runs `web_search.web_search(sq)` for each search query, returning a flat list of hits. Called inside `ThreadPoolExecutor(max_workers=3)`.

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_retrieve_aggregates_hits_across_search_queries(monkeypatch):
    from services import deep_research, web_search

    captured = []
    def fake_search(q, max_results=12, **kw):
        captured.append(q)
        return [{"url": f"u-{q}", "title": q, "snippet": "s"}]
    monkeypatch.setattr(web_search, "web_search", fake_search)

    hits = deep_research._retrieve("sub_q", ["query_a", "query_b"])
    assert len(hits) == 2
    assert captured == ["query_a", "query_b"]


def test_retrieve_skips_failing_subqueries(monkeypatch):
    """One failing query must not crash the whole sub-q retrieval."""
    from services import deep_research, web_search

    def fake_search(q, max_results=12, **kw):
        if q == "bad":
            raise RuntimeError("search api down")
        return [{"url": "u", "title": q, "snippet": "s"}]
    monkeypatch.setattr(web_search, "web_search", fake_search)

    hits = deep_research._retrieve("sq", ["bad", "good"])
    assert len(hits) == 1
    assert hits[0]["title"] == "good"


def test_l2_fan_out_uses_thread_pool_with_max_3_workers(monkeypatch):
    """L2 _l2_fan_out wraps _retrieve in ThreadPoolExecutor(max_workers=3)."""
    from services import deep_research

    calls = []
    def fake_retrieve(sq, qs):
        calls.append(sq)
        return [{"url": f"u-{sq}", "title": sq, "snippet": ""}]
    monkeypatch.setattr(deep_research, "_retrieve", fake_retrieve)

    plan = {"sq1": ["q1"], "sq2": ["q2"], "sq3": ["q3"]}
    all_hits = deep_research._l2_fan_out(plan)
    assert len(all_hits) == 3
    assert set(calls) == {"sq1", "sq2", "sq3"}
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_retrieve_aggregates_hits_across_search_queries -v
```

Expected: FAIL with AttributeError.

- [ ] **Step 3: Implement `_retrieve` + `_l2_fan_out` in `services/deep_research.py`**

Add after `_plan_research`:

```python
import concurrent.futures as _cf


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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 3 new L2 tests PASS.

- [ ] **Step 5: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): L2 _retrieve + _l2_fan_out (ThreadPoolExecutor max=3)"
```

---

## Task 8: Add `_detect_gaps` (optional one-shot re-search trigger)

**Files:**
- Modify: `services/deep_research.py` (add `_detect_gaps`)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:** LLM call: given findings + sub-question list, return JSON `{"gaps": ["sub_q_x"]}` listing sub-questions with weak evidence. Caller uses the gap list to re-trigger `_l2_fan_out` for those sub-qs only (one retry). If LLM fails → `{"gaps": []}` (advisory).

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_detect_gaps_returns_subq_list_with_weak_evidence(monkeypatch):
    from services import deep_research

    payload = '{"gaps": ["sq2"]}'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    gaps = deep_research._detect_gaps(findings="...", sub_qs=["sq1", "sq2"])
    assert gaps == ["sq2"]


def test_detect_gaps_returns_empty_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("down")
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    gaps = deep_research._detect_gaps(findings="x", sub_qs=["sq1"])
    assert gaps == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_detect_gaps_returns_subq_list_with_weak_evidence -v
```

Expected: FAIL with AttributeError.

- [ ] **Step 3: Implement `_detect_gaps`**

Add to `services/deep_research.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 2 new gap tests PASS.

- [ ] **Step 5: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): L2 _detect_gaps for one-shot re-search trigger"
```

---

## Task 9: Wire L3 gates into orchestrator (call after synthesize, store in `ResearchResult.gates`)

**Files:**
- Modify: `services/deep_research.py::deep_research` (call gates after synthesis, before KMS write)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:** After `_round_synthesize` produces `synthesis`, call `dr_gates.citation_check` and `dr_gates.contradiction_check` in series. Store results in `ResearchResult.gates`. **In this task, gate failures do NOT block the KMS write yet** (preserves current behavior). Task 10 adds the blocking + override.

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_deep_research.py`:

```python
def test_gates_run_after_synthesis_and_result_stores_outcomes(monkeypatch):
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis output")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())

    captured_gates = []
    def fake_cite(*, findings, sources):
        g = dr_gates.GateResult(name="citation", passed=True, failures=[])
        captured_gates.append(g)
        return g
    def fake_contra(*, findings, sources):
        g = dr_gates.GateResult(name="contradiction", passed=True, failures=[])
        captured_gates.append(g)
        return g
    monkeypatch.setattr(dr_gates, "citation_check", fake_cite)
    monkeypatch.setattr(dr_gates, "contradiction_check", fake_contra)

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(result.gates) == 2
    assert result.gates[0].name == "citation"
    assert result.gates[1].name == "contradiction"
```

- [ ] **Step 2: Run test to verify it fails**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py::test_gates_run_after_synthesis_and_result_stores_outcomes -v
```

Expected: FAIL — `len(result.gates) == 2` fails because gates are never invoked yet.

- [ ] **Step 3: Wire gates into `deep_research()`**

In `services/deep_research.py`, modify the `deep_research` function. Add import at top:

```python
from services import dr_gates as _dr_gates_mod
```

Inside `deep_research(...)`, between Round 3 (synthesize) and Round 4 (capture_to_kms), insert:

```python
    # L3 — advisory gates (run regardless of partial; record results)
    gate_results: list = []
    if synthesis:
        gate_results.append(
            _dr_gates_mod.citation_check(findings=synthesis, sources=sources)
        )
        gate_results.append(
            _dr_gates_mod.contradiction_check(findings=synthesis, sources=sources)
        )
```

At the bottom of `deep_research`, add `gates=gate_results` to the `ResearchResult(...)` construction.

- [ ] **Step 4: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: new gate-wiring test PASSES; all existing tests still PASS (gates are no-ops by default in the stub patches).

- [ ] **Step 5: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(deep_research): wire L3 gates into orchestrator (non-blocking, results stored)"
```

---

## Task 10: Add gate-block + override path

**Files:**
- Modify: `services/deep_research.py::deep_research` (skip KMS write on evidence-failure unless override flag set)
- Modify: `services/notion_kb.py::kms_record_research_session` (accept optional `gate_override` kwarg, append note to body)
- Test: `tests/services/test_deep_research.py` (append)

**Behavior:**
- If any gate has `passed=False AND error is None` (evidence failure, not infra failure) → skip KMS write; set `result.partial=True` and `result.error="gate_block:<gate_name>"`.
- Caller passes `ctx["gate_override"]=True` to force write past gate failure (the `[강제 기록]` Block Kit button hook).
- `kms_record_research_session(...)` gets new kwarg `gate_override: Optional[list[str]]=None` — when set, append "## Gate Override\nOverridden gates: <names>\n" to the page body.

- [ ] **Step 1: Write the failing tests**

Append to `tests/services/test_deep_research.py`:

```python
def test_evidence_gate_failure_blocks_kms_write(monkeypatch):
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "stuff (출처: ghost.net)")

    kms_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: kms_calls.append(kw) or MagicMock())
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=False,
                                                        failures=["ghost.net"]))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(kms_calls) == 0
    assert result.partial is True
    assert result.error and "gate_block" in result.error
    assert result.kms_page is None


def test_gate_infra_error_does_NOT_block_kms_write(monkeypatch):
    """Advisory contract — gate-LLM error is non-blocking."""
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    kms_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: kms_calls.append(kw) or MagicMock())
    # Gate returns passed=False BUT with error set → treat as advisory pass
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=False,
                                                        failures=[], error="LLM down"))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(kms_calls) == 1  # KMS write happened despite gate "failure"
    assert result.kms_page is not None


def test_gate_override_in_ctx_forces_kms_write(monkeypatch):
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    capture_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: capture_calls.append(kw) or MagicMock())
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=False,
                                                        failures=["ghost.net"]))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1", "gate_override": True},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(capture_calls) == 1
    assert "gate_override" in capture_calls[0]
    assert capture_calls[0]["gate_override"] == ["citation"]
    assert result.kms_page is not None
```

- [ ] **Step 2: Run tests to verify they fail**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 3 new tests FAIL — current orchestrator always writes to KMS regardless of gates.

- [ ] **Step 3: Add gate-block logic to `deep_research()`**

In `services/deep_research.py`, after the L3 gate-result collection (added in Task 9), insert:

```python
    # Identify evidence failures (passed=False AND error is None — gate ran, evidence is bad)
    evidence_failures = [g for g in gate_results if not g.passed and g.error is None]
    override = bool(ctx.get("gate_override"))

    kms_page = None
    if evidence_failures and not override:
        # Block KMS write; surface failure
        partial = True
        err = err or f"gate_block:{','.join(g.name for g in evidence_failures)}"
    else:
        # Either gates passed, or user overrode the block
        progress_callback(
            ProgressUpdate(
                round_num=5, total=5,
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
```

Remove the original Round 4 block (lines ~106-127 of the existing file) that always called `_round_capture_to_kms` — it's now inside the `else` branch above.

- [ ] **Step 4: Update `_round_capture_to_kms` signature**

Modify `_round_capture_to_kms` in `services/deep_research.py` (lines ~211-261 in current file) to accept and pass `gate_override`:

```python
def _round_capture_to_kms(
    *,
    query: str,
    synthesis: str,
    sources: list,
    kms_cross_ref: list,
    ctx: dict,
    tier: str,
    partial: bool,
    gate_override: list[str] | None = None,   # NEW
) -> Any:
    # ... existing body unchanged until the return ...
    return notion_kb.kms_record_research_session(
        name=name,
        query=query,
        tier=tier,
        inputs=inputs,
        triggered_by=ctx.get("user_id", ""),
        sources=source_dicts,
        raw_notes_md=synthesis,
        original_link=ctx.get("thread_url", ""),
        gate_override=gate_override,   # NEW
    )
```

- [ ] **Step 5: Update `kms_record_research_session` in `services/notion_kb.py`**

Add `gate_override: list[str] | None = None` to the function signature. Append to the body markdown when set:

```python
if gate_override:
    raw_notes_md = (raw_notes_md or "") + (
        f"\n\n## Gate Override\n"
        f"Overridden gates: {', '.join(gate_override)}\n"
        f"Overridden by: {triggered_by or '(unknown)'}\n"
    )
```

Place this block immediately before the existing payload-building code so the override note is included in the page body.

- [ ] **Step 6: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py tests/services/test_dr_gates.py -v
```

Expected: all gate-block + override tests PASS; all existing tests still PASS.

- [ ] **Step 7: Add a schema-contract check in `tests/services/test_notion_kb_kms.py`**

Append to `tests/services/test_notion_kb_kms.py` (read existing tests first to follow style):

```python
def test_kms_record_research_session_accepts_gate_override_kwarg():
    """Phase C contract: gate_override is an accepted kwarg."""
    import inspect
    from services.notion_kb import kms_record_research_session
    sig = inspect.signature(kms_record_research_session)
    assert "gate_override" in sig.parameters
```

- [ ] **Step 8: Run the full suite**

```
.venv/Scripts/python.exe -m pytest -q
```

Expected: all PASS (or only pre-existing skips).

- [ ] **Step 9: Commit**

```
git add services/deep_research.py services/notion_kb.py tests/services/test_deep_research.py tests/services/test_notion_kb_kms.py
git commit -m "feat(deep_research): L3 gates block KMS write on evidence-fail; [강제 기록] override path"
```

---

## Task 11: Update progress callbacks 4 → 5 stages

**Files:**
- Modify: `services/deep_research.py::deep_research` (renumber progress callbacks)
- Modify: `tests/services/test_deep_research.py::test_dr_b_runs_four_rounds_with_progress_callbacks` (renumber assertions)

**Behavior:** Replace the current 4 progress callbacks with 5: L0 질문 분해 / L1 조사 계획 / L2 병렬 조사 / L3 인용·모순 검증 / L4 KMS 기록.

- [ ] **Step 1: Update the progress callbacks inside `deep_research(...)`**

Replace the existing `progress_callback(ProgressUpdate(round_num=1, total=4, ...))` and following 3 callbacks with:

```python
    progress_callback(ProgressUpdate(round_num=1, total=5, status="질문 분해"))
    # ... L0 _decompose_query ...

    progress_callback(ProgressUpdate(round_num=2, total=5, status="조사 계획 수립"))
    # ... L1 _plan_research ...

    progress_callback(ProgressUpdate(round_num=3, total=5, status="병렬 조사"))
    # ... L2 fan-out, synthesize, gaps ...

    progress_callback(ProgressUpdate(round_num=4, total=5, status="인용·모순 검증"))
    # ... L3 gates ...

    # round_num=5 is emitted only when KMS write actually happens (see Task 10)
```

The existing `progress_callback(... round_num=4, status="캡처 및 KMS 기록")` becomes `round_num=5, total=5` and was already added to Task 10.

- [ ] **Step 2: Rename the existing test for the new stage count**

In `tests/services/test_deep_research.py`, rename:

```python
def test_dr_b_runs_four_rounds_with_progress_callbacks(monkeypatch):
```

to:

```python
def test_dr_w7_runs_five_stages_with_progress_callbacks(monkeypatch):
```

Update the assertions:

```python
    assert len(progress_calls) == 5
    assert progress_calls[0].round_num == 1
    assert progress_calls[0].total == 5
    assert progress_calls[4].round_num == 5
```

Note: the test patches `_round_broad_search`, `_round_deep_fetch`, `_round_synthesize`, `_round_capture_to_kms`. After Task 11, the orchestrator no longer calls `_round_broad_search` and `_round_deep_fetch` directly — it calls `_decompose_query` / `_plan_research` / `_l2_fan_out`. Update the test's monkeypatches:

```python
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [{"url": "u1", "title": "t1", "snippet": "s1"}])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis output")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: fake_page)
    # gates default to no-op pass via dr_gates patches if needed
```

- [ ] **Step 3: Run tests to verify they pass**

```
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: renamed test passes; other tests still pass (they may need similar monkeypatch updates — fix them inline if they break).

- [ ] **Step 4: Commit**

```
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "refactor(deep_research): 4-round progress callbacks → 5-stage (L0–L4)"
```

---

## Task 12: Update tool registration description in `prompts/tools.py`

**Files:**
- Modify: `prompts/tools.py:370-415` (the `deep_research` tool registration; description references "4단계")

- [ ] **Step 1: Read the existing tool registration**

```
.venv/Scripts/python.exe -c "from prompts.tools import NOTION_TOOLS; print([t for t in NOTION_TOOLS if t['name']=='deep_research'][0])"
```

Confirms the current shape.

- [ ] **Step 2: Update the description text**

In `prompts/tools.py`, replace:

```python
            "4단계 (광범위 검색 → 핵심 소스 심층 조사 → 종합 분석 → KMS 기록) "
            "로 진행되며, 단계별 진행 상황이 Slack 스레드에 표시됩니다. "
```

with:

```python
            "5단계 L0~L4 파이프라인 (질문 분해 → 조사 계획 → 병렬 조사·종합 → 인용·모순 검증 → KMS 기록) "
            "로 진행되며, 단계별 진행 상황이 Slack 스레드에 표시됩니다. "
            "L3 검증에서 인용 오류 또는 출처 모순이 발견되면 KMS 기록 전에 사용자에게 [강제 기록] 옵션을 제시합니다. "
```

- [ ] **Step 3: Verify the schema-contract test still passes**

```
.venv/Scripts/python.exe -m pytest tests/test_tools.py::test_deep_research_schema_matches_function_signature -v
```

Expected: PASS (description-only change does not affect the required-fields contract).

- [ ] **Step 4: Commit**

```
git add prompts/tools.py
git commit -m "docs(tools): deep_research description reflects 5-stage L0–L4 pipeline + gate override"
```

---

## Task 13: Update `tests/integration/test_flywheel_e2e.py` — same KMS-page shape contract

**Files:**
- Read: `tests/integration/test_flywheel_e2e.py`
- Modify: add one assertion that `Source` field remains `"Slack"` post-refactor

- [ ] **Step 1: Read the existing integration test**

```
.venv/Scripts/python.exe -m pytest tests/integration/test_flywheel_e2e.py -v --collect-only
```

Look at the test list. Identify the test that runs an end-to-end `deep_research` call.

- [ ] **Step 2: Add a regression assertion**

In `tests/integration/test_flywheel_e2e.py`, in the end-to-end test, after the `deep_research(...)` call assertions, add:

```python
    # Phase C regression check: KMS page still has Source=Slack, AI Summary blank
    assert result.kms_page is not None
    kms_call = captured_kms_kwargs[-1]  # adapt to the existing capture pattern
    # The exact property check depends on how kms_record_research_session is mocked in this test —
    # adapt to inspect the `properties` dict or the kwargs that drive it.
```

(Read the actual test before writing; adapt the assertion to whatever capture pattern is already in place. If the test mocks at the `notion_kb` level, capture the `payload_builder.build_research_session_payload` output instead.)

- [ ] **Step 3: Run tests**

```
.venv/Scripts/python.exe -m pytest tests/integration/test_flywheel_e2e.py -v
```

Expected: all PASS.

- [ ] **Step 4: Commit**

```
git add tests/integration/test_flywheel_e2e.py
git commit -m "test(flywheel): assert Source=Slack invariant survives W7 L0–L4 refactor"
```

---

## Task 14: Manual verification (per spec §6.3)

**Pre-req:** flywheel pause is complete; Bot is deployable to the local Fly.io / Slack staging surface.

- [ ] **Step 1: Verify clean-sources path**

In Slack DM with the bot, ask: `/김비서 research BEMS 시장 동향 2026`

Expected: 5 progress cards (질문 분해 / 조사 계획 / 병렬 조사 / 인용·모순 검증 / KMS 기록). Final card has `[KMS 페이지 보기]` button. Notion KMS DB shows new page with `Source: Slack`, AI Summary blank, body containing `# Sources` + `# Raw Notes`.

- [ ] **Step 2: Verify dirty-citation path**

Construct a query likely to produce conflicting public sources (e.g., `2024년 BEMS 시장 규모` — sources usually disagree).

Expected: gate fails at L3 stage 4; `[강제 기록]` button appears alongside failure card listing the bad citation domains. Click `[강제 기록]`; KMS page is created with `## Gate Override\nOverridden gates: citation\n` in body.

- [ ] **Step 3: Verify gate-infra-failure does NOT block**

In the bot env, set `KIMBISEO_DR_GATE_FORCE_ERROR=citation` and restart the bot. Re-run the clean-sources query.

Expected: gate stage runs, returns `passed=True` with error logged; KMS write happens normally. The `gates` field on the result shows `error` populated for the citation gate. Unset the env var and restart.

- [ ] **Step 4: Confirm pre-refactor parity**

Run the same query twice — once against the pre-Phase-C branch (or against a checkpoint commit before Task 1) and once against the post-refactor HEAD. The KMS page body should have the same `# Sources` + `# Raw Notes` structure. Title prefix unchanged (`[Research]` or `[Deep Research]`). Source field unchanged.

- [ ] **Step 5: Report verification result**

If steps 1–4 all pass, Phase C is complete. Tag the commit:

```
git tag -a phase-c-w7-refactor -m "W7 deep_research L0–L4 refactor complete; spec §6.3 verification passed"
```

If any step fails, Phase D does NOT start. File a follow-up issue, do not advance.

---

## Self-Review Checklist (executed inline 2026-05-18)

1. **Spec coverage:**
   - §3.4 component boundaries → Tasks 5–10 implement each layer
   - §4 data flow steps 1–7 → Tasks 5/6/7/8/9/10/11 map 1:1
   - §5 error-handling rows → Task 9 stores gates; Task 10 implements evidence-block + override; Task 8 implements gap-detection fallback; force-error env-flag in Task 2
   - §6.1 test files → Tasks 2/3/4 create `test_dr_gates.py`; Tasks 5–10 extend `test_deep_research.py`
   - §6.2 existing test renames → Task 11
   - §6.3 manual verification → Task 14
   - §9 risks: #1 (sub-q cap) addressed in Task 5 step 3; #2 (rate limits) handled by `max_workers=3` in Task 7; #3 (override surfacing) Task 10; #4 (gate cost cap) Task 4 (`max_tokens=1000`); #5 (regression) Task 13; #6 (pause cancels work) acknowledged in execution gate

2. **Placeholder scan:** No "TBD", "TODO", or vague requirements. Every step has either code, a test, an exact command, or a verification action.

3. **Type consistency:** `GateResult` defined in Task 2 (name, passed, failures, error); referenced consistently in Tasks 3–10. `_l2_fan_out` defined in Task 7; consumed in Task 11. `gate_override` kwarg introduced in Task 10 and threaded through `_round_capture_to_kms` + `kms_record_research_session` consistently.

4. **Ambiguity check:**
   - Resolved: when `passed=False AND error=None` → evidence failure (block); when `passed=False AND error is set` → infra failure (do not block). Test cases pin both paths.
   - Resolved: progress callback count is 5, with stage 5 emitted only when KMS write actually fires (per Task 10).

No remaining issues. Plan is ready.

---

## Execution Notes

- **DO NOT start Task 1 until** the user confirms the flywheel usage pause is complete. The pause is the empirical-signal infrastructure; bypassing it repeats the original product-redefinition mistake.
- **Commit cadence:** one commit per task. Total: 14 commits + 1 tag. Each commit is independently revertable.
- **Branch:** create a feature branch off `dev` named `phase-c/w7-l0-l4-refactor` for Task 1; rebase onto `dev` before merge.
- **Failure recovery:** if any test step fails, do NOT advance. Diagnose, fix, re-run; only commit when green.
