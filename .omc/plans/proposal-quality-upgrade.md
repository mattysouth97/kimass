# Work Plan — Proposal Output Quality Upgrade (Gold Standard)

**Source roadmap:** [docs/proposal_quality_upgrade.md](../../docs/proposal_quality_upgrade.md)
**Mode:** Direct plan (non-interactive). Output only — does NOT auto-execute.
**Scope decisions (confirmed with user):**
1. **Scope:** Full roadmap — all 3 workstreams (A citation/TBD hygiene, B structure/formatting, C data-driven content blocks).
2. **Content data source:** `config/company.yaml` + `config/clients.yaml` committed to the repo.
3. **Output formats:** All three (PDF / HWPX / DOCX) get the formal Korean public-RFP structure.

---

## 1. Requirements Summary

The current RFP→proposal pipeline emits a flat markdown body with `[src: ...]` citation
tokens and `(... · TBD)` markers visible to the 발주처 평가위원, and no formal Korean
public-proposal structure (표지/제출문/목차/Chapter dividers/정형 표·조직도·간트차트).

This plan refactors the compose stage of `services/propose_pipeline.py` so that
`compose_hwpx_draft` produces a 발주처 제출 가능 수준 proposal in PDF, HWPX, **and** DOCX,
while keeping the citation-lint system intact for internal quality tracking.

**The roadmap was written for a different architecture** (`scripts/export_docx.py`, a
`draft_internal.md`/`proposal_final.md` two-file flow, `templates/korean_public_rfp.docx`).
This plan **translates the roadmap's intent onto the actual kimbiseo architecture**:
an in-process pipeline with `pdf_writer.py` / `docx_writer.py` / `hwpx_runner.py`.

### Current-state facts (from codebase audit)

| Area | State | File |
|---|---|---|
| 9-step pipeline | `_expand_draft` (step 6) produces `proposal_md`; `_lint_and_retry` (step 7); `_compose_pdf`/`_compose_docx`/`_compose_hwpx` (step 8) | [services/propose_pipeline.py](../../services/propose_pipeline.py) |
| Citation tokens | `draft-prompt.md` instructs the LLM to emit `[src: ...]` + `(... · TBD)` — confirmed | [skills/propose/references/draft-prompt.md](../../skills/propose/references/draft-prompt.md) |
| `intake` dict | Carries only RFP-derived fields (`full_text`, `sections`, `detected_fields`) + `pricing`/`team`/`differentiators`/`win_themes` placeholders. **Zero** org/financial/personnel/schedule data. | [services/rfp_extract.py](../../services/rfp_extract.py), [services/agent.py](../../services/agent.py) |
| `pdf_writer.py` | fpdf2; renders headings/lists/tables/bold; CJK fonts. **No** cover/footer/page-numbers/images/dividers/bullet-hierarchy/colors. | [services/pdf_writer.py](../../services/pdf_writer.py) |
| `docx_writer.py` | python-docx; headings/lists/tables. **No** cover/footer/page-numbers/images/font-override/dividers. | [services/docx_writer.py](../../services/docx_writer.py) |
| `hwpx_runner.py` | subprocess wrapper; `build`/`md_parser`/`xml_writer`/`analyze_template`. **No** `image_embed` wrapper. hwpx-core CAN embed PNG + render tables; has a `proposal` template but **no** cover/divider/page-number. | [services/hwpx_runner.py](../../services/hwpx_runner.py) |
| Config / company data | No `config/`, no `templates/`, no structured company data anywhere. | — |
| Deps | `python-docx`, `fpdf2`, `Pillow` already vendored. `pyyaml` **not** present — must add. No `cairosvg`/`matplotlib`. | [requirements.txt](../../requirements.txt) |

---

