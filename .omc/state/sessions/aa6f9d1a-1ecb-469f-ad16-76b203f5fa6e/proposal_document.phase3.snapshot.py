"""Workstream B — shared, format-agnostic ProposalDocument model.

The compose stage of ``propose_pipeline.py`` builds one ``ProposalDocument``
from the finalized markdown + config dataclasses + RFP intake; each writer
(pdf / docx / hwpx) then renders that single model into its native format.
Avoids triplicating cover/divider/TOC/bullet-hierarchy logic across three
writers ("deep module" — structure defined once, primitives per writer).

The model carries three things:
  - **Korean public-RFP scaffolding** — cover, 제출문, TOC, chapter dividers,
    page-number footer (roadmap §2.2, §2.6)
  - **Body blocks** — heading / paragraph (with Korean n·Ÿ·- marker by level,
    roadmap §2.4) / table (markdown source preserved) / image (with caption)
    / chapter divider
  - **Chapter routing** — three fixed chapters (업체 일반사항 / 용역수행계획 /
    용역추진전략). Ch01 is 100% config data (no LLM); Ch02 mixes config
    (능력·일정 table) with LLM content; Ch03 carries the LLM body bulk.

LLM-emitted content is routed to chapters by HTML comment tags ``<!-- ch:2 -->``
and ``<!-- ch:3 -->`` (see ``skills/propose/references/outline-prompt.md`` and
``draft-prompt.md``). Untagged content defaults to Ch03 — a safe fallback that
never silently drops content.

See .omc/plans/proposal-quality-upgrade.md Phase 3.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Union

from services import proposal_data as pd

_MISSING = "[확인 필요]"
_ORG_CHART_SENTINEL = "<org_chart>"
_TASK_ORG_CHART_SENTINEL = "<task_org_chart>"


# ---------------------------------------------------------------------------
# Block model — what each writer can render
# ---------------------------------------------------------------------------


@dataclass
class HeadingBlock:
    level: int  # 1..3 — markdown #/##/###
    text: str


@dataclass
class ParagraphBlock:
    level: int  # 1..4 — drives the Korean marker
    marker: str  # "n" / "Ÿ" / "-" / "ㆍ"
    text: str


@dataclass
class TableBlock:
    """Markdown table source preserved so per-format writers can re-parse.

    ``caption`` is the ``<표 제목>`` line that preceded (or followed) the table,
    if any — captured at parse time so writers can render `< 표 제목 >`
    above the table per Gold Standard convention.
    """

    markdown: str
    caption: str = ""


@dataclass
class ImageBlock:
    path: str  # may be a sentinel like "<org_chart>" — Phase 4 writers swap in real paths
    caption: str = ""


@dataclass
class DividerBlock:
    chapter_no: int
    chapter_title: str


Block = Union[HeadingBlock, ParagraphBlock, TableBlock, ImageBlock, DividerBlock]


# ---------------------------------------------------------------------------
# Top-level document scaffolding
# ---------------------------------------------------------------------------


@dataclass
class CoverPage:
    client_logo_path: str
    project_name: str
    organization_name: str  # 수행기관 (e.g. 더키(주))


@dataclass
class SubmissionForm:
    project_name: str
    organization: str  # 수행기관 (대표기관)
    pm: str
    period: str
    participants: str  # 참여인력 요약 (e.g. "29인")
    contact: str  # 실무담당자
    salutation: str  # "○○ 이사장 귀하"
    submitted_at: str  # YYYY.MM.DD or [확인 필요]


@dataclass
class TocEntry:
    chapter_no: int
    title: str


@dataclass
class FooterSpec:
    project_name: str  # left — 용역명
    organization: str  # right — 수행기관


@dataclass
class Chapter:
    number: int  # 1..3
    title: str  # 업체 일반사항 / 용역수행계획 / 용역추진전략
    blocks: list[Block] = field(default_factory=list)


@dataclass
class ProposalDocument:
    cover: CoverPage
    submission_form: SubmissionForm
    toc: list[TocEntry]
    chapters: list[Chapter]
    footer: FooterSpec


# ---------------------------------------------------------------------------
# Markdown → Korean-hierarchy transform
# ---------------------------------------------------------------------------


# Korean public-RFP bullet markers, indexed by level (1-based).
_MARKERS_BY_LEVEL = {1: "n", 2: "Ÿ", 3: "-", 4: "ㆍ"}
_MAX_MARKER_LEVEL = 4

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*\S)\s*$")
_BULLET_RE = re.compile(r"^(?P<indent>[ \t]*)[-*]\s+(?P<text>.*\S)\s*$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:-]+\|[\s:|-]+$")
_CAPTION_RE = re.compile(r"^\s*<\s*(표|그림)\b[^>]*>\s*$")
_CHAPTER_TAG_RE = re.compile(r"<!--\s*ch:(\d+)\s*-->")


def _indent_to_level(indent: str) -> int:
    """Bullet indent (spaces + tabs) → nesting level (1-based, capped)."""
    # Tab counts as 4 spaces (markdown convention).
    width = sum(4 if ch == "\t" else 1 for ch in indent)
    # 0 spaces → level 1, 2-3 → level 2, 4-5 → level 3, ≥6 → level 4
    if width <= 1:
        return 1
    if width <= 3:
        return 2
    if width <= 5:
        return 3
    return _MAX_MARKER_LEVEL


def to_korean_hierarchy(md: str) -> list[Block]:
    """Markdown → ordered list of ``Block`` carrying the Korean n·Ÿ·- hierarchy.

    Mapping (roadmap §2.4):
      - ``#`` / ``##`` / ``###`` → ``HeadingBlock(level=1..3)``
      - ``-`` / ``*`` at column 0 → ``ParagraphBlock(level=1, marker="n")``
      - one-level nested → level 2 (marker "Ÿ")
      - two-level nested → level 3 (marker "-")
      - deeper → level 4 (marker "ㆍ")
      - ``| .. |`` table rows (with ``---`` separator) → ``TableBlock`` whose
        ``markdown`` keeps the original source so writers can re-parse
      - ``<표 제목 ...>`` / ``<그림 제목 ...>`` captions attach to the adjacent
        table or image block (preceding line preferred, next line as fallback)
      - HTML chapter-routing tags (``<!-- ch:N -->``) are stripped here — the
        ``build_document`` step uses them upstream of this transform

    Empty lines act as block separators and are not emitted as blocks.
    """
    # Strip the routing tags — they're consumed by build_document before this
    # call, but defensively drop any stragglers so they don't leak into output.
    md = _CHAPTER_TAG_RE.sub("", md)

    lines = md.split("\n")
    blocks: list[Block] = []
    pending_caption: str = ""  # caption seen on previous non-empty line

    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        line = raw.rstrip()

        if not line.strip():
            i += 1
            continue

        # Caption — attach to the next table/image; or, if the previous block
        # is already a table/image, attach retroactively.
        m_cap = _CAPTION_RE.match(line)
        if m_cap:
            caption_text = line.strip().strip("<>").strip()
            if blocks and isinstance(blocks[-1], (TableBlock, ImageBlock)) and not blocks[-1].caption:
                blocks[-1].caption = caption_text
            else:
                pending_caption = caption_text
            i += 1
            continue

        # Heading
        m_h = _HEADING_RE.match(line)
        if m_h:
            level = len(m_h.group(1))
            blocks.append(HeadingBlock(level=level, text=m_h.group(2).strip()))
            pending_caption = ""  # captions don't carry over a heading
            i += 1
            continue

        # Table — gather contiguous "| ... |" lines that include a separator row
        if _TABLE_ROW_RE.match(line):
            j = i
            table_lines: list[str] = []
            has_separator = False
            while j < n and _TABLE_ROW_RE.match(lines[j].rstrip()):
                if _TABLE_SEP_RE.match(lines[j].rstrip()):
                    has_separator = True
                table_lines.append(lines[j].rstrip())
                j += 1
            if has_separator and len(table_lines) >= 2:
                tbl = TableBlock(markdown="\n".join(table_lines), caption=pending_caption)
                blocks.append(tbl)
                pending_caption = ""
                i = j
                continue
            # Not a real table — fall through; treat first line as paragraph.

        # Bullet
        m_b = _BULLET_RE.match(raw)
        if m_b:
            level = _indent_to_level(m_b.group("indent"))
            marker = _MARKERS_BY_LEVEL[level]
            blocks.append(
                ParagraphBlock(level=level, marker=marker, text=m_b.group("text").strip())
            )
            pending_caption = ""
            i += 1
            continue

        # Image sentinel — accept either a bare sentinel line ``<org_chart>``
        # or a markdown image ``![caption](path)``.
        stripped = line.strip()
        if stripped in (_ORG_CHART_SENTINEL, _TASK_ORG_CHART_SENTINEL):
            blocks.append(ImageBlock(path=stripped, caption=pending_caption))
            pending_caption = ""
            i += 1
            continue

        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", stripped)
        if m_img:
            blocks.append(
                ImageBlock(path=m_img.group(2), caption=m_img.group(1) or pending_caption)
            )
            pending_caption = ""
            i += 1
            continue

        # Plain prose → level-1 paragraph WITHOUT a marker. We still represent
        # it as ParagraphBlock so writers have one paragraph type to render;
        # an empty marker tells the renderer to skip the bullet glyph.
        blocks.append(ParagraphBlock(level=1, marker="", text=stripped))
        pending_caption = ""
        i += 1

    return blocks


# ---------------------------------------------------------------------------
# Chapter routing — split LLM markdown by <!-- ch:N --> tags
# ---------------------------------------------------------------------------


def _split_chapters_by_tag(md: str) -> dict[int, str]:
    """Split *md* into a {chapter_no: chunk_md} dict by ``<!-- ch:N -->`` tags.

    - Content before the first tag (and any content tagged ``<!-- ch:3 -->``
      or untagged) lands in chapter 3.
    - Content tagged ``<!-- ch:2 -->`` lands in chapter 2.
    - Other chapter numbers are routed by their tag verbatim (forward-compat).
    """
    chunks: dict[int, list[str]] = {2: [], 3: []}
    # Iterate by tag matches; each tag claims content up to the next tag.
    matches = list(_CHAPTER_TAG_RE.finditer(md))
    if not matches:
        chunks[3].append(md.strip())
    else:
        # Anything before the first tag is implicit Ch03.
        prefix = md[: matches[0].start()].strip()
        if prefix:
            chunks[3].append(prefix)
        for idx, m in enumerate(matches):
            ch = int(m.group(1))
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md)
            body = md[start:end].strip()
            if not body:
                continue
            chunks.setdefault(ch, []).append(body)

    return {ch: "\n\n".join(parts).strip() for ch, parts in chunks.items() if parts}


# ---------------------------------------------------------------------------
# Intake helpers — survive both attr-style and dict-style intake objects
# ---------------------------------------------------------------------------


def _intake_field(intake, name: str, default: str = _MISSING) -> str:
    """Pull ``name`` from intake's ``detected_fields`` dict (or attribute).

    Real intake is a plain dict ({"detected_fields": {...}, ...}); tests may
    pass any object with a similar shape — be liberal.
    """
    detected: dict = {}
    if isinstance(intake, dict):
        detected = intake.get("detected_fields") or {}
        # also accept top-level keys as a fallback
        top = intake.get(name)
        if top:
            return str(top)
    else:
        detected = getattr(intake, "detected_fields", {}) or {}
        top = getattr(intake, name, None)
        if top:
            return str(top)
    if isinstance(detected, dict):
        val = detected.get(name)
        if val:
            return str(val)
    return default


# ---------------------------------------------------------------------------
# Chapter 01 — pure config-driven content
# ---------------------------------------------------------------------------


def _build_chapter_01(company: pd.CompanyData) -> Chapter:
    """Ch01 — 업체 일반사항. 100% from CompanyData; no LLM."""
    blocks: list[Block] = []

    # 1. 일반현황
    blocks.append(HeadingBlock(level=2, text="1. 일반현황"))
    blocks.append(
        TableBlock(
            markdown=pd.render_general_status_table(company),
            caption="표 1. 일반현황",
        )
    )

    # 2. 경영상태 + 조직도
    blocks.append(HeadingBlock(level=2, text="2. 경영상태 및 조직"))
    blocks.append(
        TableBlock(
            markdown=pd.render_financials_table(company.financials),
            caption="표 2. 경영상태 (최근 3개년, 단위: 백만원)",
        )
    )
    # Sentinel — Phase 4 writers (pdf/docx/hwpx) render the org chart PNG at
    # this point, using chart_render.render_org_chart_png + the loaded
    # ``company.org_chart`` tree.
    blocks.append(
        ImageBlock(path=_ORG_CHART_SENTINEL, caption="그림 1. 조직도")
    )

    # 3. 인력 투입 및 배치
    blocks.append(HeadingBlock(level=2, text="3. 인력 투입 및 배치"))
    blocks.append(
        TableBlock(
            markdown=pd.render_personnel_summary_table(company.personnel),
            caption="표 3. 투입인력 요약",
        )
    )
    # 개인별 이력카드 — the renderer returns a multi-block string with #### headings
    # and nested tables; treat as a TableBlock-with-pre-rendered-markdown so the
    # per-format writers re-parse it. We keep it as one block to preserve grouping.
    blocks.append(
        TableBlock(
            markdown=pd.render_personnel_cards(company.personnel),
            caption="표 4. 개인별 이력카드",
        )
    )

    # 4. 유사용역 수행실적
    blocks.append(HeadingBlock(level=2, text="4. 유사용역 수행실적"))
    blocks.append(
        TableBlock(
            markdown=pd.render_similar_projects_table(company.similar_projects),
            caption="표 5. 유사용역 수행실적 (최근 3년, 단위: 천원)",
        )
    )

    return Chapter(number=1, title="업체 일반사항", blocks=blocks)


# ---------------------------------------------------------------------------
# Chapter 02 — config (능력 + 일정) + LLM (방법 routed via tag)
# ---------------------------------------------------------------------------


def _period_months_from_intake(intake) -> int:
    """Best-effort extraction of the 사업기간 in months from intake.

    Look for ``period_months`` / ``period`` keys; fall back to scanning the
    string for ``N개월``. Default 6 — schedule template still scales.
    """
    if isinstance(intake, dict):
        explicit = intake.get("period_months")
        if isinstance(explicit, (int, float)) and explicit > 0:
            return int(explicit)
        period_str = intake.get("detected_fields", {}).get("period") if isinstance(intake.get("detected_fields"), dict) else None
        period_str = period_str or intake.get("period") or ""
    else:
        explicit = getattr(intake, "period_months", None)
        if isinstance(explicit, (int, float)) and explicit > 0:
            return int(explicit)
        period_str = getattr(intake, "period", "") or ""
    if isinstance(period_str, str):
        m = re.search(r"(\d{1,2})\s*개월", period_str)
        if m:
            return int(m.group(1))
    return 6


def _build_chapter_02(
    ch2_md: str,
    schedule: list[pd.ScheduleTask],
    period_months: int,
) -> Chapter:
    """Ch02 — 용역수행계획. Config (간트차트) + LLM-tagged 방법."""
    blocks: list[Block] = []

    # LLM-routed 용역수행 방법 / 능력 — comes first so the LLM content carries
    # the contextual narrative; the gantt table closes the chapter.
    if ch2_md.strip():
        blocks.extend(to_korean_hierarchy(ch2_md))

    blocks.append(HeadingBlock(level=2, text="용역수행 일정 (간트차트)"))
    blocks.append(
        TableBlock(
            markdown=pd.render_gantt_table(schedule, period_months),
            caption=f"표. 용역수행 일정 (총 {period_months}개월)",
        )
    )
    # 과업 수행조직도 sentinel — Phase 4 writers render it via chart_render.
    blocks.append(
        ImageBlock(path=_TASK_ORG_CHART_SENTINEL, caption="그림. 과업 수행조직도")
    )

    return Chapter(number=2, title="용역수행계획", blocks=blocks)


# ---------------------------------------------------------------------------
# Chapter 03 — LLM body bulk (untagged + ch:3-tagged)
# ---------------------------------------------------------------------------


def _build_chapter_03(ch3_md: str) -> Chapter:
    blocks: list[Block] = list(to_korean_hierarchy(ch3_md)) if ch3_md.strip() else []
    return Chapter(number=3, title="용역추진전략", blocks=blocks)


# ---------------------------------------------------------------------------
# Top-level builder
# ---------------------------------------------------------------------------


def build_document(
    proposal_final_md: str,
    intake,
    company: pd.CompanyData,
    client: pd.ClientData,
    schedule: list[pd.ScheduleTask],
) -> ProposalDocument:
    """Assemble a ``ProposalDocument`` from finalized markdown + config.

    Routing: LLM markdown is split by ``<!-- ch:N -->`` tags via
    ``_split_chapters_by_tag``. Untagged content → Ch03 (safe fallback).

    Args:
        proposal_final_md: citation-stripped markdown out of
            ``proposal_finalize.finalize`` — never carries ``[src: ...]`` or
            ``TBD`` substrings.
        intake: the RFP intake dict (or any object with ``detected_fields``).
        company: TheKIE-side data, loaded via ``proposal_data.load_company``.
        client: per-발주처 logo/문구 data, via ``proposal_data.load_client``.
        schedule: standard 용역수행 phases, via
            ``proposal_data.load_schedule_template``.
    """
    project_name = _intake_field(intake, "project_name")
    period = _intake_field(intake, "period")
    pm = _intake_field(intake, "pm")
    participants = _intake_field(intake, "participants")
    contact = _intake_field(intake, "contact")
    submitted_at = _intake_field(intake, "submitted_at", default=_MISSING)

    cover = CoverPage(
        client_logo_path=client.logo_path,
        project_name=project_name,
        organization_name=company.name,
    )

    submission = SubmissionForm(
        project_name=project_name,
        organization=company.name,
        pm=pm,
        period=period,
        participants=participants,
        contact=contact,
        salutation=client.salutation,
        submitted_at=submitted_at,
    )

    chunks = _split_chapters_by_tag(proposal_final_md)
    ch1 = _build_chapter_01(company)
    ch2 = _build_chapter_02(
        chunks.get(2, ""),
        schedule,
        period_months=_period_months_from_intake(intake),
    )
    ch3 = _build_chapter_03(chunks.get(3, ""))

    toc = [
        TocEntry(chapter_no=1, title=ch1.title),
        TocEntry(chapter_no=2, title=ch2.title),
        TocEntry(chapter_no=3, title=ch3.title),
    ]
    footer = FooterSpec(project_name=project_name, organization=company.name)

    return ProposalDocument(
        cover=cover,
        submission_form=submission,
        toc=toc,
        chapters=[ch1, ch2, ch3],
        footer=footer,
    )
