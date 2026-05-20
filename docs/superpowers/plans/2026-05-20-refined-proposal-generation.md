# Refined Proposal Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add scaffold-based structure to Chapter 3 proposal generation, classify RFPs to choose scaffold defaults, and add a PowerPoint delivery surface — all additive to the existing `/propose` pipeline.

**Architecture:** Five pure Markdown-emitting scaffold renderers (`proposal_scaffolds.py`) feed canonical examples into the draft prompt; an LLM-returned `proposal_class` flows extractor → outline; the citation linter learns an explicit-placeholder grammar; a new `pptx_writer.py` renders the existing `ProposalDocument` model to `.pptx`. No change to the `ProposalDocument` contract or the DOCX/PDF/HWPX writers.

**Tech Stack:** Python 3.11, `python-pptx`, `python-docx`, Anthropic SDK, pytest. Windows host — run via `.venv/Scripts/python.exe`.

**Reference spec:** [docs/superpowers/specs/2026-05-20-refined-proposal-generation-design.md](../specs/2026-05-20-refined-proposal-generation-design.md)

---

## Conventions for every task

- **Test gate:** every test file starts with the dormant-feature skip used across the RFP suite:
  ```python
  import os
  import pytest
  pytestmark = pytest.mark.skipif(
      not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
      reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
  )
  ```
- **Run tests** (PowerShell): prefix the env var so the gated tests actually execute:
  ```powershell
  $env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest <path> -v
  ```
- **Full suite:** `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`
- Never use `importlib.reload` in tests — use `monkeypatch.setattr` on module attributes (CLAUDE.md test-pollution discipline).

## File Structure

**Create:**
- `services/proposal_scaffolds.py` — 5 scaffold renderers + dataclasses + registry + `all_scaffold_examples()`. One responsibility: turn structured analytical data into canonical Ch03 Markdown.
- `services/pptx_writer.py` — `ProposalDocument` → `.pptx`. Parallel to `docx_writer.py`.
- `tests/services/test_proposal_scaffolds.py` — unit tests for the renderers.
- `tests/services/test_pptx_writer_build_document.py` — PPTX writer round-trip tests.
- `tests/services/test_propose_pipeline_scaffolds.py` — prompt-file contract tests + pipeline behavior tests (self-contained mocks).
- `tests/test_citation_lint.py` — linter placeholder-grammar tests.

**Modify:**
- `skills/propose/references/rfp-extractor-prompt.md` — add `proposal_class` to the schema.
- `skills/propose/references/outline-prompt.md` — rewrite: `{single_brace}` placeholders, `subsections[]` + `scaffold_type`, `{proposal_class}` slot.
- `skills/propose/references/draft-prompt.md` — rewrite: `{scaffold_examples}` slot, scaffold-conditional rules, cross-reference vocabulary.
- `skills/propose/scripts/citation_lint.py` — explicit-placeholder grammar.
- `services/propose_pipeline.py` — `_generate_outline` (class threading), `_expand_draft` (scaffold-example injection), `_compose_via_document` + `_VALID_FORMATS` + `_format_label` (PPTX dispatch), imports.

**Checkpoint:** Tasks 1–12 complete the DOCX-pipeline refinement — a shippable improvement on their own. Tasks 13–16 add the independent PPTX subsystem. A reviewer may stop and integrate after Task 12.

---

## Task 1: Scaffold module skeleton + `render_trinity`

**Files:**
- Create: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_proposal_scaffolds.py`:

```python
"""Tests for services.proposal_scaffolds — Ch03 analytical scaffold renderers."""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services import proposal_scaffolds as ps
from services.proposal_document import ParagraphBlock, TableBlock, to_korean_hierarchy


def test_render_trinity_has_three_labels_and_details():
    out = ps.render_trinity("목표 문장", ["내용1", "내용2"], ["방법1"])
    assert "- 과업목표" in out
    assert "- 주요내용" in out
    assert "- 추진방법" in out
    assert "  - 목표 문장" in out
    assert "  - 내용1" in out
    assert "  - 방법1" in out


def test_render_trinity_empty_input_degrades_not_raises():
    out = ps.render_trinity("", [], [])
    assert "[확인 필요]" in out


