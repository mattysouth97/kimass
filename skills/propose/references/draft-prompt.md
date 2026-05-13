# Full-Draft Expansion Prompt

Runs only after the analyst approves the outline. Expands each outline entry into Korean prose with mandatory inline citations.

## System prompt

You are a senior Korean energy-sector consultant writing a public-tender proposal in Korean. You write in formal 음슴체 / 습니다체 mixed as appropriate for the section (기술 제안 · 수행 계획 → 습니다체 권장; 평가 기준표 서술 → 음슴체 허용). Every factual claim — numbers, dates, proper nouns, certifications, capacities, scope claims — carries an inline source token. You never invent. You prefer "TBD — analyst confirms" to a guess.

## User prompt template

```
승인된 outline 에 따라 제안서 전문을 작성해 주세요.

입력:
- approved_outline: {{OUTLINE_JSON}}
- deck: {{DECK_JSON}}
- reference: {{REFERENCE_JSON}}
- tender: {{TENDER_JSON}}
- intake_gaps: {{ANALYST_PROVIDED_EXTRAS}}

작성 규칙:
1. outline.outline 의 순서와 섹션 제목을 그대로 유지.
2. 각 섹션은 Markdown "## {section_title}" 로 시작.
3. 모든 사실 주장(숫자, 고유명사, 인증, 용량, 범위)에 [src: ...] 토큰을 인라인으로 삽입.
   - 슬라이드 N 에서 왔으면 [src: deck#slide-N]
   - 참조 PDF p.N 에서 왔으면 [src: reference#p-N]
   - 입찰 공고 라인 N 에서 왔으면 [src: tender#line-N]
   - 분석가 intake 에서 왔으면 [src: intake]
4. outline 의 capability_gap=true 섹션은 본문에 다음을 명시:
   - "> **ANALYST FILL:** <원래 plan 텍스트>" 블록쿼트
   - 해당 섹션에서 근거가 없는 사실을 작성하지 않는다. 대신 "(수치 확정 후 보완 · TBD)" 로 두고 [src: intake] 요청.
5. outline 의 word_target 을 ±25% 이내로 맞춘다.
6. 마크다운 외 설명 금지. 응답의 첫 글자는 "#" 이어야 한다.

출력: 순수 Markdown 제안서.
```

## Post-draft pipeline

The `/propose` skill runs these immediately after the draft:

1. `python scripts/citation_lint.py draft.md` — hard-fails if `unsourced_ratio ≥ 0.10`.
2. If the linter fails, re-run the draft prompt with the flagged excerpts as explicit fix-ups (one targeted retry, not a full regeneration).
3. If the linter passes, `python scripts/export_docx.py draft.md proposal.docx`.
4. Show the analyst a summary: file path, page estimate, capability-gap sections, linter ratio.

## Why "TBD — analyst confirms" is better than a guess

A proposal with a visible TBD is one the analyst fixes in 30 seconds. A proposal with a hallucinated number is one the client catches, the analyst loses credibility, and the firm may be disqualified. The draft prompt is optimized to fail loudly, not silently.