## 2. Architecture Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Citation strip / TBD convert location | New step between `_lint_and_retry` (step 7) and compose (step 8) of `propose_pipeline.py` | Keep `proposal_md` (with tokens) for lint; emit `proposal_final_md` (clean) for compose. Maps the roadmap's `draft_internal.md`/`proposal_final.md` split onto in-memory strings. |
| Document structure | **Shared `ProposalDocument` model** built once; each writer renders it | Avoids triplicating cover/divider/TOC logic across 3 writers. "Deep module" — structure defined once, per-format primitives only. |
| Chart rendering | 조직도 + 과업수행조직도 → **Pillow-drawn PNG**; 간트차트 → **markdown table** | Pillow already vendored (portable Win+Docker). Gantt-as-table works natively in all 3 writers and matches roadmap §2.3.8. Avoids `cairosvg`/`matplotlib`/`graphviz` deps. |
| Company data source | `config/company.yaml` (static TheKIE data) + `config/clients.yaml` (per-발주처 logo/문구) + `config/schedule_template.yaml` (standard task phases, scaled to RFP period) | User-confirmed. Repo-committed, reused across proposals, agency variables swapped per-client. |
| Missing config fields | Graceful `[확인 필요]` placeholder, mirroring the existing `_check_gap_fields` pattern | Pipeline never crashes on incomplete company config. |
| Bullet hierarchy (n·Ÿ·-) | Markdown structure → Korean hierarchy transform in `proposal_document.py`; markers carried as `(level, text)` in the model, rendered per-writer | One transform, three renderers. |
| Chapter mapping | Ch01 = 100% config data (no LLM). Ch02 = config (능력/일정) + LLM (방법). Ch03 = LLM body bulk. `outline-prompt.md`/`draft-prompt.md` tag content for Ch02 vs Ch03; assembly routes by tag, untagged → Ch03. | Roadmap §2.2 fixed structure vs RFP-driven `required_sections`. |
| New dependency | `pyyaml>=6.0` | Config files; tiny ubiquitous dep. |
| No new tools | `compose_hwpx_draft` tool schema unchanged | All work is internal to the compose stage — no agent-facing tool changes, no schema↔function contract changes. |

### New / modified files

**New modules:**
- `services/proposal_finalize.py` — Workstream A: citation strip, TBD convert, P0 gate
- `services/proposal_data.py` — Workstream C: load config YAML, dataclasses, content-block markdown renderers
- `services/chart_render.py` — Workstream C: Pillow PNG renderers for 조직도 / 과업수행조직도
- `services/proposal_document.py` — Workstream B: `ProposalDocument` model + builder + markdown→Korean-hierarchy transform

**New config (skeletons + schema docs shipped; user fills real data):**
- `config/company.yaml`, `config/clients.yaml`, `config/schedule_template.yaml`

**Modified:**
- `services/propose_pipeline.py` — wire finalize + document assembly into step 8
- `services/pdf_writer.py`, `services/docx_writer.py` — render `ProposalDocument`
- `services/hwpx_runner.py` + `_compose_hwpx` — cover/divider/page-number section XML; new `image_embed` wrapper
- `skills/propose/references/outline-prompt.md` + `draft-prompt.md` — tag content for Ch02/Ch03 + emit TBD priority
- `requirements.txt` — add `pyyaml`
- `CLAUDE.md` — update the "Proposal output quality" section status when shipped
- `.env.example` / `CLAUDE.md` env table — document `KIMBISEO_PROPOSAL_CONFIG_DIR` (optional override, default `config/`)

---

## 3. Implementation Steps (Phased)

Phases are ordered by dependency and shippable value. **Phase 1 is independently shippable**
and fixes the most visible defect (internal tokens shown to 평가위원).

### Phase 1 — Workstream A: Citation / TBD hygiene (P0)

