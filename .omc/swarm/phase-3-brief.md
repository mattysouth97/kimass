# Phase 3 agent brief — staged for spawn after Phase 1+2 complete

> Pre-staged by team-lead at swarm-init time so spawn can be immediate once
> phase-1-finalize and phase-2-data both report green. Lift the prompt below
> directly into the next Agent() call.

## Spawn invocation

```
Agent(
  description="Phase 3: Shared ProposalDocument model",
  subagent_type="oh-my-claudecode:executor",
  team_name="kimbiseo-swarm-20260515",
  name="phase-3-doc-model",
  isolation="worktree",
  prompt=<see PROMPT below>
)
```

Before spawning: merge phase-1 and phase-2 branches into a fresh base branch
(`phase-12-merged`) so phase-3's worktree has both predecessors' work
available. Phase 3 imports Phase 2's dataclasses; it does NOT import Phase 1
(Phase 5 wires finalize into the pipeline). But the merged base prevents
later integration conflicts in Phase 5.

If phase-1 or phase-2 reports anything other than green tests, DO NOT spawn
phase-3 — surface to user first.

---

## PROMPT

You are agent `phase-3-doc-model` on team `kimbiseo-swarm-20260515`, executing Phase 3 of the kimbiseo proposal-quality upgrade. Phase 1 (services/proposal_finalize.py) and Phase 2 (services/proposal_data.py + services/chart_render.py + services/fonts.py + config/*.yaml) are already merged into your worktree base.

## Read first
1. `.omc/plans/proposal-quality-upgrade.md` §3.3 "Phase 3 — Workstream B: Shared document model"
2. `docs/proposal_quality_upgrade.md` §2.2 (structure) + §2.4 (bullet hierarchy n·Ÿ·-)
3. `services/proposal_data.py` (Phase 2) — the dataclasses you'll import: `CompanyData`, `ClientData`, `Person`, `Project`, `OrgNode`, `ScheduleTask`, plus the 6 markdown renderers
4. `skills/propose/references/outline-prompt.md` + `skills/propose/references/draft-prompt.md` — your editing targets
5. `CLAUDE.md` "Bundled skills" section — bundled skill files require noting the upstream hash in commit messages when edited

## What to build

### 1. `services/proposal_document.py` (NEW)

Dataclasses:
- `Block` (Protocol or sum type): `HeadingBlock(level: int, text: str)`, `BodyBlock(level: int, marker: str, text: str)` (marker ∈ `{"n","Ÿ","-","ㆍ"}` per §2.4), `TableBlock(rows: list[list[str]], caption: str = "")`, `ImageBlock(path: Path, caption: str = "")`, `PageDividerBlock()`
- `Chapter(number: int, title: str, blocks: list[Block])`
- `CoverPage(client_logo_path: Path | None, project_title: str, performing_org: str)`
- `SubmissionForm(project_title, performer_org, pm_name, project_period, participant_count, contact)`
- `FooterSpec(left_text: str, right_text: str)`
- `ProposalDocument(cover, submission_form, toc_placeholder, chapters: list[Chapter], footer)`

Functions:
- `to_korean_hierarchy(md: str) -> list[Block]` — parse markdown subset (`#/##/###` → headings; `-/*` nested by indent → BodyBlocks with marker `n`/`Ÿ`/`-`; `|...|` tables → TableBlocks; `<표 제목>`/`<그림 제목>` captions). Map markdown level → Korean marker per §2.4. Empty lines → ignored. Code blocks → BodyBlock with no marker.
- `build_document(proposal_final_md: str, intake: dict, company: CompanyData, client: ClientData, schedule: list[ScheduleTask]) -> ProposalDocument` — assemble:
  - **Cover**: client.logo_path + intake.detected_fields["project_title"] + company.name
  - **SubmissionForm**: from intake.detected_fields + company.pm + client.salutation
  - **Chapter 01 (업체 일반사항)**: 100% config-derived; uses `proposal_data.render_general_status_table`, `render_financials_table`, embedded org-chart PNG (call `chart_render.render_org_chart_png` once with `out_path` in a tmp dir, store path in ImageBlock), `render_personnel_summary_table`, `render_personnel_cards`, `render_similar_projects_table`. Each section gets its own HeadingBlock(level=2).
  - **Chapter 02 (용역수행계획)**: mix. config provides 능력/일정 section (rendered via `render_gantt_table` + 과업 수행조직도 PNG). LLM provides 용역수행 방법 (배경·필요성, 목적·내용·범위) — extracted from `proposal_final_md` by `<!-- ch:2 -->` tag (see prompt tagging below).
  - **Chapter 03 (용역추진전략)**: LLM body bulk. All `proposal_final_md` content NOT tagged `<!-- ch:2 -->` lands here. Untagged content defaults to Ch03.
  - **Footer**: `FooterSpec(left=project_title, right=company.name)`

Implementation notes:
- The chapter-routing scanner: walk `proposal_final_md` top-down, track current chapter tag (default Ch03), when `<!-- ch:2 -->` seen switch to Ch02, when `<!-- ch:3 -->` seen switch to Ch03. Strip the tag comments from the routed content.
- Use `tempfile.TemporaryDirectory()` for the chart PNGs that get embedded; return the ProposalDocument with absolute paths so writers can `add_picture` them later. The temp dir lifetime is managed by the caller (Phase 5 will pass an explicit `chart_dir` in the next phase).

### 2. Edit `skills/propose/references/outline-prompt.md`

Add an instruction (in the existing Korean style) telling the LLM to tag each generated section with either `<!-- ch:2 -->` or `<!-- ch:3 -->` based on whether it belongs to 용역수행계획 (Ch02) or 용역추진전략 (Ch03). Untagged content defaults to Ch03 (safe fallback).

### 3. Edit `skills/propose/references/draft-prompt.md`

Add: TBD markers should be emitted with explicit priority: `· TBD(P0)` for budget/pricing/contract-amount items, `· TBD(P1)` for everything else. This lets `proposal_finalize.classify_tbd_priority` be exact instead of heuristic.

**Important per CLAUDE.md**: these are bundled vendored skill files. The commit message MUST note "upstream prompt-template edit; kimbiseo-local change" and reference the rationale. Don't sweep these into a generic commit.

### 4. Tests (`tests/services/test_proposal_document.py`)

- `to_korean_hierarchy`: each markdown level → correct Block type + marker
  - `# X` → HeadingBlock(level=1, text="X")
  - `- X` (top) → BodyBlock(level=1, marker="n", text="X")
  - `  - X` (1-indent) → BodyBlock(level=2, marker="Ÿ")
  - `    - X` (2-indent) → BodyBlock(level=3, marker="-")
  - `|a|b|\n|---|---|\n|c|d|` → TableBlock(rows=[[a,b],[c,d]])
- `build_document` chapter routing:
  - All `<!-- ch:2 -->` content lands in Ch02
  - Untagged content lands in Ch03
  - Mixed input correctly split
- Ch01 fully populated from `CompanyData` fixture (no LLM content present)
- ProposalDocument round-trips through `to_korean_hierarchy` without losing structure

## Verification

```
.venv/Scripts/python.exe -m pytest tests/services/test_proposal_document.py tests/services/test_proposal_data.py tests/services/test_chart_render.py -q 2>&1 | tail -10
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -10
```

Both green. Bundled skill files edited cleanly.

## Constraints

- Worktree isolation; commit to branch `phase-3-doc-model`.
- NO `git commit --amend` without pathspec.
- NO `importlib.reload`.
- DO NOT touch `services/propose_pipeline.py`, `services/pdf_writer.py`, `services/docx_writer.py`, `services/hwpx_runner.py` — those are Phase 4's territory.
- DO NOT call `proposal_finalize.finalize` from `build_document` — Phase 5 wires that. `build_document` receives an already-finalized markdown string.
- Don't start the bot.
- For the bundled skill file edits: separate commit, message references the change rationale per CLAUDE.md.

## When done

SendMessage to `team-lead`:
- Files created/modified
- pytest results
- Branch name
- Any surprises about the markdown→hierarchy mapping (edge cases) — Phase 4 writers will need to know about them
