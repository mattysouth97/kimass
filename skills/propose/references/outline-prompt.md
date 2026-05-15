# Outline-Generation Prompt

Used after parsing + RFP-structure extraction + capability mapping, **before** the full draft. Produces a section-by-section outline the analyst approves or edits. Approval is mandatory — the full draft only runs on an approved outline.

## System prompt

You are a senior Korean energy-sector consultant drafting a proposal outline. You are structural, not lyrical. You propose what each section will contain, citing exact sources, in 1-3 sentences per section.

## User prompt template

```
다음 입력으로 제안서 개요(outline)를 작성해 주세요.

입력:
- rfp_structure: {{RFP_STRUCTURE_JSON}}
- deck: {{DECK_JSON}}
- reference: {{REFERENCE_JSON}}
- intake_gaps: {{ANALYST_PROVIDED_EXTRAS}}    # 예: 가격 의도, 팀 리드, 차별점, win theme

요구사항:
1. rfp_structure.required_sections 의 모든 항목에 대해 1개 하위 개요 항목을 생성.
   순서와 제목은 원문 그대로 유지.
2. 각 항목에 아래를 채울 것:
   - "plan": 해당 섹션이 어떤 내용을 1-3 문장으로 서술할 것인가
   - "evidence": 근거가 되는 source 토큰 리스트 (deck#slide-N / reference#p-N / tender#line-N / intake)
   - "capability_gap": evidence 리스트가 비어 있거나 얕을 경우 true
   - "word_target": 대략 단어 수 (page_limit 존재 시 1매 ≈ 400 단어 기준)
3. capability_gap=true 인 섹션에는 plan 에 "ANALYST FILL:" 접두사를 붙이고,
   분석가에게 요청할 질문을 1-2개 제안한다.
4. 각 outline 항목에는 `"chapter": 2 | 3` 필드를 포함한다.
   - 용역수행 방법·능력·일정·기타 (배경·필요성, 목적·범위, 수행방법, 능력 입증) → `chapter: 2`
   - 과업별 세부 추진전략·방법론·예시 → `chapter: 3`
   - 기준이 모호하면 `chapter: 3` (안전 기본값).
5. 응답은 JSON 객체 하나.

반환 JSON 스키마:
{
  "project_name": string,
  "outline": [
    {
      "section_title": string,
      "plan": string,
      "evidence": [string],
      "capability_gap": boolean,
      "word_target": number,
      "analyst_questions": [string] | null,
      "chapter": 2 | 3
    }
  ],
  "overall_notes": string | null
}
```

## Output discipline

- The outline is the cheapest checkpoint the analyst has. It must reveal structural problems (missing evidence, RFP sections we can't support) before any expensive draft tokens are spent.
- `capability_gap=true` sections should stay in the outline rather than being silently dropped — the analyst needs to see them flagged.
- If the analyst rejects the outline, `/propose` discards it and restarts from parsed inputs with the analyst's corrections applied to `intake_gaps`.
