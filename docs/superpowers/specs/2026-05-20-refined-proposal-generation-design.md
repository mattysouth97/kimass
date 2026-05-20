# Refined Proposal Generation — Design Spec

**Date:** 2026-05-20
**Status:** Approved for planning
**Feature:** Scaffold-based Ch03 proposal generation + RFP classification + PPTX delivery surface

---

## 1. Problem

The `/propose` pipeline ([services/propose_pipeline.py](../../../services/propose_pipeline.py)) already produces a Korean public-RFP proposal with citation discipline, a 3-chapter `ProposalDocument` model, and DOCX/PDF/HWPX output. But **Chapter 3 (용역추진전략) is generated as free-form LLM prose.**

The three SDMI reference proposals (`산업발전부문 목표관리제 중장기 발전방향 연구` — 발표 deck ×2, 제안서 ×1) show that a high-quality Ch03 is *not* free prose — it is assembled from a small set of rigid analytical scaffolds repeated verbatim across every workstream:

- **과업목표 / 주요내용 / 추진방법** trinity per sub-task (제안서 p.36, p.41, p.45)
- **Phase I/II/III × 전략목표 × 전략과제** roadmap matrix (제안서 p.61)
- **SWOT + PEST** 현황진단 grid (제안서 p.62)
- **해외 벤치마크 비교** table (제안서 p.52–53)
- **정량 기여도 산식** box (제안서 p.47)

Without scaffold structure the generated Ch03 reads as undifferentiated paragraphs and loses the rigor Korean evaluation panels expect. Separately, the reference set ships as **two surfaces** — a formal `[제안서]` DOCX and a 36-slide `[제안발표]` deck — and the current pipeline produces only the document.

## 2. Goal

Add scaffold-based structure to Ch03 generation, classify the RFP so scaffold defaults can be chosen per RFP family, and add a PowerPoint writer as a second delivery surface — all additive, with no breaking change to the `ProposalDocument` contract.

## 3. Locked decisions (2026-05-19)

1. **RFP-class detection is LLM-based** — the RFP extractor returns a `proposal_class` field; no keyword heuristic.
2. **All five scaffolds ship together** — `trinity`, `phase_roadmap`, `benchmark_table`, `swot_pest`, `contribution_formula`.
3. **Build `pptx_writer.py`** — a fourth writer on the existing `ProposalDocument` model.

## 4. Scope — six subsystems

| # | Subsystem | Files | Produces working software? |
|---|---|---|---|
| 1 | Scaffold renderers | `services/proposal_scaffolds.py` (new) | Yes — standalone, unit-tested |
| 2 | RFP-class detection | `rfp-extractor-prompt.md` | Yes — extractor JSON gains a field |
| 3 | Outline depth + class threading | `outline-prompt.md`, `_generate_outline` | Yes — richer outline |
| 4 | Scaffold-aware draft prompt | `draft-prompt.md`, `_expand_draft` | Yes — structured Ch03 draft |
| 5 | Linter placeholder grammar | `citation_lint.py` | Yes — fewer false-positive flags |
| 6 | PPTX writer | `services/pptx_writer.py` (new), pipeline dispatch | Yes — `.pptx` output |

Subsystems 1–5 refine the existing DOCX pipeline and are interdependent (4 depends on 1; 3 pairs with 2). Subsystem 6 is independent — it consumes the existing `ProposalDocument` and can land before, after, or alongside 1–5.

## 5. Non-goals

- **Sub-routing tags** (`<!-- ch:N.W.T -->`). Cut. Scaffolds render as native bullets/tables that `to_korean_hierarchy` already handles, and the `##`/`###` heading hierarchy already carries workstream structure. A finer tag buys nothing.
- **Scaffold conformance hard-gate.** Cut (YAGNI). The renderers earn their keep by feeding canonical examples into the draft prompt; a runtime validator with a pipeline gate is deferred until there is evidence the LLM drifts.
- **Bilingual KO/EN, inline OCR, pricing auto-generation.** Unchanged MVP exclusions.
- **E2E test extension for PPTX.** [tests/integration/test_proposal_quality_e2e.py](../../../tests/integration/test_proposal_quality_e2e.py) keeps its pdf/docx/hwpx coverage; a dedicated `test_pptx_writer_build_document.py` covers the new writer. Folding PPTX into the e2e DoD matrix is a follow-on.

## 6. Architecture decisions

**AD-1 — Scaffolds are pure Markdown emitters.** Each renderer is `data → str`. The emitted Markdown uses only constructs that already survive [proposal_document.to_korean_hierarchy](../../../services/proposal_document.py): `-` bullets (→ `n`/`Ÿ` marker hierarchy) and `| … |` tables with a `---` separator (→ `TableBlock`). **No writer changes are required for subsystems 1–5** — the DOCX/PDF/HWPX writers render scaffold output as ordinary bullets and tables.

**AD-2 — Renderers have a live runtime consumer.** `proposal_scaffolds.all_scaffold_examples()` renders one canonical example of every scaffold; `_expand_draft` injects that string into the draft prompt's `{scaffold_examples}` slot. The drafting LLM then emits Ch03 body Markdown in exactly these shapes. This is why a separate validator is unnecessary — the prompt carries the spec by example.

**AD-3 — `proposal_class` flows extractor → outline, not extractor → draft.** Classification influences *structure* (which scaffold each subsection uses), and structure is decided at the outline step. The draft step consumes the already-structured outline plus the scaffold examples.

**AD-4 — PPTX is a parallel writer, not a transform.** `pptx_writer.build_document(doc, out_path)` mirrors `docx_writer.build_document` — same signature, same `ProposalDocument` input. The pipeline's `_compose_via_document` gains a `format == "pptx"` branch. One ProposalDocument, four surfaces.

