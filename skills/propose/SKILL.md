---
name: propose
description: Draft Korean consulting / RFP-response proposals from a company deck (PPTX), target tender (HWP), and domain references (PDF). Freeform-intake flow; runs parsers in parallel, extracts RFP-prescribed structure, asks for missing fields, produces an outline for analyst approval, expands to full draft with mandatory citations, runs the citation linter, and exports DOCX. Korean-primary, DOCX-only (MVP).
---

# /propose — AXIS Proposal Generator

Use this skill when the analyst wants to draft a Korean proposal in response to a public or private tender. The skill reads three kinds of input artifacts from local paths, enforces citation discipline, and produces a ready-to-edit DOCX.

## When to invoke

- User says "propose", "proposal", "제안서", "/propose"
- User pastes a path ending in `.pptx`, `.hwp`, or a folder containing those
- User references a tender (`입찰공고`, `제안요청서`, `RFP`) and asks for a draft

## When NOT to invoke

- User wants a brief / exec summary / SOP — those will get their own skills later
- User wants a blank proposal template — point them at `templates/` and use a normal editor
- User has no tender text and is just brainstorming — use the `brainstorming` or `plan` skills first

## Flow

### 1. Freeform intake

Ask the analyst to paste:

- Path to the company deck (`.pptx`)
- Path to the target tender (`.hwp`)
- Path(s) to reference docs (`.pdf`) — zero or more
- Free-text notes: client relationship, pricing intent, team lead, differentiators, win themes

Accept them in any order. The skill detects which is which by extension.

### 2. Run parsers in parallel

```bash
python skill/propose/scripts/extract_pptx.py <deck.pptx>     examples/<run>/inputs/deck.json
python skill/propose/scripts/extract_hwp.py  <tender.hwp>    examples/<run>/inputs/tender.json
python skill/propose/scripts/extract_pdf.py  <reference.pdf> examples/<run>/inputs/reference.json
```

Dispatch all three with `run_in_background: true` or as independent Bash calls in the same response.

**On HWP parse failure (exit 2)**: the script prints a manual-paste fallback message. Ask the analyst to paste the tender text directly into the intake; write it to `tender.json` with `char_count`, `text`, and empty `heading_candidates`.

**On PDF OCR fallback (`ocr_fallback_triggered: true`)**: the PDF has no text layer. Ask the analyst to paste key excerpts or skip the reference. Do not attempt inline OCR.

### 3. Extract RFP structure

Load `skill/propose/references/rfp-extractor-prompt.md`. Substitute the parsed tender text (with line numbers) and `heading_candidates`. Send to Claude. Receive structured JSON with:

- `project_name`, `agency`, `deadline`, `budget_krw`, `page_limit`
- `required_sections[]` with per-section `page_limit` and `source_line`
- `evaluation_criteria[]` with weights summing to 100

If `required_sections` has fewer than 3 entries, fall back to the canonical list in `references/rfp-structure-patterns.md` and ask the analyst to confirm.

### 4. Gap-filling intake

Check these required fields:

| Field | Required? | Gap action |
|---|---|---|
| `pricing` | Always | Ask: budget position, fixed-price vs T&M, contingency |
| `team` | Always | Ask: lead, core members, subs |
| `differentiators` | Always | Ask: why us vs competitors |
| `win_themes` | Always | Ask: 3 bullets max |
| Section-level `capability_gap` | If any | Ask per gap |

Use `AskUserQuestion` for structured choices (pricing strategy, team size bracket); plain text for specifics (lead name, win-theme bullets).

### 5. Capability mapping

Score each deck slide against each `required_section` per `references/capability-mapping.md`. Attach `evidence[]` and `capability_gap` flag to each section.

### 6. Generate outline

Load `references/outline-prompt.md`. Substitute inputs. Send to Claude. Receive outline JSON. Present it to the analyst in a single message as a table:

```
섹션 | 계획 | 근거 수 | 분량 | 갭
---|---|---|---|---
1. 사업 이해도 | ... | 3 | 4000자 |
2. 수행 조직 | ... | 1 | 3000자 | ⚠ capability_gap
...
```

Ask: approve, request changes, or reject. Do not proceed to draft without explicit approval.

### 7. Expand to full draft

Load `references/draft-prompt.md`. Substitute approved outline + inputs. Send to Claude. Receive Markdown.

Save to `examples/<run>/proposal.md`.

### 8. Citation lint

```bash
python skill/propose/scripts/citation_lint.py examples/<run>/proposal.md
```

If exit=1 (unsourced_ratio ≥ 0.10), run **one** targeted retry. The retry is NOT a full redraft — send Claude a focused prompt containing only: (a) the flagged paragraphs from `flagged_excerpts`, (b) the matching evidence from `deck.json` / `tender.json` / `reference.json`, and (c) the instruction "rewrite only these paragraphs with the required [src: …] tokens; return the paragraphs keyed by original line_no". Splice the returned paragraphs back into the draft. If the retry still fails the linter, surface the remaining flagged excerpts to the analyst for manual correction — do not keep retrying.

### 9. Export DOCX

```bash
python skill/propose/scripts/export_docx.py examples/<run>/proposal.md examples/<run>/proposal.docx
```

Report: path, page estimate, unsourced ratio, capability-gap sections, any TBDs.

## Error handling

| Failure | Behavior |
|---|---|
| HWP parser exit 2 | Print manual-paste prompt. Accept pasted text, synthesize minimal `tender.json`. |
| PDF `ocr_fallback_triggered` | Ask analyst to paste excerpts or proceed without the reference. |
| RFP extractor returns <3 sections | Fall back to canonical list, ask analyst to confirm. |
| Outline rejected | Restart step 6 with analyst's corrections applied to `intake_gaps`. |
| Citation linter fails twice | Show flagged excerpts, stop, ask for manual correction. |
| `export_docx.py` crash | Surface the Python error; do NOT silently ship a partial file. |

## Invocation example

```
User: /propose
User: C:\Users\Nam\Downloads\인제누리_공정플랫폼_발표자료_v2.pptx
User: C:\Users\Nam\Downloads\★입찰공고문[BEMS 자동제어](관급13).hwp
User: C:\Users\Nam\Desktop\NTIS_Reference\새 폴더\고양시-거점형-스마트시티.pdf
User: notes: 입찰 마감 2주 전. 자동제어반 차별화가 핵심. 팀 리드는 김OO 이사.

Skill:
  [runs 3 parsers in parallel]
  [extracts RFP structure → 5 required_sections]
  [asks 4 gap-filling questions via AskUserQuestion]
  [presents outline table; analyst approves]
  [draft generated; linter unsourced_ratio=0.04]
  [proposal.docx written]

Skill output:
  ✓ proposal.docx (≈ 28 pages)
  ✓ unsourced_ratio 0.04 < 0.10
  ⚠ capability_gap: "유사 실적" (1 matched slide only)
  📝 3 TBDs for analyst to fill in
```

## Related references

- `references/rfp-structure-patterns.md` — Korean public-tender document families and section conventions
- `references/rfp-extractor-prompt.md` — structured JSON extractor prompt
- `references/capability-mapping.md` — slide→section scoring rules
- `references/outline-prompt.md` — outline generation
- `references/draft-prompt.md` — full draft expansion
- `references/citation-discipline.md` — citation grammar and L1 forward-compat

## Out of scope (MVP)

- Bilingual KO/EN generation (Phase 5)
- HWP export (Phase 4b — requires LibreOffice or pandoc-hwp filter)
- Inline OCR on scanned PDFs (optional follow-up)
- Pricing auto-generation (analyst-supplied only)
- Non-proposal doc types (briefs, decks, SOPs, reporting)
