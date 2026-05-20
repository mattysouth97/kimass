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


# No caller yet — used by render_phase_roadmap / render_swot_pest in Tasks 2 and 4.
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


# ---------------------------------------------------------------------------
# Scaffold 2 — Phase I/II/III 중장기 로드맵
# ---------------------------------------------------------------------------


@dataclass
class Phase:
    """One column of a Phase I/II/III roadmap."""

    label: str  # e.g. "Phase I ('25)"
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
    formula = f"{numerator or _MISSING} ÷ {denominator or _MISSING} × 100 ({unit})"
    return _md_table(["지표", "산식"], [[name or _MISSING, formula]])