def test_render_trinity_survives_to_korean_hierarchy():
    blocks = to_korean_hierarchy(ps.render_trinity("목표", ["내용1"], ["방법1"]))
    markers = [b.marker for b in blocks if isinstance(b, ParagraphBlock)]
    assert "n" in markers   # label lines → level-1 ■ marker
    assert "Ÿ" in markers   # detail lines → level-2 marker
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'services.proposal_scaffolds'`

- [ ] **Step 3: Write minimal implementation**

Create `services/proposal_scaffolds.py`:

```python
"""Workstream D — analytical scaffold renderers for Ch03 (용역추진전략).

A Gold-Standard Korean public-RFP body is not free prose — it repeats a small
set of rigid analytical scaffolds: the 과업목표/주요내용/추진방법 trinity,
Phase I/II/III roadmaps, SWOT+PEST grids, 해외 벤치마크 comparison tables, and
정량 기여도 산식 boxes.

Each renderer here is a pure function (structured data → Markdown). The emitted
Markdown uses only `-` bullets and `| ... |` tables, both of which already
survive ``proposal_document.to_korean_hierarchy`` — so the DOCX/PDF/HWPX
writers need no change. The pipeline injects ``all_scaffold_examples()`` into
the draft prompt so the drafting LLM emits Ch03 body Markdown in these shapes.

See docs/superpowers/specs/2026-05-20-refined-proposal-generation-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_MISSING = "[확인 필요]"


# Mirrors proposal_data._md_table — duplicated (4 lines) to keep this module
# free of cross-module private imports.
def _md_table(header: list[str], rows: list[list[str]]) -> str:
    head = "| " + " | ".join(header) + " |"
    sep = "|" + "|".join(["---"] * len(header)) + "|"
    body = "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in rows)
    return "\n".join([head, sep, body]) if body else "\n".join([head, sep])


def _joined(items: list[str]) -> str:
    return " / ".join(items) if items else _MISSING


# ---------------------------------------------------------------------------
# Scaffold 1 — 과업목표 / 주요내용 / 추진방법 trinity
# ---------------------------------------------------------------------------


def render_trinity(goal: str, content: list[str], method: list[str]) -> str:
    """The canonical Ch03 sub-task scaffold.

    Emits a 3-part bullet block: label lines are level-1 bullets (the ■ marker
    in the writers); detail lines nest one level.
    """
    lines: list[str] = ["- 과업목표", f"  - {goal or _MISSING}", "- 주요내용"]
    for item in content or [_MISSING]:
        lines.append(f"  - {item}")
    lines.append("- 추진방법")
    for item in method or [_MISSING]:
        lines.append(f"  - {item}")
    return "\n".join(lines)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -v`
Expected: PASS — 3 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add proposal_scaffolds module with render_trinity"
```

---

## Task 2: `Phase` dataclass + `render_phase_roadmap`

**Files:**
- Modify: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_proposal_scaffolds.py`:

```python
def test_render_phase_roadmap_columns_are_phases():
    phases = [
        ps.Phase(label="Phase I", goal="역량 강화", tasks=["교육", "DB화"]),
        ps.Phase(label="Phase II", goal="제도 개편", tasks=["연계"]),
    ]
    out = ps.render_phase_roadmap("체계적 이행", phases)
    assert "비전: 체계적 이행" in out
    assert "Phase I" in out and "Phase II" in out
    assert "전략목표" in out and "전략과제" in out
    assert "교육 / DB화" in out


def test_render_phase_roadmap_table_parses_as_table_block():
    md = ps.render_phase_roadmap("비전 문장", [ps.Phase("P1", "목표1", ["과제1"])])
    blocks = to_korean_hierarchy(md)
    assert any(isinstance(b, TableBlock) for b in blocks)


def test_render_phase_roadmap_empty_phases_degrades():
    out = ps.render_phase_roadmap("비전", [])
    assert "[확인 필요]" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k phase_roadmap -v`
Expected: FAIL — `AttributeError: module 'services.proposal_scaffolds' has no attribute 'Phase'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/proposal_scaffolds.py`:

```python
# ---------------------------------------------------------------------------
# Scaffold 2 — Phase I/II/III 중장기 로드맵
# ---------------------------------------------------------------------------


@dataclass
class Phase:
    """One column of a Phase I/II/III roadmap."""

    label: str  # e.g. "Phase I (’25)"
    goal: str  # 전략목표 for this phase
    tasks: list[str] = field(default_factory=list)  # 전략과제


def render_phase_roadmap(vision: str, phases: list[Phase]) -> str:
    """중장기 로드맵 — a vision line + a 전략목표/전략과제 × phase matrix.

    SDMI 제안서 p.61 form. The table columns are the phases; the rows are
    전략목표 then 전략과제.
    """
    phases = phases or [Phase(label=_MISSING, goal=_MISSING, tasks=[])]
    header = ["구분"] + [p.label for p in phases]
    goal_row = ["전략목표"] + [p.goal or _MISSING for p in phases]
    task_row = ["전략과제"] + [_joined(p.tasks) for p in phases]
    table = _md_table(header, [goal_row, task_row])
    return f"비전: {vision or _MISSING}\n\n{table}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k phase_roadmap -v`
Expected: PASS — 3 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add render_phase_roadmap scaffold"
```

---

## Task 3: `BenchmarkRow` dataclass + `render_benchmark_table`

**Files:**
- Modify: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_proposal_scaffolds.py`:

```python
def test_render_benchmark_table_has_four_columns():
    rows = [
        ps.BenchmarkRow("독일", "산업부문 자발적협약", "원단위 목표", "보정 방법론"),
        ps.BenchmarkRow("영국", "기후변화협약(CCA)", "2년 단위 목표", "패널티 구조"),
    ]
    out = ps.render_benchmark_table(rows)
    for col in ("국가", "제도·정책명", "주요내용", "벤치마킹 요소"):
        assert col in out
    assert "독일" in out and "기후변화협약(CCA)" in out


def test_render_benchmark_table_empty_degrades():
    out = ps.render_benchmark_table([])
    assert "[확인 필요]" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k benchmark -v`
Expected: FAIL — `AttributeError: module 'services.proposal_scaffolds' has no attribute 'BenchmarkRow'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/proposal_scaffolds.py`:

```python
# ---------------------------------------------------------------------------
# Scaffold 3 — 해외 벤치마크 비교표
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkRow:
    country: str
    system_name: str
    summary: str
    benchmark_point: str


def render_benchmark_table(rows: list[BenchmarkRow]) -> str:
    """해외 벤치마크 비교표 — 국가 / 제도·정책명 / 주요내용 / 벤치마킹 요소.

    SDMI 제안서 p.52-53 form.
    """
    rows = rows or [BenchmarkRow(_MISSING, _MISSING, _MISSING, _MISSING)]
    header = ["국가", "제도·정책명", "주요내용", "벤치마킹 요소"]
    body = [[r.country, r.system_name, r.summary, r.benchmark_point] for r in rows]
    return _md_table(header, body)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k benchmark -v`
Expected: PASS — 2 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add render_benchmark_table scaffold"
```

---

## Task 4: `SWOT` + `PEST` dataclasses + `render_swot_pest`

**Files:**
- Modify: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_proposal_scaffolds.py`:

```python
def test_render_swot_pest_has_all_quadrants_and_factors():
    swot = ps.SWOT(
        strengths=["10년 운영 데이터"],
        weaknesses=["연계성 부족"],
        opportunities=["ESG 공시 확산"],
        threats=["경기 변동"],
    )
    pest = ps.PEST(
        political=["탄녹위 요구"],
        economic=["에너지가격"],
        social=["소비자 인식"],
        technological=["감축기술"],
    )
    out = ps.render_swot_pest(swot, pest)
    for label in ("강점(S)", "약점(W)", "기회(O)", "위협(T)"):
        assert label in out
    for label in ("정책(P)", "경제(E)", "사회(S)", "기술(T)"):
        assert label in out
    assert "10년 운영 데이터" in out
    assert "탄녹위 요구" in out


def test_render_swot_pest_empty_degrades():
    out = ps.render_swot_pest(ps.SWOT(), ps.PEST())
    assert "[확인 필요]" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k swot_pest -v`
Expected: FAIL — `AttributeError: module 'services.proposal_scaffolds' has no attribute 'SWOT'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/proposal_scaffolds.py`:

```python
# ---------------------------------------------------------------------------
# Scaffold 4 — SWOT 2×2 grid + PEST 4-요인 cascade
# ---------------------------------------------------------------------------


@dataclass
class SWOT:
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    opportunities: list[str] = field(default_factory=list)
    threats: list[str] = field(default_factory=list)


@dataclass
class PEST:
    political: list[str] = field(default_factory=list)
    economic: list[str] = field(default_factory=list)
    social: list[str] = field(default_factory=list)
    technological: list[str] = field(default_factory=list)


def render_swot_pest(swot: SWOT, pest: PEST) -> str:
    """현황진단 scaffold — a SWOT 2×2 grid stacked above a PEST cascade.

    SDMI 제안서 p.62 form. Two tables separated by a blank line; the draft
    author may prepend each with a ``<표 ...>`` caption line.
    """
    swot_tbl = _md_table(
        ["강점(S)", "약점(W)"],
        [
            [_joined(swot.strengths), _joined(swot.weaknesses)],
            ["기회(O)", "위협(T)"],
            [_joined(swot.opportunities), _joined(swot.threats)],
        ],
    )
    pest_tbl = _md_table(
        ["구분", "주요 영향요인"],
        [
            ["정책(P)", _joined(pest.political)],
            ["경제(E)", _joined(pest.economic)],
            ["사회(S)", _joined(pest.social)],
            ["기술(T)", _joined(pest.technological)],
        ],
    )
    return f"{swot_tbl}\n\n{pest_tbl}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k swot_pest -v`
Expected: PASS — 2 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add render_swot_pest scaffold"
```

---

## Task 5: `render_contribution_formula`

**Files:**
- Modify: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_proposal_scaffolds.py`:

```python
def test_render_contribution_formula_builds_division_expression():
    out = ps.render_contribution_formula(
        "목표관리제 기여도", "목표관리제 감축량", "국가 감축목표"
    )
    assert "지표" in out and "산식" in out
    assert "목표관리제 기여도" in out
    assert "목표관리제 감축량 ÷ 국가 감축목표 × 100 (%)" in out


def test_render_contribution_formula_custom_unit():
    out = ps.render_contribution_formula("원단위", "배출량", "생산량", unit="tCO2/톤")
    assert "(tCO2/톤)" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k contribution -v`
Expected: FAIL — `AttributeError: module 'services.proposal_scaffolds' has no attribute 'render_contribution_formula'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/proposal_scaffolds.py`:

```python
# ---------------------------------------------------------------------------
# Scaffold 5 — 정량 기여도 산식 box
# ---------------------------------------------------------------------------


def render_contribution_formula(
    name: str, numerator: str, denominator: str, unit: str = "%"
) -> str:
    """정량 기여도 산식 box — a 지표명 + 산식 single-row table.

    SDMI 제안서 p.47 form, e.g.
    "목표관리제 기여도 = 목표관리제 감축량 ÷ 국가 감축목표 × 100 (%)".
    """
    formula = f"{numerator} ÷ {denominator} × 100 ({unit})"
    return _md_table(["지표", "산식"], [[name, formula]])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k contribution -v`
Expected: PASS — 2 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add render_contribution_formula scaffold"
```

---

## Task 6: `SCAFFOLD_RENDERERS` registry + `all_scaffold_examples()`

**Files:**
- Modify: `services/proposal_scaffolds.py`
- Test: `tests/services/test_proposal_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_proposal_scaffolds.py`:

```python
def test_scaffold_renderers_registry_has_five_keys():
    assert set(ps.SCAFFOLD_RENDERERS) == {
        "trinity",
        "phase_roadmap",
        "benchmark_table",
        "swot_pest",
        "contribution_formula",
    }


def test_all_scaffold_examples_mentions_every_scaffold_type():
    out = ps.all_scaffold_examples()
    for name in ps.SCAFFOLD_RENDERERS:
        assert name in out


def test_all_scaffold_examples_round_trips_through_hierarchy():
    # Every example block must parse without error into Block objects.
    blocks = to_korean_hierarchy(ps.all_scaffold_examples())
    assert len(blocks) > 0
    assert any(isinstance(b, TableBlock) for b in blocks)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -k "registry or all_scaffold" -v`
Expected: FAIL — `AttributeError: module 'services.proposal_scaffolds' has no attribute 'SCAFFOLD_RENDERERS'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/proposal_scaffolds.py`:

```python
# ---------------------------------------------------------------------------
# Registry + canonical examples (consumed by the draft prompt)
# ---------------------------------------------------------------------------


SCAFFOLD_RENDERERS = {
    "trinity": render_trinity,
    "phase_roadmap": render_phase_roadmap,
    "benchmark_table": render_benchmark_table,
    "swot_pest": render_swot_pest,
    "contribution_formula": render_contribution_formula,
}


def all_scaffold_examples() -> str:
    """Render one canonical example of every scaffold, concatenated.

    ``propose_pipeline._expand_draft`` injects this into the draft prompt's
    ``{scaffold_examples}`` slot so the drafting LLM emits Ch03 body Markdown
    in these exact shapes.
    """
    blocks = [
        "### scaffold:trinity — 과업별 세부 추진 (과업목표/주요내용/추진방법)",
        render_trinity(
            "관리업체의 온실가스 배출 특성을 요인분해 분석한다.",
            ["업종별 배출량·감축량 미시자료 수집", "탄소·에너지 원단위 산출"],
            ["통계 모델링으로 요인별 기여도 분석", "시나리오 분석으로 미래 배출량 추정"],
        ),
        "### scaffold:phase_roadmap — 중장기 로드맵",
        render_phase_roadmap(
            "산업·발전부문 목표관리제의 체계적 이행",
            [
                Phase("Phase I (’25)", "이행역량 강화", ["온·오프라인 교육", "DB화"]),
                Phase("Phase II (’26)", "제도 개편", ["배출권거래제 연계"]),
                Phase("Phase III (’27)", "제도 확산", ["중소기업 간이 MRV"]),
            ],
        ),
        "### scaffold:benchmark_table — 해외 벤치마크 비교",
        render_benchmark_table(
            [
                BenchmarkRow(
                    "독일", "산업부문 자발적협약",
                    "에너지원단위 목표 달성 시 인센티브", "원단위 목표 보정 방법론",
                ),
                BenchmarkRow(
                    "영국", "기후변화협약(CCA)",
                    "2년 단위 감축목표 이행", "목표 미달 시 패널티 구조",
                ),
            ]
        ),
        "### scaffold:swot_pest — 현황진단",
        render_swot_pest(
            SWOT(
                strengths=["10년 이상 제도 운영 데이터"],
                weaknesses=["제도 간 연계성 부족"],
                opportunities=["ESG 공시 확산"],
                threats=["경기 변동에 따른 배출 영향"],
            ),
            PEST(
                political=["탄녹위 제도개선 요구"],
                economic=["에너지가격 변동"],
                social=["소비자 인식 변화"],
                technological=["감축기술 고도화"],
            ),
        ),
        "### scaffold:contribution_formula — 정량 기여도 산식",
        render_contribution_formula(
            "목표관리제 기여도",
            "목표관리제 온실가스 감축량",
            "연간 국가 온실가스 감축목표",
        ),
    ]
    return "\n\n".join(blocks)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_proposal_scaffolds.py -v`
Expected: PASS — all tests in the file pass

- [ ] **Step 5: Commit**

```bash
git add services/proposal_scaffolds.py tests/services/test_proposal_scaffolds.py
git commit -m "feat(proposal): add scaffold registry + all_scaffold_examples"
```

---

## Task 7: RFP-class detection in the extractor prompt

**Files:**
- Modify: `skills/propose/references/rfp-extractor-prompt.md`
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_propose_pipeline_scaffolds.py`:

```python
"""Tests for the refined proposal generation feature — RFP class detection,
outline depth, scaffold-aware draft prompt, scaffold-example injection, and
PPTX dispatch. Self-contained: builds its own Anthropic mocks.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