**1.1** Create `services/proposal_finalize.py`:
- `strip_citation_tokens(md: str) -> str` — regex-remove all `[src: ...]` tokens (pattern `\[src:\s*[^\]]+\]`), collapse resulting double spaces.
- `convert_tbd_markers(md: str) -> str` — apply roadmap §2.1 conversion table; generic `(... · TBD)` → `"세부 사항은 발주처 협의를 통해 확정"`.
- `classify_tbd_priority(md: str) -> list[dict]` — P0 if a TBD-bearing paragraph mentions 예산/가격/단가/계약금액/규모; else P1.
- `assert_no_p0_tbd(md: str) -> None` — raise `ProposalFinalizeError` (new exception) listing unresolved P0 TBDs.
- `finalize(md: str) -> str` — orchestrates: `assert_no_p0_tbd` → `convert_tbd_markers` → `strip_citation_tokens`.

**1.2** Wire into `services/propose_pipeline.py`: after `_lint_and_retry` returns `proposal_md` (~line 869), before the format branch (~line 883):
```python
proposal_final_md = proposal_finalize.finalize(proposal_md)
```
Pass `proposal_final_md` (not `proposal_md`) to `_compose_pdf` / `_compose_docx` / `_compose_hwpx`. Keep `proposal_md` for the (already-complete) lint step only.

**1.3** P0-TBD gate surfacing: `ProposalFinalizeError` propagates to the agent loop, which sanitizes it into a Korean message ("P0 TBD 미해결 — …") so the user fills the gap and retries. Mirrors the `ProposePipelineNeedsInputError` pattern.

**1.4** Tests: `tests/services/test_proposal_finalize.py` — token stripping, each TBD conversion rule, P0 classification, `assert_no_p0_tbd` raises/passes, `finalize` end-to-end. Update `tests/services/test_propose_pipeline.py` — assert compose receives token-free markdown.

**Phase 1 acceptance:** `[src:` count = 0 and `TBD` count = 0 in the markdown handed to every compose function; unresolved P0 TBD raises a Korean-message error; full suite green.

### Phase 2 — Workstream C: Config + data layer

**2.1** Add `pyyaml>=6.0` to `requirements.txt`; install into `.venv`.

**2.2** Create config skeletons with inline schema docs:
- `config/company.yaml` — `company` (name/ceo/business_area/address/phone/fax/founded/history), `financials` (3-year list: revenue/net_income/total_assets/total_liabilities/capital), `org_chart` (tree), `personnel` (list: name/role/grade/career[]/certs/age), `similar_projects` (list: name/period/amount/client).
- `config/clients.yaml` — dict keyed by agency name → `logo_path`, `salutation` ("○○ 이사장 귀하"), `display_name`; plus a `_default` entry.
- `config/schedule_template.yaml` — standard 용역수행 task phases (분석/설계/개발/통합테스트/시범운영/안정화) as fractional ranges, scaled to the RFP 사업기간 at compose time.

**2.3** Create `services/proposal_data.py`:
- Dataclasses: `CompanyData`, `ClientData`, `Person`, `Project`, `OrgNode`, `ScheduleTask`.
- `load_company(config_dir: Path) -> CompanyData`, `load_client(agency: str, config_dir) -> ClientData` (falls back to `_default`), `load_schedule_template(config_dir) -> list[ScheduleTask]`.
- Config dir resolved from `KIMBISEO_PROPOSAL_CONFIG_DIR` env (default `config/`), mirroring the `REFERENCES_DIR` pattern in `propose_pipeline.py`.
- Missing-field handling: absent values become `"[확인 필요]"`; `_log.warning` per gap.
- Content-block markdown renderers (return Slack-free markdown tables): `render_general_status_table`, `render_financials_table`, `render_personnel_summary_table`, `render_personnel_cards`, `render_similar_projects_table`, `render_gantt_table(period_months)`.

**2.4** Create `services/chart_render.py`:
- `render_org_chart_png(org: OrgNode, out_path: Path, *, highlight: set[str])` — Pillow-drawn box tree; navy `#1F3A5F` / steel `#4A6FA5`; participating departments highlighted.
- `render_task_org_chart_png(pm, advisors, task_forces, out_path)` — 과업 수행조직도 (PM box + advisor box + task-force boxes).
- Korean font resolution reuses `pdf_writer.py`'s `_resolve_fonts()` logic (extract to a shared `services/fonts.py` helper to avoid duplication).