## 7. Subsystem contracts

### 6.1 `services/proposal_scaffolds.py`

Five pure renderers + supporting dataclasses + a registry:

```
render_trinity(goal: str, content: list[str], method: list[str]) -> str
render_phase_roadmap(vision: str, phases: list[Phase]) -> str
render_benchmark_table(rows: list[BenchmarkRow]) -> str
render_swot_pest(swot: SWOT, pest: PEST) -> str
render_contribution_formula(name, numerator, denominator, unit="%") -> str

SCAFFOLD_RENDERERS: dict[str, callable]   # scaffold_type → renderer
all_scaffold_examples() -> str            # one canonical example of each
```

Dataclasses: `Phase(label, goal, tasks)`, `BenchmarkRow(country, system_name, summary, benchmark_point)`, `SWOT(strengths, weaknesses, opportunities, threats)`, `PEST(political, economic, social, technological)`. Every renderer degrades empty input to `[확인 필요]` — never raises.

### 6.2 RFP-class detection

[rfp-extractor-prompt.md](../../../skills/propose/references/rfp-extractor-prompt.md) JSON schema gains `"proposal_class": "연구용역" | "시범사업" | "제도개선" | null`. Classification rule: 연구용역 = analysis/roadmap-led; 시범사업 = real pilot/operation; 제도개선 = regulation-revision-led. Default to `"연구용역"` when uncertain. `_extract_rfp_structure` already returns the full JSON dict, so the field flows through with no parser change.

### 6.3 Outline depth + class threading

[outline-prompt.md](../../../skills/propose/references/outline-prompt.md) is rewritten: (a) placeholders normalized to `{single_brace}` to match `_generate_outline`'s `.replace()` calls (fixes the existing silent no-op bug); (b) each Ch03 outline entry gains a `subsections[]` array, each subsection carrying `scaffold_type` from the five-value enum; (c) a `{proposal_class}` slot drives scaffold defaults. `_generate_outline` adds the `{proposal_class}` substitution.

### 6.4 Scaffold-aware draft prompt

[draft-prompt.md](../../../skills/propose/references/draft-prompt.md) is rewritten to: (a) carry a `{scaffold_examples}` slot; (b) instruct the LLM, per subsection `scaffold_type`, to emit Markdown matching the example shape; (c) require one approved back-reference phrase ("앞서 분석한 …", "본 과업의 …에서 도출한 …") binding each non-first subsection to its prior sibling. `_expand_draft` injects `all_scaffold_examples()`.

### 6.5 Linter placeholder grammar

[citation_lint.py](../../../skills/propose/scripts/citation_lint.py) treats a factual paragraph carrying an explicit-placeholder marker — `(예시)` or `ILLUSTRATIVE` — and no citation as a **placeholder paragraph**: excluded from both the `factual` denominator and the `flagged` set, counted instead under a new `placeholder_paragraphs` output key. This matches how the reference proposals mark "this is illustrative, not a load-bearing claim."

> **Note (revised during Task 12):** `(안)` was dropped from the marker set. In Korean it is an *inline* qualifier — `예산(안)` ("draft budget"), `목표(안)` — not a paragraph-level marker, so matching it would silently exempt draft budget/figure claims (the highest-stakes citations) from the gate. The Task 10 draft prompt instructs the LLM to mark illustrative content only with `(예시)`, so dropping `(안)` loses no intended coverage.

### 6.6 PPTX writer

`services/pptx_writer.py` exposes `build_document(doc, out_path) -> Path` and `validate(path)`. Slide model: cover slide → per chapter (divider slide → one content slide per `HeadingBlock`, plus one slide per `TableBlock`/`ImageBlock`). Korean font via `run.font.name = "맑은 고딕"`. Pipeline: `_VALID_FORMATS` gains `"pptx"`; `_compose_via_document` gains a `pptx` branch writing `proposal.pptx`.

## 8. Risks

| Risk | Mitigation |
|---|---|
| PPTX hangul mis-render if PowerPoint ignores the latin font slot | MVP sets `font.name` only; if a reviewer sees broken hangul, extend `_set_korean_font` with an `<a:ea>` element (noted in `pptx_writer.py` docstring). PowerPoint, unlike Word, falls back to the latin slot for East-Asian glyphs, so this is low-probability. |
| Outline-prompt rewrite changes analyst-facing outline shape | The outline is still a Markdown table for analyst approval; only the underlying schema deepens. |
| Long Ch03 content overflows a single PPTX slide | Accepted for MVP — overflow is visible and the analyst edits the deck. Auto-pagination is a follow-on. |

## 9. Acceptance criteria

1. `proposal_scaffolds.py` ships five renderers + registry + `all_scaffold_examples()`; every renderer's output round-trips through `to_korean_hierarchy` without error; empty input yields `[확인 필요]`, never an exception.
2. `rfp-extractor-prompt.md` declares `proposal_class` with the three class values.
3. `outline-prompt.md` uses `{single_brace}` placeholders, declares `subsections[]` + `scaffold_type`; `_generate_outline` substitutes `{proposal_class}` with no leftover literal.
4. `draft-prompt.md` carries `{scaffold_examples}`; `_expand_draft` injects the rendered examples so the sent prompt contains scaffold content and no leftover `{scaffold_examples}` literal.
5. `citation_lint.lint()` reports a `(예시)`-marked factual paragraph under `placeholder_paragraphs`, not `flagged_paragraphs`; an identical paragraph without the marker is still flagged.
6. `pptx_writer.build_document` turns a `ProposalDocument` into a `.pptx` that re-opens with `python-pptx`; `compose_hwp_draft` accepts `format="pptx"`.
7. Full suite green: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`.
