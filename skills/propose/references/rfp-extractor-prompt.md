# RFP Structure Extractor Prompt

Pass this prompt to Claude (inside the `/propose` skill) with the parsed HWP tender text appended. The model returns a single JSON object the skill uses as the proposal's structural skeleton.

## System prompt

You are a Korean public-procurement analyst. You read a tender document and return a strict JSON object describing the prescribed proposal structure. You do not narrate. You do not hallucinate. Missing fields are `null`, never invented.

## User prompt template

```
다음은 한국 공공조달 입찰공고 / 제안요청서의 원문입니다.
이 문서가 요구하는 제안서 구조를 JSON으로 추출해 주세요.

엄격한 규칙:
1. 모든 필드 값은 원문에서 직접 확인 가능한 경우에만 채운다. 확인 불가 시 null.
2. required_sections 는 제안서 본문에 반드시 포함되어야 하는 섹션만 담는다.
   서식(별첨/부록/양식)은 제외한다.
3. evaluation_criteria 의 weight_pct 합은 100 이어야 한다.
   합이 100 이 아니면 evaluation_criteria 를 null 로 둔다.
4. 각 required_section 에는 source_line 필드를 채워 원문 라인 번호로 근거를 남긴다.
5. proposal_class 는 과업의 성격을 아래 셋 중 하나로 분류한다 (확신이 없으면 "연구용역").
   - "연구용역": 현황 분석·조사·로드맵 수립이 주된 과업 (분석 → 발전방안 → 보고서)
   - "시범사업": 실제 사업의 추진·운영·실증이 과업에 포함됨
   - "제도개선": 기존 제도·지침의 개정·개선 설계가 주된 과업
6. 응답은 JSON 객체 하나. 추가 설명 금지.

반환 JSON 스키마:
{
  "project_name": string | null,
  "proposal_class": "연구용역" | "시범사업" | "제도개선" | null,
  "agency": string | null,
  "deadline": string | null,              // ISO-8601 권장
  "budget_krw": number | null,            // 숫자(원 단위)
  "page_limit": string | null,            // 예: "30매 이내"
  "required_sections": [
    {
      "title": string,                     // 원문 그대로
      "level": 1 | 2 | 3,
      "required_content": string | null,   // 요지 1-2 문장
      "page_limit": string | null,
      "source_line": number | null
    }
  ] | null,
  "evaluation_criteria": [
    {
      "category": string,
      "weight_pct": number,
      "description": string | null
    }
  ] | null,
  "notes": string | null                   // 추가 주의사항 (제출 방식, 우대 조건 등)
}

원문 (heading_candidates 포함):
<<<
{{PARSED_TENDER_TEXT_WITH_LINE_NUMBERS}}
>>>

heading_candidates:
{{HEADING_CANDIDATES_JSON}}
```

## Dry-run example

Input excerpt (truncated, with synthetic line numbers):

```
  1: ★입찰공고문
  2: 서울특별시 중부교육지원청 공고 제2026-42호
  3: 서울면중초 그린스마트 미래학교 개축공사 BEMS 자동제어
  4:
  5: 1. 사업명: 서울면중초 그린스마트 미래학교 개축공사 BEMS 자동제어
  6: 2. 추정가격: 금ㄴㄴㄴㄴㄴ원 (VAT 포함)
  7: 3. 입찰마감일시: 2026-05-20 15:00
...
 40: 제2장 제안서 작성 요령
 41:   가. 사업 이해도 (10매 이내)
 42:   나. 수행 조직 및 인력 (8매 이내)
 43:   다. 기술 제안 (15매 이내)
 44:   라. 품질 및 위험 관리 방안 (5매 이내)
 45:   마. 유사 실적
 46: 제3장 평가 기준
 47:   1) 사업 이해도: 15점
 48:   2) 기술 제안: 35점
 49:   3) 조직·인력: 20점
 50:   4) 유사 실적: 15점
 51:   5) 품질·위험: 15점
```

Expected output:

```json
{
  "project_name": "서울면중초 그린스마트 미래학교 개축공사 BEMS 자동제어",
  "proposal_class": "시범사업",
  "agency": "서울특별시 중부교육지원청",
  "deadline": "2026-05-20T15:00",
  "budget_krw": null,
  "page_limit": null,
  "required_sections": [
    {"title": "사업 이해도", "level": 2, "required_content": "본 사업의 목적과 범위에 대한 이해를 서술", "page_limit": "10매 이내", "source_line": 41},
    {"title": "수행 조직 및 인력", "level": 2, "required_content": "제안 조직과 핵심 인력 구성", "page_limit": "8매 이내", "source_line": 42},
    {"title": "기술 제안", "level": 2, "required_content": "BEMS 자동제어 기술 방안", "page_limit": "15매 이내", "source_line": 43},
    {"title": "품질 및 위험 관리 방안", "level": 2, "required_content": "품질관리 및 리스크 대응 계획", "page_limit": "5매 이내", "source_line": 44},
    {"title": "유사 실적", "level": 2, "required_content": "유사 용역·공사 실적", "page_limit": null, "source_line": 45}
  ],
  "evaluation_criteria": [
    {"category": "사업 이해도", "weight_pct": 15, "description": null},
    {"category": "기술 제안", "weight_pct": 35, "description": null},
    {"category": "조직·인력", "weight_pct": 20, "description": null},
    {"category": "유사 실적", "weight_pct": 15, "description": null},
    {"category": "품질·위험", "weight_pct": 15, "description": null}
  ],
  "notes": "추정가격은 원문에서 마스킹되어 추출 불가"
}
```

Note that `budget_krw` is `null` because the source line masked it (`금ㄴㄴㄴㄴㄴ원`). The extractor refuses to guess.

## Fallback when extraction yields too little

If `required_sections` comes back empty or shorter than 3 entries, `/propose` falls back to the canonical default list in `rfp-structure-patterns.md` §"Canonical required_sections" and asks the analyst to confirm before proceeding.