**2.5** Tests: `tests/services/test_proposal_data.py` (YAML loading, missing-field placeholders, each renderer's output shape), `tests/services/test_chart_render.py` (PNG produced, valid image, highlight applied). Use `monkeypatch.setattr` on the config-dir module attribute — **no `importlib.reload`** (CLAUDE.md test-pollution discipline).

**Phase 2 acceptance:** config YAML loads into typed dataclasses; missing fields degrade to `[확인 필요]`; all 6 markdown renderers produce well-formed tables; both PNG renderers produce valid images; tests green.

### Phase 3 — Workstream B: Shared document model

**3.1** Create `services/proposal_document.py`:
- `ProposalDocument` dataclass: `cover` (CoverPage), `submission_form` (SubmissionForm), `toc` (auto), `chapters: list[Chapter]`, `footer` (FooterSpec).
- `Chapter`: `number`, `title`, `blocks: list[Block]` where a `Block` is a heading, body paragraph (with `level` + Korean marker), table, image, or page-divider.
- `to_korean_hierarchy(md: str) -> list[Block]` — maps markdown `#`/`##`/`###` + `-`/`*` nesting to the n·Ÿ·- hierarchy (roadmap §2.4); `<표 제목>`/`<그림 제목>` caption convention.
- `build_document(proposal_final_md, intake, company, client, schedule) -> ProposalDocument` — assembles: Cover + 제출문 from `intake.detected_fields` + client; Ch01 = 100% `proposal_data` content blocks; Ch02 = config (능력/일정 table) + LLM (방법, routed by tag); Ch03 = LLM body bulk.

**3.2** Adjust `skills/propose/references/outline-prompt.md` + `draft-prompt.md`:
- Instruct the LLM to tag each section `<!-- ch:2 -->` or `<!-- ch:3 -->` so `build_document` routes content; untagged → Ch03.
- Emit TBD priority explicitly: `· TBD(P0)` / `· TBD(P1)` (lets `proposal_finalize.classify_tbd_priority` be exact instead of heuristic). **Note:** these are reference *prompt* files, not vendored scripts — editing is acceptable; record the change in the commit message per CLAUDE.md bundled-skills guidance.

**3.3** Tests: `tests/services/test_proposal_document.py` — hierarchy transform (each markdown level → correct marker), `build_document` chapter routing (tagged content lands in the right chapter, untagged → Ch03), Ch01 fully populated from config.

**Phase 3 acceptance:** `build_document` produces a `ProposalDocument` with Cover + 제출문 + 3 chapters; markdown hierarchy correctly mapped to n·Ÿ·-; chapter routing verified; tests green.

### Phase 4 — Per-writer rendering of `ProposalDocument`

Each writer gains a `build_document(doc: ProposalDocument, out_path)` entry point alongside
its existing `build(markdown, out_path)` (kept for non-RFP callers).

**4.1** `services/pdf_writer.py`:
- `_render_cover`, `_render_submission_form`, `_render_toc`, `_render_chapter_divider`.
- `footer()` override on the FPDF subclass → `- N -` centered; suppressed on cover/divider pages; 용역명 (left) + 수행기관 (right) in gray.
- Bullet-hierarchy markers (n·Ÿ·-) by `Block.level`; color constants from roadmap §2.5; embed PNG charts via fpdf2 `image()`; explicit page breaks for dividers; line spacing 1.5.

**4.2** `services/docx_writer.py`:
- Same structural set via python-docx section breaks; footer with `PAGE` field XML for `- N -`.
- Malgun Gothic font override via the East-Asian font XML (`w:eastAsia`) — **port the working pattern from `skills/propose/scripts/export_docx.py`**.
- Embed PNG charts via `doc.add_picture()`; table header shading `#4A6FA5`.

**4.3** `services/hwpx_runner.py` + `_compose_hwpx` (**highest risk**):
- New `image_embed(hwpx_path, images, mapping, out_path)` wrapper around hwpx-core `image_embedder.py`.
- Cover / 제출문 / chapter-divider pages built as **prepended section XML fragments** (generated, not by editing the bundled `proposal` template — respects CLAUDE.md bundled-skills rule).
- `- N -` page numbers via a generated custom `header.xml` passed to `hwpx_runner.build(header_xml_path=...)`.
- `_compose_hwpx` rewritten to: build base → analyze_template → md_parser per chapter → assemble section XML (cover + dividers + chapters) → image_embed charts → build final.

**4.4** Tests: extend `test_pdf_writer.py`, `test_docx_writer.py`, `test_hwpx_runner.py` — `build_document` produces a file containing cover/제출문/divider markers; page-number footer present; charts embedded; fonts correct.

**Phase 4 acceptance:** each writer renders a full `ProposalDocument` to its format with cover + 제출문 + dividers + `- N -` page numbers + embedded charts; tests green.

### Phase 5 — Pipeline integration + DoD verification

**5.1** Rewrite `propose_pipeline.py` step 8: load company/client/schedule config → `build_document(proposal_final_md, …)` → dispatch the `ProposalDocument` to the format-appropriate writer's `build_document`. Format default remains `pdf` (unchanged).

**5.2** End-to-end test (`tests/integration/`): RFP intake → compose in each of pdf/hwpx/docx → assert the §4 DoD criteria on each output.

**5.3** Update `CLAUDE.md` "Proposal output quality" section: flip status from "roadmap — not yet built" to "implemented"; document `config/` + `KIMBISEO_PROPOSAL_CONFIG_DIR`. Update `.env.example`.

**Phase 5 acceptance:** all DoD criteria (§4 below) pass on a real end-to-end run in all three formats; full suite green; bot restarts clean.

---

## 4. Acceptance Criteria (Definition of Done — testable)

Per roadmap §4, applied to each of `proposal.pdf` / `proposal.hwpx` / `proposal.docx`:

- [ ] `[src: ...]` token count in the composed document = **0** (regex `\[src:` over extracted text)
- [ ] `TBD` substring count = **0** in the composed document
- [ ] An unresolved **P0 TBD** raises `ProposalFinalizeError` with a Korean message (no silent pass)
- [ ] 표지 + 제출문 + 목차 + Chapter 01/02/03 divider pages all present
- [ ] Chapter 01 content blocks (일반현황 표, 경영상태 3개년 표, 조직도, 투입인력 요약+이력카드, 유사용역 실적 표) all rendered from `config/company.yaml`
- [ ] 과업 수행조직도 + 용역수행 일정(간트) present in Chapter 02
- [ ] Every body page footer shows `- N -`; cover/divider pages have no page number
- [ ] Footer carries 용역명 (left) + 수행기관 (right)
- [ ] Korean font is Malgun Gothic across all three formats (DOCX no longer falls back to Word default)
- [ ] Bullet hierarchy renders n·Ÿ·- by level (not flat `•`)
- [ ] Colors limited to the roadmap §2.5 5-color palette
- [ ] Missing `config/company.yaml` fields degrade to `[확인 필요]` — pipeline does not crash
- [ ] `compose_hwpx_draft` tool schema unchanged; `test_tools.py` contract tests still pass
- [ ] Full test suite green; no `importlib.reload` introduced in tests

---

## 5. Risks and Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| **hwpx-core cover/divider/page-number** is complex XML work on a partly-vendored skill | High | Build cover/divider as *prepended generated section fragments* + a generated `header.xml` — never edit bundled `templates/`. If genuinely blocked, ship hwpx **without** cover page (flag to user) rather than block PDF/DOCX. Phase 4.3 is the last writer — PDF/DOCX ship first. |
| `config/company.yaml` needs **real TheKIE data** the plan can't supply | High | Ship a documented skeleton + schema validation; graceful `[확인 필요]` degradation. The user must populate it before the output is submission-ready — call this out at handoff. |
| Chapter 01/02/03 fixed structure vs RFP-driven `required_sections` | Medium | `outline-prompt.md`/`draft-prompt.md` tag content `<!-- ch:2/3 -->`; `build_document` routes by tag; untagged → Ch03. Fallback is safe (everything lands somewhere). |
| Pillow-drawn org chart looks crude vs a real diagram tool | Medium | Acceptable for v1 (roadmap §6.4: 정형성 > 화려함). Box-tree layout is deterministic and on-palette. Revisit with `cairosvg` later if needed. |
| Chart font resolution differs Windows dev vs Linux Docker | Medium | Extract `_resolve_fonts()` to shared `services/fonts.py`; Dockerfile already installs `fonts-noto-cjk`. |
| 6-man-day scope — long single effort | Medium | Strictly phased; **Phase 1 ships independently** and fixes the highest-visibility defect. Each phase has its own green-suite gate. |
| Test pollution from module-level config constants | Low | `monkeypatch.setattr` on module attributes; never `importlib.reload` (CLAUDE.md discipline). |
| `pyyaml` new dependency | Low | Ubiquitous, pure-Python wheel; add to `requirements.txt` + Dockerfile rebuild. |
| Editing bundled `skills/propose/references/*.md` | Low | These are prompt templates, not vendored scripts; permitted, but note the change in the commit message per CLAUDE.md. |

---

## 6. Verification Steps

1. **Per-phase:** `cd "c:/Users/Nam/Slack-App_v2" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -6` green after every phase.
2. **Phase 1 manual:** run compose, `grep -c '\[src:'` and `grep -c 'TBD'` on the output markdown → both 0.
3. **Phase 2 manual:** load `config/company.yaml`, print each rendered table + open the org-chart PNG.
4. **Phase 4 manual:** open each of `proposal.pdf` / `.hwpx` / `.docx` and visually confirm cover + 제출문 + dividers + `- N -` footer.
5. **Phase 5 e2e:** real RFP → `compose_hwpx_draft` in each format → walk the §4 DoD checklist.
6. **Regression:** `compose_hwpx_draft` tool schema unchanged; `test_tools.py` contract tests pass; bot restarts clean (kill `app.py` PIDs, restart, confirm "Bolt app is running!").
7. **Gold-standard visual diff (optional):** if the §7 reference PDF is obtained, `pdftoppm` both and compare layout hierarchy.

---

## 7. Build Order Summary

```
Phase 1 (A: hygiene)      ── independently shippable, P0, ~1 day
   ↓
Phase 2 (C: data layer)   ── config + proposal_data + chart_render, ~1.5 days
   ↓
Phase 3 (B: doc model)    ── ProposalDocument + hierarchy transform + prompt tags, ~1 day
   ↓
Phase 4 (B: per-writer)   ── pdf / docx / hwpx rendering, ~2 days (hwpx highest risk)
   ↓
Phase 5 (integration)     ── pipeline wiring + e2e + DoD, ~0.5 day
```

Total ≈ 6 man-days, matching the roadmap §5 estimate.

---

## 8. Notes for the Executor

- **Do not** remove or weaken the citation-lint system — it stays for internal quality tracking (roadmap §6.1). Only external *exposure* is blocked.
- 개인정보 (투입인력 생년월일/휴대전화) appears in 제출문·이력카드 only, never the body (roadmap §6.2).
- Format default stays `pdf` (set earlier this session) — this plan adds structure to all three writers but does not change the default.
- Test discipline: `monkeypatch.setattr` on module attributes; schema↔function contract test for any new tool (none planned); raising stubs over silent `None`.
- This plan was produced in **non-interactive Direct mode** — it is not auto-executed. To implement: hand this file to `ralph`, `team`, or an executor, or run phases manually.
