# Citation Discipline

Every factual claim in a proposal draft is tagged with an inline citation token. This section documents the grammar, the linter's definition of "factual claim", and the forward-compatibility story with the L1 verification engine.

## Grammar

```
citation  := "[src: " artifact "#" locator "]"
artifact  := "deck" | "reference" | "tender" | "intake"
locator   := "slide-" INT | "p-" INT | "line-" INT | /* empty for intake */
```

Examples:
- `[src: deck#slide-5]` — slide 5 of the company deck
- `[src: reference#p-12]` — page 12 of the reference PDF
- `[src: tender#line-43]` — line 43 of the parsed tender
- `[src: intake]` — supplied by the analyst during the gap-filling step

Multiple citations are allowed on the same claim: `[src: deck#slide-5] [src: reference#p-12]`.

## What the linter treats as a factual claim

A paragraph is a "factual claim" (and therefore requires a citation) when it contains at least one of:

- A number (1, 15, 2026, 3.14)
- A percentage (15%)
- A currency term (원, ₩, KRW, $, USD, 억, 만원)
- A date token (2026-04-15, 2026년 4월)
- A Korean proper-noun suffix (공사, 공단, 구청, 시청, 부, 청, 원, 위원회, 주식회사, (주))

The exact rules live in `scripts/citation_lint.py`. Detection is deliberately over-inclusive — it is better to demand a citation on a harmless sentence than to let a wrong one through.

## Threshold

Default `unsourced_ratio` threshold: **0.10** (10% of factual paragraphs may be unsourced).

The draft prompt aims for 0. The threshold exists because:
- Some "factual-looking" paragraphs are actually reasoning or hedging ("약 15% 수준의 개선이 기대됨").
- Analysts may want to ship a draft with TBD placeholders still in place (the linter treats `(TBD)` as an implicit source marker; see `citation_lint.py`).

Override the threshold for strict runs:

```bash
python scripts/citation_lint.py draft.md --threshold 0.02
```

## Forward-compat with L1 verification

When the AXIS L1 engine (the 4-gate cross-verification layer) ships, the citation grammar is the hand-off point:

1. L1 reads the draft.
2. For each `[src: …]` token, L1 locates the cited passage in the artifact.
3. L1 evaluates the source against four gates (authority, temporal relevance, cross-reference, bias).
4. L1 returns per-claim verdicts: `supported | partial | contradicted | not_found`.
5. `/propose` writes a revision memo based on the verdicts.

This works *only* if every claim has a resolvable citation. Designing the grammar in Phase 6 before L1 exists means the verifier drops in without a draft-layer rewrite.
