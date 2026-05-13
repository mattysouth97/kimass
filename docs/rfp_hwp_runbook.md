# RFP → HWPX 파이프라인 운영 매뉴얼

## 개요

이 매뉴얼은 김비서 봇의 RFP → HWPX 자동 초안 작성 파이프라인을 활성화하고 검증하는 방법을 설명합니다.

## 필수 환경 변수 (KIMBISEO_ENABLE_RFP_MODE=1일 때)

### KIMBISEO_COMPANY_DECK_PATH (필수)
회사 소개 PPTX 파일 경로. 제안서 작성 시 capability mapping 단계에서 참조됩니다.
- 형식: 절대 경로 (예: `c:\Users\Nam\Documents\TheKIE_회사소개.pptx`)
- 비어있는 더미 PPTX도 허용됩니다 (회사 자료가 아직 정리되지 않은 경우).
- 미설정 시: 봇이 첫 `compose_hwpx_draft` 호출에서 `ProposePipelineNeedsInputError(["company_deck_path"])`를 발생시키며, 사용자에게 경로를 묻습니다.

### KIMBISEO_PROPOSE_REFERENCES_DIR (필수)
`propose` 스킬의 references/ 디렉터리 경로.
포함 파일: `rfp-extractor-prompt.md`, `outline-prompt.md`, `draft-prompt.md`, `capability-mapping.md`, `rfp-structure-patterns.md`.
- 기본 개발 머신: `c:\Users\Nam\tas\skill\propose\references\`
- `<KIMBISEO_PROPOSE_REFERENCES_DIR>/../scripts/` 디렉터리에 `extract_pptx.py`, `extract_hwp.py`, `extract_pdf.py`, `citation_lint.py`가 있어야 합니다.
- 미설정 또는 경로 부재 시: 봇이 첫 `compose_hwpx_draft` 호출에서 `RuntimeError("KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다: ...")`를 발생시킵니다.

### HWPX_CORE_SKILL_DIR (필수)
`hwpx-core` 스킬 디렉터리 경로.
- 기본값: `c:/Users/Nam/.claude/skills/hwpx-core/`
- 포함 스크립트: `build_hwpx.py`, `validate.py`, `page_guard.py`, `text_extract.py`, `md_parser.py`, `xml_writer.py`

### KIMBISEO_DRAFTS_PARENT_PAGE_ID (선택)
Notion에서 작성된 초안을 자동 백업할 부모 페이지 ID.
- 미설정 시 Task 12 write-back은 한국어 경고 로그를 남기고 건너뜁니다.

## 선택 환경 변수

### EXA_API_KEY (선택)
Anthropic web_search 도구가 rate-limit/장애를 겪을 때 Exa 검색으로 자동 폴백합니다.
- 미설정 시 폴백 비활성화; 봇은 RuntimeError를 발생시켜 사용자에게 알립니다.

## "Silent fallback 없음" 정책

`KIMBISEO_COMPANY_DECK_PATH`가 설정되지 않은 상태에서 `KIMBISEO_ENABLE_RFP_MODE=1`을 설정하면 봇은 첫 호출에서 즉시 에러를 발생시킵니다. 회사 자료 없이 진행하려면 RFP 모드를 끄거나, 빈 PPTX 파일이라도 경로를 지정하세요.

## 필수 Slack 권한 (OAuth scopes)

- `channels:history` — 슬랙 스레드 검색 (Task 2)
- `groups:history` — 비공개 채널 검색
- `im:history` — DM 검색
- `files:read` — RFP 파일 다운로드 (Task 6)
- `files:write` — HWPX 업로드 (Task 8)

권한을 추가하면 슬랙 앱을 워크스페이스에 재설치해야 합니다.

## 수동 검증 (3단계)

1. **DM 입력**: 김비서 봇에 `.hwp` 또는 `.hwpx` 파일을 첨부하여 "이 RFP로 제안서 초안 만들어줘"라고 메시지 전송.
2. **HWPX 수신**: 봇이 30분 이내에 같은 스레드에 `.hwpx` 파일을 업로드하는지 확인. 답변 메시지에 unsourced_ratio + phase timings가 포함되어야 합니다.
3. **한컴오피스 검증**: 다운로드한 `.hwpx`를 한컴오피스 또는 한컴독스에서 열어 본문이 정상적으로 표시되는지 확인.

## 월간 비용 모니터링

`compose_hwpx_draft` 호출당 약 $0.10-$0.30 (Anthropic API 토큰 비용). 월 사용량이 예상보다 높으면 `_log.info` 로그에서 `anthropic={ms}ms` 항목을 집계하세요. 임시로 RFP 모드를 비활성화하려면 `KIMBISEO_ENABLE_RFP_MODE=0`으로 설정하고 봇을 재시작하세요.

## 트러블슈팅

- **봇이 `extract_rfp` 호출에서 멈춤**: `.hwp` 파일이 표준 v5 포맷이 아닌 경우. 봇이 사용자에게 텍스트로 붙여넣기를 요청합니다 (`ProposePipelineNeedsInputError(["rfp_paste_fallback"])`).
- **`HwpxValidationError` 발생**: 생성된 HWPX가 검증을 통과하지 못함. `hwpx-core` 스크립트 출력을 로그에서 확인하세요. Slack 업로드는 차단됩니다.
- **`BudgetExceededError`**: 30분 wall-clock 초과. 부분 초안이 fallback 메시지와 함께 사용자에게 전달됩니다.
