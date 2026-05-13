# Korean Public-Tender Structure Patterns

This reference catalogues the common document families and section conventions found in Korean public-sector RFPs. The `/propose` skill uses this as the ground truth for what a compliant proposal **must** contain.

## Document families

A single procurement usually ships as 3-4 linked documents:

| Document | Typical filename prefix | Role | What to extract |
|---|---|---|---|
| **입찰공고** (tender notice) | `★입찰공고문[...]` | Deadline, bid method, evaluation weights, contact | `deadline`, `budget_krw`, `evaluation_criteria` |
| **과업지시서** (scope of work) | `과업지시서`, `SOW` | Required deliverables, technical specs, acceptance standards | `required_sections`, deliverables |
| **제안요청서** (RFP / request for proposal) | `제안요청서`, `RFP` | Exact proposal structure the bidder must follow | `required_sections` with `page_limit` |
| **평가기준** (evaluation rubric) | `평가기준표`, `기술평가` | Scoring categories and weights | `evaluation_criteria` with weights |

Smaller procurements collapse these into one `입찰공고문` with annexes. The BEMS school tender in the MVP sample is this compressed form.

## Section markers

The HWP parser's `heading_candidates` list will surface these. Map them to `required_sections`:

| Marker | Level | Example |
|---|---|---|
| `제N장` | 1 | 제1장 사업 개요 |
| `제N절` | 2 | 제1절 사업 배경 |
| `N.` | 2 | 1. 사업명 |
| `가. / 나. / 다.` | 3 | 가. 과업의 범위 |
| `1) 2) 3)` | 3 | 1) 자동제어 시스템 |
| `□ ○ ▶ ◎` | 3 | □ 설치 요건 |

## Canonical required_sections (most common)

When the RFP does not explicitly prescribe a structure, these are the default section names Korean public bidders are expected to produce. Use them as a fallback if `required_sections` extraction comes up short.

1. **사업 이해도** — understanding of the procurement's intent
2. **수행 조직 및 인력** — proposed team and org chart
3. **과업 수행 계획** — work plan, schedule, milestones
4. **기술 제안** — technical approach and architecture
5. **품질 관리 방안** — QA/QC plan
6. **위험 관리 방안** — risk register and mitigations
7. **유사 실적** — comparable past-project list
8. **기대 효과** — expected outcomes and metrics
9. **가격 제안서** (separate envelope) — pricing

## Evaluation-criteria conventions

Public-sector evaluation weights must sum to 100. Typical splits:

| Category (기술평가) | Typical weight | Notes |
|---|---|---|
| 사업 이해도 | 10–15 | Does the bidder understand the problem? |
| 수행 방법론 | 20–30 | Technical approach quality |
| 조직·인력 | 15–20 | Team qualifications |
| 유사 실적 | 10–15 | Track record |
| 품질·위험 관리 | 10–15 | Operational discipline |
| 기대 효과 | 5–10 | ROI / social value |

Price is scored in a separate envelope (가격평가, usually 10-20% of total).

## What to feed the LLM extractor

When the `/propose` skill hands the tender's parsed text to the RFP extractor prompt, include:

1. The full `text` field from `tender.json`
2. The `heading_candidates` list as structural hints
3. This patterns file as a reference for default section names

The extractor should return `required_sections` that:
- Preserve the tender's original section labels verbatim (Korean preferred)
- Default to the canonical list above only when the tender does not prescribe its own
- Include a `page_limit` if stated (often `~N매 이내`)

## Known traps

- **Mixed numbering**: a single tender can use `제1장 / 1. / 1) / 가.` at different depths — the extractor must recognize level from context, not glyph alone.
- **Appendix sections**: `별첨`, `부록`, `서식` (`양식`) are usually NOT part of the required proposal body — they are templates the bidder fills out. Do not count them in `required_sections`.
- **Page limits in footers**: `※ 본 제안서는 총 N매 이내로 작성` often appears late in the document. The extractor must scan the full text, not just early sections.
- **BEMS-specific**: tenders for building energy / automation frequently reference 건축물 에너지관리시스템 / 자동제어반 specs — these belong in 기술 제안, not 과업 수행 계획.