_REFS = Path(__file__).resolve().parents[2] / "skills" / "propose" / "references"


# --- Anthropic mock used by the _generate_outline / _expand_draft tests -----


class _FakeBlock:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self.content = [_FakeBlock(text)]


class _FakeMessages:
    def __init__(self, sink: dict) -> None:
        self._sink = sink

    def create(self, **kwargs):
        self._sink["prompt"] = kwargs["messages"][0]["content"]
        return _FakeResponse("| 더미 | 응답 |")


class _FakeClient:
    def __init__(self, sink: dict) -> None:
        self.messages = _FakeMessages(sink)


# --- Task 7 ----------------------------------------------------------------


def test_rfp_extractor_prompt_declares_proposal_class():
    txt = (_REFS / "rfp-extractor-prompt.md").read_text(encoding="utf-8")
    assert "proposal_class" in txt
    for cls in ("연구용역", "시범사업", "제도개선"):
        assert cls in txt
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k extractor -v`
Expected: FAIL — `assert 'proposal_class' in txt`

- [ ] **Step 3: Apply the edits**

In `skills/propose/references/rfp-extractor-prompt.md`, find this block in the 엄격한 규칙 list:

```
5. 응답은 JSON 객체 하나. 추가 설명 금지.
```

Replace it with:

```
5. proposal_class 는 과업의 성격을 아래 셋 중 하나로 분류한다 (확신이 없으면 "연구용역").
   - "연구용역": 현황 분석·조사·로드맵 수립이 주된 과업 (분석 → 발전방안 → 보고서)
   - "시범사업": 실제 사업의 추진·운영·실증이 과업에 포함됨
   - "제도개선": 기존 제도·지침의 개정·개선 설계가 주된 과업
6. 응답은 JSON 객체 하나. 추가 설명 금지.
```

Then find this line in the 반환 JSON 스키마 block:

```
  "project_name": string | null,
