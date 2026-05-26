"""Workstream C — config-driven proposal content blocks.

Loads `config/company.yaml`, `config/clients.yaml`, and
`config/schedule_template.yaml` into typed dataclasses, then renders the
Chapter 01/02 정형 표 블록 (일반현황 / 경영상태 / 투입인력 / 유사용역 실적 /
간트차트) as well-formed Markdown.

Config dir resolution mirrors `propose_pipeline.REFERENCES_DIR`:

    KIMBISEO_PROPOSAL_CONFIG_DIR  →  override (env)
    <repo_root>/config/           →  default (bundled with the repo)

Missing fields degrade to `"[확인 필요]"` and emit a `logging.warning` so the
pipeline never crashes on an incomplete company config. The composition
pipeline is expected to surface those placeholders to the analyst.
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_log = logging.getLogger("kimbiseo.proposal_data")

_MISSING = "[확인 필요]"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG_DIR = _PROJECT_ROOT / "config"

CONFIG_DIR = Path(
    os.environ.get("KIMBISEO_PROPOSAL_CONFIG_DIR", str(_DEFAULT_CONFIG_DIR))
)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class CompanyData:
    name: str = _MISSING
    ceo: str = _MISSING
    business_area: str = _MISSING
    address: str = _MISSING
    phone: str = _MISSING
    fax: str = _MISSING
    founded: str = _MISSING
    history: list[str] = field(default_factory=list)
    financials: list[dict] = field(default_factory=list)
    org_chart: "OrgNode | None" = None
    personnel: list["Person"] = field(default_factory=list)
    similar_projects: list["Project"] = field(default_factory=list)


@dataclass
class ClientData:
    agency: str = _MISSING
    display_name: str = _MISSING
    salutation: str = "○○ 이사장 귀하"
    logo_path: str = ""


@dataclass
class Person:
    name: str = _MISSING
    role: str = _MISSING
    grade: str = _MISSING
    age: str = _MISSING
    certs: str = _MISSING
    career: list[dict] = field(default_factory=list)


@dataclass
class Project:
    name: str = _MISSING
    period: str = _MISSING
    amount: str = _MISSING
    client: str = _MISSING
    role: str = ""


@dataclass
class OrgNode:
    name: str = _MISSING
    children: list["OrgNode"] = field(default_factory=list)


@dataclass
class ScheduleTask:
    name: str = _MISSING
    start_frac: float = 0.0
    end_frac: float = 1.0


# ---------------------------------------------------------------------------
# YAML loaders
# ---------------------------------------------------------------------------


def _resolve_dir(config_dir: Path | str | None) -> Path:
    if config_dir is None:
        return CONFIG_DIR
    return Path(config_dir)


def _load_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        _log.warning("config file missing: %s — using empty/placeholder data", path)
        return {}
    except (OSError, yaml.YAMLError) as exc:
        _log.warning("config file unreadable %s: %s — using placeholders", path, exc)
        return {}


def _get(d: dict, key: str, default: Any = _MISSING) -> Any:
    if not isinstance(d, dict):
        _log.warning("config field missing: %s (parent not a dict)", key)
        return default
    val = d.get(key)
    if val is None or val == "":
        _log.warning("config field missing: %s", key)
        return default
    return val


def _build_org(raw: Any) -> OrgNode | None:
    if not isinstance(raw, dict):
        return None
    children_raw = raw.get("children") or []
    children = [c for c in (_build_org(item) for item in children_raw) if c is not None]
    return OrgNode(name=str(raw.get("name") or _MISSING), children=children)


def load_company(config_dir: Path | str | None = None) -> CompanyData:
    base = _resolve_dir(config_dir)
    raw = _load_yaml(base / "company.yaml")
    co = raw.get("company") if isinstance(raw, dict) else {}
    co = co if isinstance(co, dict) else {}

    history = raw.get("history") if isinstance(raw, dict) else None
    history = co.get("history") if not history else history
    if not isinstance(history, list):
        history = []

    financials = raw.get("financials") if isinstance(raw, dict) else []
    if not isinstance(financials, list):
        financials = []

    org_raw = raw.get("org_chart") if isinstance(raw, dict) else None
    org = _build_org(org_raw)

    personnel_raw = raw.get("personnel") if isinstance(raw, dict) else []
    personnel: list[Person] = []
    if isinstance(personnel_raw, list):
        for p in personnel_raw:
            if not isinstance(p, dict):
                continue
            career_raw = p.get("career") or []
            career = [c for c in career_raw if isinstance(c, dict)]
            personnel.append(
                Person(
                    name=_get(p, "name"),
                    role=_get(p, "role"),
                    grade=_get(p, "grade"),
                    age=_get(p, "age"),
                    certs=_get(p, "certs"),
                    career=career,
                )
            )

    projects_raw = raw.get("similar_projects") if isinstance(raw, dict) else []
    projects: list[Project] = []
    if isinstance(projects_raw, list):
        for pr in projects_raw:
            if not isinstance(pr, dict):
                continue
            projects.append(
                Project(
                    name=_get(pr, "name"),
                    period=_get(pr, "period"),
                    amount=_get(pr, "amount"),
                    client=_get(pr, "client"),
                    role=str(pr.get("role") or ""),
                )
            )

    return CompanyData(
        name=_get(co, "name"),
        ceo=_get(co, "ceo"),
        business_area=_get(co, "business_area"),
        address=_get(co, "address"),
        phone=_get(co, "phone"),
        fax=_get(co, "fax"),
        founded=str(_get(co, "founded")),
        history=[str(h) for h in history],
        financials=financials,
        org_chart=org,
        personnel=personnel,
        similar_projects=projects,
    )


def load_client(agency: str, config_dir: Path | str | None = None) -> ClientData:
    base = _resolve_dir(config_dir)
    raw = _load_yaml(base / "clients.yaml")
    if not isinstance(raw, dict):
        raw = {}
    entry = raw.get(agency)
    if not isinstance(entry, dict):
        if entry is not None:
            _log.warning("clients.yaml entry for %s malformed; using _default", agency)
        entry = raw.get("_default") or {}
        if not isinstance(entry, dict):
            entry = {}
    return ClientData(
        agency=agency,
        display_name=str(entry.get("display_name") or agency or _MISSING),
        salutation=str(entry.get("salutation") or "○○ 이사장 귀하"),
        logo_path=str(entry.get("logo_path") or ""),
    )


def load_schedule_template(config_dir: Path | str | None = None) -> list[ScheduleTask]:
    base = _resolve_dir(config_dir)
    raw = _load_yaml(base / "schedule_template.yaml")
    if not isinstance(raw, list):
        return []
    tasks: list[ScheduleTask] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start_frac", 0.0))
            end = float(item.get("end_frac", 1.0))
        except (TypeError, ValueError):
            _log.warning("schedule_template entry has non-numeric fraction: %r", item)
            start, end = 0.0, 1.0
        tasks.append(
            ScheduleTask(
                name=str(item.get("name") or _MISSING),
                start_frac=max(0.0, min(1.0, start)),
                end_frac=max(0.0, min(1.0, end)),
            )
        )
    return tasks


# ---------------------------------------------------------------------------
# Markdown renderers
# ---------------------------------------------------------------------------


def _md_table(header: list[str], rows: list[list[str]]) -> str:
    head = "| " + " | ".join(header) + " |"
    sep = "|" + "|".join(["---"] * len(header)) + "|"
    body = "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in rows)
    return "\n".join([head, sep, body]) if body else "\n".join([head, sep])


def render_general_status_table(company: CompanyData) -> str:
    """일반현황 표 — 회사명/대표자/사업분야/주소/전화/팩스/설립년도/주요연혁."""
    history_text = " / ".join(company.history) if company.history else _MISSING
    rows = [
        ["회사명", company.name],
        ["대표자", company.ceo],
        ["사업분야", company.business_area],
        ["주소", company.address],
        ["전화", company.phone],
        ["팩스", company.fax],
        ["설립년도", company.founded],
        ["주요연혁", history_text],
    ]
    return _md_table(["구분", "내용"], rows)


def render_financials_table(financials: list[dict]) -> str:
    """경영상태 표 (최근 3개년) — 매출액/당기순이익/총자산/총부채/총자본금."""
    years: list[str] = []
    rev: list[str] = []
    ni: list[str] = []
    ta: list[str] = []
    tl: list[str] = []
    cap: list[str] = []
    for entry in financials[:3]:
        if not isinstance(entry, dict):
            continue
        years.append(str(entry.get("year") or _MISSING))
        rev.append(str(entry.get("revenue") or _MISSING))
        ni.append(str(entry.get("net_income") or _MISSING))
        ta.append(str(entry.get("total_assets") or _MISSING))
        tl.append(str(entry.get("total_liabilities") or _MISSING))
        cap.append(str(entry.get("capital") or _MISSING))
    while len(years) < 3:
        years.append(_MISSING)
        rev.append(_MISSING)
        ni.append(_MISSING)
        ta.append(_MISSING)
        tl.append(_MISSING)
        cap.append(_MISSING)
    header = ["구분", f"{years[0]}", f"{years[1]}", f"{years[2]}"]
    rows = [
        ["매출액", rev[0], rev[1], rev[2]],
        ["당기순이익", ni[0], ni[1], ni[2]],
        ["총자산", ta[0], ta[1], ta[2]],
        ["총부채", tl[0], tl[1], tl[2]],
        ["총자본금", cap[0], cap[1], cap[2]],
    ]
    return _md_table(header, rows)


def render_personnel_summary_table(personnel: list[Person]) -> str:
    """투입인력 요약 표 — 구분/성명(연령)/참여기간/기술등급/직위/자격증/유사분야경력."""
    header = ["구분", "성명(연령)", "참여기간", "기술등급", "직위", "자격증", "유사분야경력"]
    rows: list[list[str]] = []
    for idx, p in enumerate(personnel, start=1):
        name_age = f"{p.name}({p.age})"
        period = next(
            (str(c.get("period") or _MISSING) for c in p.career if isinstance(c, dict)),
            _MISSING,
        )
        similar = str(len(p.career)) + "건" if p.career else _MISSING
        rows.append([str(idx), name_age, period, p.grade, p.role, p.certs, similar])
    if not rows:
        rows = [["1", _MISSING, _MISSING, _MISSING, _MISSING, _MISSING, _MISSING]]
    return _md_table(header, rows)


def render_personnel_cards(personnel: list[Person]) -> str:
    """개인별 이력 카드 — 인당 1블록 (기본정보 표 + 경력사항 표)."""
    if not personnel:
        return "(투입인력 정보 [확인 필요])"
    blocks: list[str] = []
    for p in personnel:
        info = _md_table(
            ["구분", "내용"],
            [
                ["성명", p.name],
                ["연령", p.age],
                ["직책/등급", f"{p.role} / {p.grade}"],
                ["자격증", p.certs],
            ],
        )
        career_rows = []
        for c in p.career:
            if not isinstance(c, dict):
                continue
            career_rows.append([
                str(c.get("project") or _MISSING),
                str(c.get("period") or _MISSING),
                str(c.get("duty") or _MISSING),
                str(c.get("client") or _MISSING),
                str(c.get("note") or ""),
            ])
        if not career_rows:
            career_rows = [[_MISSING] * 5]
        career = _md_table(
            ["사업명", "참여기간", "담당업무", "발주처", "비고"], career_rows
        )
        blocks.append(f"#### {p.name} 이력 카드\n\n{info}\n\n경력사항\n\n{career}")
    return "\n\n".join(blocks)


def render_similar_projects_table(projects: list[Project]) -> str:
    """유사용역 수행실적 표 (최근 3년) — 계약명/계약기간/계약금액/발주처/비고."""
    header = ["계약명", "계약기간", "계약금액", "발주처", "비고"]
    rows = [[p.name, p.period, p.amount, p.client, p.role or ""] for p in projects]
    if not rows:
        rows = [[_MISSING, _MISSING, _MISSING, _MISSING, ""]]
    return _md_table(header, rows)


def render_gantt_table(tasks: list[ScheduleTask], period_months: int) -> str:
    """용역수행 일정 (간트차트) — 과업내용 + N month columns; ███ for active months."""
    months = max(1, int(period_months))
    header = ["과업내용"] + [f"{m}개월" for m in range(1, months + 1)]
    rows: list[list[str]] = []
    for task in tasks:
        start_m = int(task.start_frac * months)
        end_m = max(start_m + 1, int(task.end_frac * months))
        cells = [task.name]
        for m in range(months):
            cells.append("███" if start_m <= m < end_m else "")
        rows.append(cells)
    if not rows:
        rows = [[_MISSING] + [""] * months]
    return _md_table(header, rows)


# ---------------------------------------------------------------------------
# RequirementsLedger (Phase D — W1 L0–L4, Task T1)
#
# Consolidates the untyped dict shape coming out of services.rfp_extract
# (and optionally services.propose_pipeline._extract_rfp_structure) into a
# typed ledger that L1 (Win-Theme Strategist), L2 (section agents), and L3
# (Compliance / Evaluation gates) can read against. Deterministic req_ids
# let L3 gate reports quote requirements back to the user by ID.
# ---------------------------------------------------------------------------


@dataclass
class LedgerEntry:
    req_id: str
    requirement_text: str
    source_section: str
    weight: float = 0.0


@dataclass
class RequirementsLedger:
    entries: list[LedgerEntry] = field(default_factory=list)
    detected_fields: dict[str, str] = field(default_factory=dict)
    required_sections: list[str] = field(default_factory=list)


def _req_id_for(title: str, content: str) -> str:
    """Stable 8-hex-char ID derived from (title, content).

    Same input → same id, so a ledger rebuilt from an identical parser run is
    bit-stable. Different content under the same title produces a different id,
    which matters for gate-report traceability. MD5 is fine here — the threat
    model is "stable cross-run identifier," not collision resistance.
    """
    digest = hashlib.md5(f"{title}\n{content}".encode("utf-8")).hexdigest()
    return f"REQ-{digest[:8]}"


def build_requirements_ledger(
    extracted: dict,
    *,
    weights: dict[str, float] | None = None,
    required_sections: list[str] | None = None,
) -> RequirementsLedger:
    """Consolidate RFP parser output into a typed requirements ledger.

    `extracted` is the dict returned by services.rfp_extract.extract_rfp —
    expected to carry `sections: list[{title, content}]` plus
    `detected_fields: dict`. Malformed or missing keys degrade to empty
    collections rather than raising; a non-dict section item is skipped.
    Each section becomes one LedgerEntry; empty section content yields the
    `[확인 필요]` placeholder so downstream gates can flag the gap explicitly.
    """
    sections_raw = extracted.get("sections") if isinstance(extracted, dict) else None
    if not isinstance(sections_raw, list):
        sections_raw = []

    weights = weights or {}
    entries: list[LedgerEntry] = []
    for sec in sections_raw:
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or _MISSING)
        content_raw = sec.get("content")
        text = str(content_raw).strip() if content_raw else ""
        entries.append(
            LedgerEntry(
                req_id=_req_id_for(title, text),
                requirement_text=text or _MISSING,
                source_section=title,
                weight=float(weights.get(title, 0.0)),
            )
        )

    detected = extracted.get("detected_fields") if isinstance(extracted, dict) else None
    if not isinstance(detected, dict):
        detected = {}
    detected_fields = {str(k): str(v) for k, v in detected.items()}

    return RequirementsLedger(
        entries=entries,
        detected_fields=detected_fields,
        required_sections=list(required_sections) if required_sections else [],
    )