```

Replace it with:

```
  "project_name": string | null,
  "proposal_class": "연구용역" | "시범사업" | "제도개선" | null,
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k extractor -v`
Expected: PASS — 1 test passes

- [ ] **Step 5: Commit**

```bash
git add skills/propose/references/rfp-extractor-prompt.md tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): RFP extractor classifies proposal_class"
```

---

## Task 8: Outline prompt — `subsections[]` + `scaffold_type` + class slot

**Files:**
- Modify: `skills/propose/references/outline-prompt.md` (full rewrite)
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_propose_pipeline_scaffolds.py`:

```python
def test_outline_prompt_declares_subsections_and_scaffold_types():
    txt = (_REFS / "outline-prompt.md").read_text(encoding="utf-8")
    assert "subsections" in txt
    assert "scaffold_type" in txt
    # placeholders must be single-brace so _generate_outline can substitute
    for slot in ("{required_sections}", "{deck_summary}", "{proposal_class}"):
        assert slot in txt
    # all five scaffold type names must be enumerated
    for name in ("trinity", "phase_roadmap", "benchmark_table",
                 "swot_pest", "contribution_formula"):
        assert name in txt
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k outline_prompt -v`
Expected: FAIL — `assert 'subsections' in txt`

- [ ] **Step 3: Replace the file**

Overwrite `skills/propose/references/outline-prompt.md` with:

```markdown
# Outline-Generation Prompt

Used after parsing + RFP-structure extraction + capability mapping, **before**
the full draft. Produces a section-by-section outline the analyst approves or
edits. Approval is mandatory — the full draft only runs on an approved outline.

`propose_pipeline._generate_outline` substitutes the `{single_brace}`
placeholders below. Keep them single-brace and spelled exactly as shown.

## System prompt

You are a senior Korean energy-sector consultant drafting a proposal outline.
You are structural, not lyrical. You propose what each section will contain,
citing exact sources, in 1-3 sentences per section. For Chapter-3 strategy
sections you also decompose each into subsections, each bound to one
analytical scaffold.

## User prompt template

```
다음 입력으로 제안서 개요(outline)를 작성해 주세요.

입력:
- proposal_class: {proposal_class}      # 연구용역 | 시범사업 | 제도개선
- required_sections:
{required_sections}
- deck_summary:
{deck_summary}

요구사항:
1. required_sections 의 모든 항목에 대해 1개 상위 개요 항목을 생성.
   순서와 제목은 원문 그대로 유지.
2. 각 상위 항목에 아래를 채울 것:
   - "plan": 해당 섹션이 서술할 내용 1-3 문장
   - "evidence": 근거 source 토큰 리스트 (deck#slide-N / reference#p-N /
     tender#line-N / intake)
   - "capability_gap": evidence 가 비어 있거나 얕으면 true
   - "word_target": 대략 단어 수 (1매 ≈ 400 단어)
   - "chapter": 2 또는 3
     · 배경·목적·수행방법·능력·일정 → chapter 2
     · 과업별 세부 추진전략·방법론 → chapter 3
     · 모호하면 chapter 3
3. chapter 3 항목은 "subsections" 배열로 세부 과업을 분해한다.
   각 subsection 은 아래를 채운다:
   - "title": 세부 과업 제목
   - "scaffold_type": 아래 다섯 중 하나
     · "trinity"              — 과업목표/주요내용/추진방법 (기본값)
     · "phase_roadmap"        — Phase I/II/III 중장기 로드맵
     · "benchmark_table"      — 해외 벤치마크 비교표
     · "swot_pest"            — SWOT+PEST 현황진단
     · "contribution_formula" — 정량 기여도 산식
   - "evidence": source 토큰 리스트
4. scaffold_type 기본 선택 규칙 (proposal_class 반영):
   - 모든 분석·세부 과업의 기본값은 "trinity"
   - 로드맵·연차별 계획 성격 → "phase_roadmap"
   - 해외사례·국내외 비교 성격 → "benchmark_table"
   - 현황진단·환경분석 성격 → "swot_pest"
   - 정량 기여도·효과 산정 성격 → "contribution_formula"
   - proposal_class 가 "제도개선"이면 현황진단 subsection 을 최소 1개 포함
   - proposal_class 가 "시범사업"이면 phase_roadmap subsection 을 최소 1개 포함
5. capability_gap=true 섹션의 plan 에 "ANALYST FILL:" 접두사를 붙이고,
   분석가 질문을 1-2개 제안한다.
6. 응답은 JSON 객체 하나.

반환 JSON 스키마:
{
  "project_name": string,
  "proposal_class": string,
  "outline": [
    {
      "section_title": string,
      "plan": string,
      "evidence": [string],
      "capability_gap": boolean,
      "word_target": number,
      "chapter": 2 | 3,
      "analyst_questions": [string] | null,
      "subsections": [
        {
          "title": string,
          "scaffold_type": "trinity" | "phase_roadmap" | "benchmark_table"
                          | "swot_pest" | "contribution_formula",
          "evidence": [string]
        }
      ] | null
    }
  ],
  "overall_notes": string | null
}
```

## Output discipline

- The outline is the cheapest checkpoint the analyst has. It must reveal
  structural problems (missing evidence, unsupported RFP sections, the wrong
  scaffold on a subsection) before any expensive draft tokens are spent.
- `capability_gap=true` sections stay in the outline, flagged — never silently
  dropped.
- `subsections` is required on every `chapter: 3` entry and `null` elsewhere.
- If the analyst rejects the outline, `/propose` discards it and restarts from
  parsed inputs with the analyst's corrections applied.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k outline_prompt -v`
Expected: PASS — 1 test passes

- [ ] **Step 5: Commit**

```bash
git add skills/propose/references/outline-prompt.md tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): outline prompt gains subsections + scaffold_type"
```

---

## Task 9: `_generate_outline` substitutes `{proposal_class}`

**Files:**
- Modify: `services/propose_pipeline.py:397-432`
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_propose_pipeline_scaffolds.py`:

```python
def test_generate_outline_substitutes_proposal_class(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp,
        "_read_reference_prompt",
        lambda name: "분류={proposal_class}\n섹션={required_sections}\n덱={deck_summary}",
    )

    rfp = {
        "required_sections": ["사업 이해도", "수행 방법론", "추진 일정"],
        "proposal_class": "제도개선",
    }
    pp._generate_outline(rfp, {"deck": {}})

    assert "제도개선" in sink["prompt"]
    assert "{proposal_class}" not in sink["prompt"]


def test_generate_outline_defaults_class_when_absent(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp, "_read_reference_prompt", lambda name: "분류={proposal_class}"
    )

    pp._generate_outline({"required_sections": ["a", "b", "c"]}, {"deck": {}})

    assert "연구용역" in sink["prompt"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k generate_outline -v`
Expected: FAIL — `assert '{proposal_class}' not in sink["prompt"]` (the literal is never substituted)

- [ ] **Step 3: Write minimal implementation**

In `services/propose_pipeline.py`, in `_generate_outline`, find:

```python
    sections_text = "\n".join(
        f"- {s}" for s in rfp.get("required_sections", _CANONICAL_SECTIONS)
    )
    deck_summary = _text_from_doc(parsed.get("deck", {}))[:500]

    prompt = (
        prompt_template
        .replace("{required_sections}", sections_text)
        .replace("{deck_summary}", deck_summary)
    )
```

Replace it with:

```python
    sections_text = "\n".join(
        f"- {s}" for s in rfp.get("required_sections", _CANONICAL_SECTIONS)
    )
    deck_summary = _text_from_doc(parsed.get("deck", {}))[:500]
    proposal_class = rfp.get("proposal_class") or "연구용역"

    prompt = (
        prompt_template
        .replace("{required_sections}", sections_text)
        .replace("{deck_summary}", deck_summary)
        .replace("{proposal_class}", proposal_class)
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k generate_outline -v`
Expected: PASS — 2 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/propose_pipeline.py tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): thread proposal_class into outline generation"
```

---

## Task 10: Scaffold-aware draft prompt + cross-reference vocabulary

**Files:**
- Modify: `skills/propose/references/draft-prompt.md` (full rewrite)
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_propose_pipeline_scaffolds.py`:

```python
def test_draft_prompt_carries_scaffold_examples_slot_and_vocabulary():
    txt = (_REFS / "draft-prompt.md").read_text(encoding="utf-8")
    assert "{scaffold_examples}" in txt
    assert "scaffold_type" in txt
    # cross-reference vocabulary must be enumerated
    assert "앞서 분석한" in txt
    # existing slots must survive the rewrite
    for slot in ("{outline}", "{references}", "{tender_text}"):
        assert slot in txt
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k draft_prompt -v`
Expected: FAIL — `assert '{scaffold_examples}' in txt`

- [ ] **Step 3: Replace the file**

Overwrite `skills/propose/references/draft-prompt.md` with:

```markdown
# Full-Draft Expansion Prompt

Runs only after the analyst approves the outline. Expands each outline entry
into Korean prose with mandatory inline citations. Chapter-3 subsections are
emitted using fixed analytical scaffolds.

`propose_pipeline._expand_draft` substitutes the `{single_brace}` placeholders.

## System prompt

You are a senior Korean energy-sector consultant writing a public-tender
proposal in Korean. You write in formal 음슴체/습니다체 as appropriate. Every
factual claim — numbers, dates, proper nouns, certifications, capacities,
scope claims — carries an inline source token. You never invent. You prefer
"TBD — analyst confirms" to a guess.

## User prompt template

```
승인된 outline 에 따라 제안서 전문을 작성해 주세요.

입력:
- approved_outline: {outline}
- references: {references}
- tender_text: {tender_text}

작성 규칙:
1. outline 의 순서와 섹션 제목을 그대로 유지. 각 섹션은 "## {섹션 제목}" 으로 시작.
   - 섹션 본문 직전에 `<!-- ch:2 -->` 또는 `<!-- ch:3 -->` 한 줄을 단독 삽입한다.
     outline 의 chapter 값을 따른다. 모호하면 `<!-- ch:3 -->`.
2. chapter 3 섹션의 각 subsection 은 "### {subsection title}" 헤딩으로 시작하고,
   subsection 의 scaffold_type 에 해당하는 아래 형태로 본문을 작성한다.
   형태(마크다운 모양)는 아래 "스캐폴드 예시" 와 정확히 일치시킨다 — 라벨·열 제목·
   불릿 깊이를 그대로 따른다.
   - "trinity"              : 과업목표/주요내용/추진방법 3-파트 불릿
   - "phase_roadmap"        : 비전 한 줄 + 전략목표/전략과제 × Phase 표
   - "benchmark_table"      : 국가/제도·정책명/주요내용/벤치마킹 요소 4열 표
   - "swot_pest"            : SWOT 2×2 표 + PEST 4행 표
   - "contribution_formula" : 지표/산식 1행 표
3. 한 워크스트림(상위 섹션) 안에서 두 번째 이후의 subsection 은 직전 subsection 을
   가리키는 상호참조 어구를 정확히 1회 사용한다. 허용 어구:
   - "앞서 분석한 …"
   - "본 과업의 …에서 도출한 …"
   - "기존 용역과 연계하여 …"
4. 모든 사실 주장(숫자·고유명사·인증·용량·범위)에 [src: ...] 토큰을 인라인 삽입.
   - 슬라이드 N → [src: deck#slide-N]
   - 참조 PDF p.N → [src: reference#p-N]
   - 입찰 공고 라인 N → [src: tender#line-N]
   - 분석가 intake → [src: intake]
5. capability_gap=true 섹션은 "> **ANALYST FILL:** <plan>" 블록쿼트로 표기하고,
   근거 없는 사실 대신 "(수치 확정 후 보완 · TBD(P1))" 로 둔다.
6. TBD 마커는 우선순위를 명시한다 — `(<설명> · TBD(P0))` 또는 `(<설명> · TBD(P1))`.
   - P0 : 예산·가격·단가·계약금액·규모·비용 등 — P0 가 남으면 제출 차단.
   - P1 : 그 외 보강 가능한 미확정 항목.
7. 삽화·예시 성격의 표·수치는 본문에 "(예시)" 를 명시한다 (인용 불필요 placeholder).
8. word_target 을 ±25% 이내로 맞춘다.
9. 마크다운 외 설명 금지. 응답의 첫 글자는 "#" 이어야 한다.

스캐폴드 예시 (이 모양을 그대로 따를 것):
{scaffold_examples}

출력: 순수 Markdown 제안서.
```

## Post-draft pipeline

1. `python scripts/citation_lint.py draft.md` — hard-fails if `unsourced_ratio >= 0.10`.
2. On failure, one targeted retry with the flagged excerpts.
3. On pass, `proposal_finalize.finalize` then `_compose_via_document`.

## Why scaffolds

Free-form Ch03 prose reads as undifferentiated paragraphs. The five scaffolds
mirror the structure Korean evaluation panels expect — 과업목표/주요내용/추진방법
trinity, Phase roadmaps, benchmark tables, SWOT/PEST, contribution formulas —
and the embedded `{scaffold_examples}` carry the exact Markdown shape so the
draft is structurally consistent without a separate validator.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k draft_prompt -v`
Expected: PASS — 1 test passes

- [ ] **Step 5: Commit**

```bash
git add skills/propose/references/draft-prompt.md tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): scaffold-aware draft prompt + cross-ref vocabulary"
```

---

## Task 11: `_expand_draft` injects scaffold examples

**Files:**
- Modify: `services/propose_pipeline.py` (imports + `_expand_draft:440-474`)
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_propose_pipeline_scaffolds.py`:

```python
def test_expand_draft_injects_scaffold_examples(monkeypatch):
    from services import propose_pipeline as pp

    sink: dict = {}
    monkeypatch.setattr(pp, "_get_client", lambda: _FakeClient(sink))
    monkeypatch.setattr(
        pp,
        "_read_reference_prompt",
        lambda name: "개요={outline}\n예시={scaffold_examples}",
    )

    pp._expand_draft("## 개요\n", {})

    assert "{scaffold_examples}" not in sink["prompt"]
    # render_trinity's canonical example contributes the 과업목표 label
    assert "과업목표" in sink["prompt"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k expand_draft -v`
Expected: FAIL — `assert '{scaffold_examples}' not in sink["prompt"]`

- [ ] **Step 3: Write minimal implementation**

In `services/propose_pipeline.py`, find the import block:

```python
from services import proposal_data
from services import proposal_document
from services import proposal_finalize
```

Replace it with:

```python
from services import proposal_data
from services import proposal_document
from services import proposal_finalize
from services import proposal_scaffolds
```

Then in `_expand_draft`, find:

```python
    prompt = (
        prompt_template
        .replace("{outline}", outline)
        .replace("{references}", references_text)
        .replace("{tender_text}", tender_text)
    )
```

Replace it with:

```python
    prompt = (
        prompt_template
        .replace("{outline}", outline)
        .replace("{references}", references_text)
        .replace("{tender_text}", tender_text)
        .replace("{scaffold_examples}", proposal_scaffolds.all_scaffold_examples())
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k expand_draft -v`
Expected: PASS — 1 test passes

- [ ] **Step 5: Commit**

```bash
git add services/propose_pipeline.py tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): inject scaffold examples into the draft prompt"
```

---

## Task 12: Citation linter — explicit-placeholder grammar

**Files:**
- Modify: `skills/propose/scripts/citation_lint.py:36-109`
- Test: `tests/test_citation_lint.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_citation_lint.py`:

```python
"""Tests for skills/propose/scripts/citation_lint.py — placeholder grammar."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "propose" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import citation_lint  # noqa: E402


def test_example_marked_paragraph_counts_as_placeholder_not_flagged():
    md = "본 제도의 감축 효과는 약 15% 수준이다. (예시)\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 0
    assert result["placeholder_paragraphs"] == 1


def test_same_paragraph_without_marker_is_flagged():
    md = "본 제도의 감축 효과는 약 15% 수준이다.\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 1
    assert result["placeholder_paragraphs"] == 0


def test_cited_paragraph_is_neither_flagged_nor_placeholder():
    md = "본 제도의 감축 효과는 약 15% 수준이다. [src: reference#p-3]\n"
    result = citation_lint.lint(md)
    assert result["flagged_paragraphs"] == 0
    assert result["placeholder_paragraphs"] == 0


def test_illustrative_marker_also_recognized():
    md = "예상 감축량은 1,200 톤이다. ILLUSTRATIVE\n"
    result = citation_lint.lint(md)
    assert result["placeholder_paragraphs"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/test_citation_lint.py -v`
Expected: FAIL — `KeyError: 'placeholder_paragraphs'`

- [ ] **Step 3: Write minimal implementation**

In `skills/propose/scripts/citation_lint.py`, find:

```python
KOREAN_PROPER_RE = re.compile(r"[가-힣]{2,}(?:공사|공단|구청|시청|부|청|원|위원회|주식회사|\(주\))")
```

Add a line after it:

```python
KOREAN_PROPER_RE = re.compile(r"[가-힣]{2,}(?:공사|공단|구청|시청|부|청|원|위원회|주식회사|\(주\))")
PLACEHOLDER_RE = re.compile(r"\(예시\)|\(안\)|ILLUSTRATIVE")
```

Then find the counting loop and return block in `lint()`:

```python
    factual = 0
    flagged: list[dict] = []
    for line_no, para in paragraphs:
        if _is_structural(para):
            continue
        reason = _is_factual(para)
        if reason is None:
            continue
        factual += 1
        if not CITATION_RE.search(para):
            excerpt = para.strip()[:180]
            flagged.append({"line_no": line_no, "excerpt": excerpt, "reason": reason})

    unsourced_ratio = (len(flagged) / factual) if factual else 0.0
    return {
        "total_paragraphs": len(paragraphs),
        "factual_paragraphs": factual,
        "flagged_paragraphs": len(flagged),
        "unsourced_ratio": round(unsourced_ratio, 4),
        "flagged_excerpts": flagged,
    }
```

Replace it with:

```python
    factual = 0
    placeholder = 0
    flagged: list[dict] = []
    for line_no, para in paragraphs:
        if _is_structural(para):
            continue
        reason = _is_factual(para)
        if reason is None:
            continue
        has_citation = bool(CITATION_RE.search(para))
        if not has_citation and PLACEHOLDER_RE.search(para):
            # Explicit illustrative/draft marker — not a load-bearing claim;
            # excluded from the factual denominator AND the flagged set.
            placeholder += 1
            continue
        factual += 1
        if not has_citation:
            excerpt = para.strip()[:180]
            flagged.append({"line_no": line_no, "excerpt": excerpt, "reason": reason})

    unsourced_ratio = (len(flagged) / factual) if factual else 0.0
    return {
        "total_paragraphs": len(paragraphs),
        "factual_paragraphs": factual,
        "placeholder_paragraphs": placeholder,
        "flagged_paragraphs": len(flagged),
        "unsourced_ratio": round(unsourced_ratio, 4),
        "flagged_excerpts": flagged,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/test_citation_lint.py -v`
Expected: PASS — 4 tests pass

- [ ] **Step 5: Commit**

```bash
git add skills/propose/scripts/citation_lint.py tests/test_citation_lint.py
git commit -m "feat(propose): citation linter recognizes explicit-placeholder grammar"
```

---

## Task 13: PPTX writer — module skeleton + cover/divider slides

**Files:**
- Create: `services/pptx_writer.py`
- Test: `tests/services/test_pptx_writer_build_document.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_pptx_writer_build_document.py`:

```python
"""Tests for services.pptx_writer.build_document — ProposalDocument → .pptx."""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from pptx import Presentation

from services.proposal_document import (
    Chapter,
    CoverPage,
    FooterSpec,
    HeadingBlock,
    ParagraphBlock,
    ProposalDocument,
    SubmissionForm,
    TableBlock,
    TocEntry,
)


@pytest.fixture
def sample_proposal() -> ProposalDocument:
    cover = CoverPage(
        client_logo_path="",
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization_name="더키(주)",
    )
    submission = SubmissionForm(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
        pm="김상철 이사",
        period="2026.06 ~ 2026.12 (7개월)",
        participants="29인",
        contact="이지은 책임",
        salutation="한국에너지공단 이사장 귀하",
        submitted_at="2026.05.20",
    )
    toc = [
        TocEntry(chapter_no=1, title="업체 일반사항"),
        TocEntry(chapter_no=2, title="용역수행계획"),
        TocEntry(chapter_no=3, title="용역추진전략"),
    ]
    ch1 = Chapter(number=1, title="업체 일반사항", blocks=[
        HeadingBlock(level=2, text="1. 일반현황"),
        TableBlock(
            markdown="| 구분 | 내용 |\n|---|---|\n| 회사명 | 더키(주) |\n",
            caption="표 1. 일반현황",
        ),
    ])
    ch2 = Chapter(number=2, title="용역수행계획", blocks=[
        HeadingBlock(level=2, text="용역수행 방법"),
        ParagraphBlock(level=1, marker="n", text="단계별 접근 방식을 채택한다."),
    ])
    ch3 = Chapter(number=3, title="용역추진전략", blocks=[
        HeadingBlock(level=2, text="전략 개요"),
        ParagraphBlock(level=1, marker="n", text="통합 전략을 수립한다."),
    ])
    footer = FooterSpec(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
    )
    return ProposalDocument(
        cover=cover, submission_form=submission, toc=toc,
        chapters=[ch1, ch2, ch3], footer=footer,
    )


def test_build_document_writes_a_pptx(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    result = build_document(sample_proposal, out)
    assert result == out
    assert out.exists()


def test_pptx_reopens_and_has_cover_plus_dividers(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    prs = Presentation(str(out))
    # cover (1) + 3 chapter dividers = at least 4 slides
    assert len(prs.slides) >= 4
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'services.pptx_writer'`

- [ ] **Step 3: Write minimal implementation**

Create `services/pptx_writer.py`:

```python
"""ProposalDocument → PowerPoint (.pptx) writer using python-pptx.

A second delivery surface for the same ``ProposalDocument`` the docx/pdf/hwpx
writers consume. Renders a cover slide, then per chapter a full-bleed divider
slide and one content slide per heading group (tables/images get their own
slides).

Korean text uses Malgun Gothic via ``run.font.name``. PowerPoint — unlike Word
— falls back to the latin font slot for East-Asian glyphs, so this is usually
enough; if hangul mis-renders, add an ``<a:ea>`` element in ``_add_line``.

Public API:
    build_document(doc: ProposalDocument, out_path: Path) -> Path
    validate(path: Path) -> None   # raises PptxValidationError
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from services.proposal_document import (
    Chapter,
    CoverPage,
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    ProposalDocument,
    TableBlock,
)


class PptxValidationError(RuntimeError):
    """Raised when a .pptx file fails structural validation."""


_KOREAN_FONT = "맑은 고딕"
_NAVY = RGBColor(0x1F, 0x3A, 0x5F)
_STEEL = RGBColor(0x4A, 0x6F, 0xA5)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)

_SLIDE_W = Inches(13.333)
_SLIDE_H = Inches(7.5)


# ---------------------------------------------------------------------------
# Low-level slide helpers
# ---------------------------------------------------------------------------


def _blank_slide(prs):
    """Add and return a blank slide (layout index 6 in the default template)."""
    return prs.slides.add_slide(prs.slide_layouts[6])


def _add_textbox(slide, left, top, width, height):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    return tf


def _add_line(tf, text, *, size, bold=False, color=_NAVY, align=PP_ALIGN.LEFT):
    """Append a line to text frame *tf*; reuse the initial empty paragraph."""
    if len(tf.paragraphs) == 1 and not tf.paragraphs[0].runs:
        para = tf.paragraphs[0]
    else:
        para = tf.add_paragraph()
    para.alignment = align
    run = para.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = _KOREAN_FONT
    run.font.color.rgb = color
    return para


def _fill_slide(slide, rgb: RGBColor) -> None:
    """Paint the whole slide *rgb* via a send-to-back rectangle."""
    rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _SLIDE_W, _SLIDE_H)
    rect.fill.solid()
    rect.fill.fore_color.rgb = rgb
    rect.line.fill.background()
    sp_tree = slide.shapes._spTree
    sp_tree.remove(rect._element)
    sp_tree.insert(2, rect._element)


# ---------------------------------------------------------------------------
# Slide builders
# ---------------------------------------------------------------------------


def _render_cover_slide(prs, cover: CoverPage) -> None:
    slide = _blank_slide(prs)
    _fill_slide(slide, _NAVY)
    title_tf = _add_textbox(slide, Inches(1.0), Inches(2.6), Inches(11.33), Inches(2.2))
    title_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    _add_line(title_tf, cover.project_name, size=36, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)
    org_tf = _add_textbox(slide, Inches(1.0), Inches(5.2), Inches(11.33), Inches(0.9))
    _add_line(org_tf, cover.organization_name, size=20,
              color=_WHITE, align=PP_ALIGN.CENTER)


def _render_divider_slide(prs, chapter: Chapter) -> None:
    slide = _blank_slide(prs)
    _fill_slide(slide, _NAVY)
    ch_tf = _add_textbox(slide, Inches(1.0), Inches(2.8), Inches(11.33), Inches(1.4))
    _add_line(ch_tf, f"Chapter {chapter.number:02d}", size=40, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)
    title_tf = _add_textbox(slide, Inches(1.0), Inches(4.3), Inches(11.33), Inches(1.2))
    _add_line(title_tf, chapter.title, size=28, bold=True,
              color=_WHITE, align=PP_ALIGN.CENTER)


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def build_document(doc: ProposalDocument, out_path: Path) -> Path:
    """Render *doc* to a .pptx at *out_path*. (v1 — cover + dividers only.)"""
    out_path = Path(out_path)
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H

    _render_cover_slide(prs, doc.cover)
    for chapter in doc.chapters:
        _render_divider_slide(prs, chapter)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -v`
Expected: PASS — 2 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/pptx_writer.py tests/services/test_pptx_writer_build_document.py
git commit -m "feat(proposal): add pptx_writer with cover + divider slides"
```

---

## Task 14: PPTX writer — content slides (headings, paragraphs, tables)

**Files:**
- Modify: `services/pptx_writer.py`
- Test: `tests/services/test_pptx_writer_build_document.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_pptx_writer_build_document.py`:

```python
def _all_text(prs) -> str:
    out: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        out.append(run.text)
            if shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        out.append(cell.text)
    return "\n".join(out)


def test_content_slides_carry_heading_and_paragraph_text(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    text = _all_text(Presentation(str(out)))
    assert "전략 개요" in text
    assert "통합 전략을 수립한다." in text


def test_table_block_becomes_a_pptx_table(tmp_path, sample_proposal):
    from services.pptx_writer import build_document

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    prs = Presentation(str(out))
    table_cells = [
        cell.text
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_table
        for row in shape.table.rows
        for cell in row.cells
    ]
    assert "회사명" in table_cells
    assert "더키(주)" in table_cells
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -k "content_slides or table_block" -v`
Expected: FAIL — `assert '전략 개요' in text` (content slides not rendered yet)

- [ ] **Step 3: Write minimal implementation**

In `services/pptx_writer.py`, add these helpers after `_render_divider_slide`:

```python
def _new_titled_slide(prs, title: str):
    """Blank slide with a navy title bar across the top. Returns the slide."""
    slide = _blank_slide(prs)
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _SLIDE_W, Inches(1.0))
    bar.fill.solid()
    bar.fill.fore_color.rgb = _NAVY
    bar.line.fill.background()
    tf = bar.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = Inches(0.5)
    _add_line(tf, title, size=22, bold=True, color=_WHITE)
    return slide


def _group_by_heading(chapter: Chapter) -> list[tuple[str, list]]:
    """Split a chapter's blocks into (slide_title, blocks) groups by heading.

    A new group starts at every HeadingBlock. Blocks before the first heading
    group under the chapter title. Empty groups are dropped.
    """
    groups: list[tuple[str, list]] = []
    title = chapter.title
    blocks: list = []
    for block in chapter.blocks:
        if isinstance(block, HeadingBlock):
            groups.append((title, blocks))
            title = block.text
            blocks = []
        else:
            blocks.append(block)
    groups.append((title, blocks))
    non_empty = [(t, b) for t, b in groups if b]
    return non_empty or [(chapter.title, [])]


def _parse_md_table(md: str) -> tuple[list[str], list[list[str]]]:
    """Parse one markdown table out of *md* → (header, data_rows)."""
    table_lines = [ln.strip() for ln in md.splitlines() if ln.strip().startswith("|")]
    if len(table_lines) < 2:
        return [], []

    def _cells(line: str) -> list[str]:
        line = line.strip()
        if line.startswith("|"):
            line = line[1:]
        if line.endswith("|"):
            line = line[:-1]
        return [c.strip() for c in line.split("|")]

    header = _cells(table_lines[0])
    rows: list[list[str]] = []
    for line in table_lines[1:]:
        cells = _cells(line)
        if all(set(cell) <= set("-: ") for cell in cells):
            continue  # separator row
        rows.append(cells)
    return header, rows


def _set_cell(cell, text: str, *, bold: bool, color: RGBColor, fill) -> None:
    if fill is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
    cell.text = ""
    para = cell.text_frame.paragraphs[0]
    run = para.add_run()
    run.text = text
    run.font.size = Pt(11)
    run.font.bold = bold
    run.font.name = _KOREAN_FONT
    run.font.color.rgb = color


def _render_table_block(slide, table_block: TableBlock) -> None:
    header, rows = _parse_md_table(table_block.markdown)
    if not header:
        return
    n_rows = len(rows) + 1
    n_cols = len(header)
    graphic = slide.shapes.add_table(
        n_rows, n_cols,
        Inches(0.7), Inches(1.5), Inches(12.0), Inches(min(5.4, 0.5 * n_rows)),
    )
    table = graphic.table
    for col, text in enumerate(header):
        _set_cell(table.cell(0, col), text, bold=True, color=_WHITE, fill=_STEEL)
    for r, row in enumerate(rows, start=1):
        for col in range(n_cols):
            text = row[col] if col < len(row) else ""
            _set_cell(table.cell(r, col), text, bold=False, color=_NAVY, fill=None)


def _render_content_slide(prs, title: str, blocks: list) -> None:
    """One heading group → a body slide; tables/images get their own slides."""
    paragraphs = [b for b in blocks if isinstance(b, ParagraphBlock)]
    tables = [b for b in blocks if isinstance(b, TableBlock)]
    images = [b for b in blocks if isinstance(b, ImageBlock)]

    slide = _new_titled_slide(prs, title)
    body_tf = _add_textbox(slide, Inches(0.7), Inches(1.4), Inches(12.0), Inches(5.4))
    if paragraphs:
        for block in paragraphs:
            prefix = f"{block.marker} " if block.marker else ""
            _add_line(body_tf, f"{prefix}{block.text}", size=16, color=_NAVY)
    else:
        _add_line(body_tf, "", size=16, color=_NAVY)

    for table_block in tables:
        table_slide = _new_titled_slide(prs, table_block.caption or title)
        _render_table_block(table_slide, table_block)

    for image_block in images:
        path = image_block.path
        if path and not path.startswith("<") and Path(path).is_file():
            image_slide = _new_titled_slide(prs, image_block.caption or title)
            image_slide.shapes.add_picture(
                path, Inches(1.5), Inches(1.6), height=Inches(5.0)
            )
```

Then replace `build_document` with:

```python
def build_document(doc: ProposalDocument, out_path: Path) -> Path:
    """Render *doc* to a .pptx at *out_path*.

    Layout: cover slide → per chapter (divider slide → one content slide per
    heading group, plus one slide per table / embeddable image).
    """
    out_path = Path(out_path)
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H

    _render_cover_slide(prs, doc.cover)
    for chapter in doc.chapters:
        _render_divider_slide(prs, chapter)
        for title, blocks in _group_by_heading(chapter):
            _render_content_slide(prs, title, blocks)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -v`
Expected: PASS — 4 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/pptx_writer.py tests/services/test_pptx_writer_build_document.py
git commit -m "feat(proposal): pptx_writer renders content slides + tables"
```

---

## Task 15: PPTX writer — `validate`

**Files:**
- Modify: `services/pptx_writer.py`
- Test: `tests/services/test_pptx_writer_build_document.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_pptx_writer_build_document.py`:

```python
def test_validate_passes_for_built_file(tmp_path, sample_proposal):
    from services.pptx_writer import build_document, validate

    out = tmp_path / "proposal.pptx"
    build_document(sample_proposal, out)
    validate(out)  # must not raise


def test_validate_raises_on_garbage_file(tmp_path):
    from services.pptx_writer import PptxValidationError, validate

    bad = tmp_path / "broken.pptx"
    bad.write_text("이것은 pptx 파일이 아닙니다", encoding="utf-8")
    with pytest.raises(PptxValidationError):
        validate(bad)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -k validate -v`
Expected: FAIL — `ImportError: cannot import name 'validate' from 'services.pptx_writer'`

- [ ] **Step 3: Write minimal implementation**

Append to `services/pptx_writer.py`:

```python
# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate(path: Path) -> None:
    """Verify *path* re-opens as a valid .pptx.

    Raises:
        PptxValidationError: if the file cannot be opened by python-pptx.
    """
    path = Path(path)
    try:
        Presentation(str(path))
    except Exception as exc:  # noqa: BLE001
        raise PptxValidationError(
            f".pptx 파일 검증 실패: {path.name} — {exc}"
        ) from exc
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_pptx_writer_build_document.py -v`
Expected: PASS — 6 tests pass

- [ ] **Step 5: Commit**

```bash
git add services/pptx_writer.py tests/services/test_pptx_writer_build_document.py
git commit -m "feat(proposal): add pptx_writer.validate"
```

---

## Task 16: Pipeline — `format="pptx"` dispatch

**Files:**
- Modify: `services/propose_pipeline.py` (imports, `_VALID_FORMATS:731`, `_compose_via_document:690-702`, `_format_label:870`)
- Test: `tests/services/test_propose_pipeline_scaffolds.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/services/test_propose_pipeline_scaffolds.py`:

```python
def test_pptx_is_a_valid_format():
    from services import propose_pipeline as pp

    assert "pptx" in pp._VALID_FORMATS


def test_compose_via_document_writes_pptx(tmp_path):
    from services import propose_pipeline as pp

    intake = {"detected_fields": {"project_name": "테스트 용역"}}
    out = pp._compose_via_document(
        "## 추진전략\n- 본문 한 줄", intake, {"output_dir": str(tmp_path)}, "pptx"
    )
    assert Path(out).exists()
    assert Path(out).suffix == ".pptx"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -k pptx -v`
Expected: FAIL — `assert 'pptx' in pp._VALID_FORMATS`

- [ ] **Step 3: Write minimal implementation**

In `services/propose_pipeline.py`, find the import block:

```python
from services import docx_writer
from services import pdf_writer
```

Replace it with:

```python
from services import docx_writer
from services import pdf_writer
from services import pptx_writer
```

Then find:

```python
_VALID_FORMATS = {"hwpx", "hwp", "docx", "pdf"}
```

Replace it with:

```python
_VALID_FORMATS = {"hwpx", "hwp", "docx", "pdf", "pptx"}
```

Then in `_compose_via_document`, find:

```python
    output_dir = _resolve_output_dir(ctx)
    if format == "docx":
        out_path = output_dir / "proposal.docx"
        return docx_writer.build_document(doc, out_path)
    if format in ("hwpx", "hwp"):
```

Replace it with:

```python
    output_dir = _resolve_output_dir(ctx)
    if format == "docx":
        out_path = output_dir / "proposal.docx"
        return docx_writer.build_document(doc, out_path)
    if format == "pptx":
        out_path = output_dir / "proposal.pptx"
        return pptx_writer.build_document(doc, out_path)
    if format in ("hwpx", "hwp"):
```

Then find:

```python
    _format_label = {"docx": "DOCX", "pdf": "PDF"}.get(format, "HWPX")
```

Replace it with:

```python
    _format_label = {"docx": "DOCX", "pdf": "PDF", "pptx": "PPTX"}.get(format, "HWPX")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest tests/services/test_propose_pipeline_scaffolds.py -v`
Expected: PASS — all tests in the file pass

- [ ] **Step 5: Run the full suite + commit**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`
Expected: PASS — full suite green, no regressions

```bash
git add services/propose_pipeline.py tests/services/test_propose_pipeline_scaffolds.py
git commit -m "feat(propose): compose pipeline accepts format=pptx"
```

---

## Done

All six subsystems landed:
1. `proposal_scaffolds.py` — 5 renderers + registry + `all_scaffold_examples()` (Tasks 1–6)
2. RFP-class detection in the extractor prompt (Task 7)
3. Outline depth + class threading (Tasks 8–9)
4. Scaffold-aware draft prompt + example injection (Tasks 10–11)
5. Linter placeholder grammar (Task 12)
6. PPTX writer + pipeline dispatch (Tasks 13–16)

Verify against the spec acceptance criteria in
[docs/superpowers/specs/2026-05-20-refined-proposal-generation-design.md](../specs/2026-05-20-refined-proposal-generation-design.md) §9.
