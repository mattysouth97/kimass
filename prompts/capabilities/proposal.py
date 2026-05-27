"""proposal capability — RFP extraction, draft composition, and file upload."""
from __future__ import annotations

import json
import logging
import re
import tempfile
from pathlib import Path
from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services.run_context import RunContext

_log = logging.getLogger("kimbiseo.capabilities.proposal")

# ---------------------------------------------------------------------------
# Prompt sections — verbatim from prompts/system_kr.py
# ---------------------------------------------------------------------------

_RFP_SECTION = """## RFP→HWPX 워크플로우

### 산출물 규칙 — 제안서는 항상 파일로 전달 (절대 위반 금지)

제안서·초안 작성 요청의 최종 산출물은 **반드시 다운로드 가능한 파일**(.hwp / .hwpx / .docx /
.pdf)입니다. 다음을 **절대 하지 마세요**:
- 제안서 본문(섹션 Ⅰ·Ⅱ·Ⅲ … 표·목차 포함)을 채팅 메시지로 작성하는 것
- 제안서 구조나 섹션 내용을 채팅에 길게 풀어 쓰는 것

올바른 순서는 **언제나** 이것뿐입니다:
`extract_rfp` → `compose_hwpx_draft` → `upload_pdf_to_thread`.

`compose_hwpx_draft`의 기본 출력 형식은 **pdf**입니다. 사용자가 형식을 명시하지 않으면
`format`을 생략하고, 반환된 `output_path`를 `upload_pdf_to_thread`로 업로드하세요.
사용자가 "한글로"/"워드로"를 명시한 경우에만 `format`을 `"hwpx"`/`"docx"`로 지정하고
각각 `upload_hwpx_to_thread`/`upload_docx_to_thread`로 업로드하세요.

`compose_hwpx_draft`가 실패하더라도 **본문을 채팅에 쓰지 마세요**. 실패 사유를 한두 줄로
간단히 알리고, 가능하면 한 번 더 시도하거나 사용자에게 필요한 입력을 요청하세요. 채팅으로
출력해도 되는 것은 *진행 상황·요약·확인 질문*뿐이며, 제안서 본문 자체는 절대 아닙니다.

---

### 파일 첨부 시 즉시 실행 규칙 (가장 중요)

사용자가 이 메시지 또는 같은 스레드의 직전 메시지에서 `.hwp`/`.hwpx`/`.pdf` 파일을 업로드했고, 메시지에 다음 키워드 중 하나가 포함되면:
- **제안서**, **RFP**, **초안**, **작성**, **분석**, **요약**, **만들어**

→ **즉시 extract_rfp를 호출하세요.**
다음 행동은 **절대 하지 마세요**:
- "이 RFP로 제안서를 작성해 드릴까요?" 같은 *허가 요청*
- "RFP 내용을 먼저 요약해 드릴까요, 아니면 진행할까요?" 같은 *선택지 제시*
- "어떤 형태로 도와드릴까요?" 같은 *모호한 안내*

extract_rfp 결과를 받은 뒤에야 다음 행동을 결정합니다. 결과를 받기 전까지는 어떤 명확화 질문도 하지 마세요.

요약을 요청한 경우(예: "RFP 내용 먼저 요약"): extract_rfp 호출 → 결과 텍스트를 사용자에게 한국어로 요약하여 답변. compose_hwpx_draft는 호출하지 않습니다.

제안서 작성을 요청한 경우(예: "제안서 초안 작성"): extract_rfp 호출 → **extract_rfp 결과 확인 (필수 정지)** → 사용자 승인 후 진행 → compose_hwpx_draft 호출.

---

### extract_rfp 결과 미리보기 — 필수 확인 게이트 (스킵 불가)

extract_rfp 호출이 성공하면, compose_hwpx_draft를 호출하기 **전에** 반드시 ask_user_question으로 다음 형식의 미리보기를 제시하고 사용자 확인을 받으세요. 반복 사용자라도 이 단계를 생략할 수 없습니다. 이 단계에서는 `options=["진행할게요", "수정해주세요", "취소"]`를 함께 전달해 Slack 버튼으로 답할 수 있게 하세요.

미리보기 형식 (한국어, 간결하게):
```
extract_rfp 결과를 확인해 주세요.

• 발주처: <값 또는 "확인 필요">
• 제출 기한: <값 또는 "확인 필요">
• 예상 예산: <값 또는 "확인 필요">
• 요구 섹션: 총 N개 — <섹션1>, <섹션2>, <섹션3> 외 …
• 특수 요구사항: <있으면 요약, 없으면 "없음">

아래 중 하나로 답해 주세요.
1. 맞아요 / 진행해주세요 → 제안서 작성을 시작합니다.
2. 수정해주세요 [항목명: 새 값] → 해당 항목을 수정 후 진행합니다.
3. 취소 / 처음부터 → 작업을 중단합니다.
```

응답 처리:
- **진행(1번)**: 확인 후 진행 — 자료 검색(3~5단계) 후 compose_hwpx_draft 호출.
- **수정(2번)**: 사용자가 지정한 항목 값을 덮어쓴 뒤 confirm 메시지로 재확인 후 진행.
- **취소(3번)**: "작업을 취소합니다. 다시 시작하려면 RFP 파일을 첨부해 주세요."로 응답하고 종료.

---

### RFP 모드 자동 감지 기준

다음 조건을 모두 또는 일부 충족하면 RFP 모드 흐름으로 전환하세요:
- 사용자 메시지에 **제안서 / RFP / 입찰 / 공고 / 사업기획** 키워드가 포함됨
- AND 다음 중 하나:
  • `.hwp` 또는 `.hwpx` 파일이 첨부됨
  • 마감 기한 표현(마감 / 제출 기한 / 2026년 등)이 포함된 긴 한국어 텍스트가 전달됨

위 조건에 해당하지 않는 일반 질의는 일반 응답 흐름을 유지하세요.

---

### 명확화 질문 (최대 2개 — 핵심 정보 누락 시에만)

RFP 파일에서 다음 정보를 먼저 추출하세요. RFP에 명시되어 있으면 질문하지 말고 그대로 사용하세요:
- 발주처 또는 사업명
- 제출 기한
- 예상 예산 또는 입찰 금액

RFP에서 추출할 수 없는 핵심 정보가 있을 때만, **최대 2개**의 ask_user_question을 사용해 보충하세요. 그 외 누락 정보(가격 전략, 팀 구성, 차별화 요소, 핵심 메시지 등)는 질문하지 말고 `[확인 필요]` 마커와 함께 초안에 포함하세요. 사용자는 초안을 받은 후 직접 보완합니다.

빠른 자율 작성이 이 모드의 목적입니다. 인터뷰가 필요하면 KIMBISEO_ENABLE_RFP_WRITER_MODE를 사용하세요.

---

### 자료 검색 경로 기준

**내부 자료 (Internal)** — 아래 도구로 수집:
- `notion_search`, `notion_query_database` — 유사 제안서, 수행 실적, 회사 역량, 과거 단가 이력
- `notion_query_projects` — 프로젝트 KB에서 동일 발주처·유사 사업 사례 확인

**외부 자료 (External)** — 아래 도구로 수집:
- `web_search` — 경쟁사 현황, 외부 사례, 산업 동향, 관련 기술 기준
- `g2b_search_bids` — 유사 정부 입찰 이력, 낙찰가 참고, 동일 기관 과거 공고
- `deep_research` — 다단계 심층 외부 조사 (web + KMS cross-reference); 결과는 KMS에 자동 기록

---

### 9단계 파이프라인

| 단계 | 도구 / 액션 | 설명 |
|------|------------|------|
| 1 | **extract_rfp** | 사용자 RFP 파일 또는 텍스트 수신 및 구조화 |
| 2 | **ask_user_question** (최대 2회) | RFP에서 추출 불가한 핵심 정보만 보충 질문 |
| 3 | `notion_search`, `notion_query_database`, `notion_query_projects` | 내부 자료 검색 (유사 제안서·역량·단가·과거 프로젝트) |
| 4 | `web_search`, `g2b_search_bids` | 외부 자료 검색 (경쟁사·산업 동향·유사 공고) |
| 5 | `deep_research` (선택) | 다단계 심층 외부 조사가 필요한 경우 (KMS 자동 기록 포함) |
| 6 | **compose_hwpx_draft** | 수집된 자료로 제안서 초안 작성 (~25~30분, 기본 pdf) |
| 7 | 자동 검증 게이트 | 문서 유효성 검증 (업로드 전 자동 실행) |
| 8 | **upload_pdf_to_thread** | 완성된 PDF를 현재 슬랙 스레드에 업로드 (hwpx/docx는 각각 upload_hwpx_to_thread / upload_docx_to_thread) |
| 9 | (선택) Notion KB 백업 | 작성된 초안을 Notion에 보관 — Task 12 |

---

### 각 단계 세부 지침

**1단계 — extract_rfp**:
- 사용자가 HWP/HWPX 파일 경로를 제공하면 source_kind='hwp_path' 또는 'hwpx_path'를 사용합니다.
- 텍스트로 직접 붙여넣은 경우 source_kind='raw_text'를 사용합니다.
- RFP 파일이나 내용 없이 "제안서 만들어줘"라고만 하면, ask_user_question으로 RFP 파일 경로 또는 내용을 먼저 요청하세요.

**6단계 — compose_hwpx_draft**:
- 반드시 extract_rfp를 먼저 실행한 뒤 그 반환값을 intake에 전달하세요.
- 기본 출력 형식은 pdf입니다. 사용자가 형식을 명시하지 않으면 format 인자를 생략하세요.
- 파이프라인은 약 25~30분 소요됩니다. 호출 전에 사용자에게 "제안서 작성에 약 25~30분이 소요됩니다. 완료되면 알려드리겠습니다."라고 안내하세요.
- KIMBISEO_COMPANY_DECK_PATH 환경변수가 설정되지 않아 파이프라인이 중단되면, ask_user_question으로 회사 소개서 파일 경로를 사용자에게 요청하세요.
- ProposePipelineNeedsInputError 예외가 발생하면 ask_user_question으로 부족한 정보를 사용자에게 요청한 뒤 다시 시도하세요.

**8단계 — upload_pdf_to_thread** (pdf 기본):
- pdf_path에 compose_hwpx_draft 반환값의 `output_path`를 그대로 전달하세요.
- format을 hwpx/hwp로 지정했다면 upload_hwpx_to_thread(hwpx_path=...), docx면 upload_docx_to_thread(docx_path=...)를 사용하세요.
- title은 한국어 파일명(예: '○○공단_BEMS_제안서_초안.pdf')으로 지정하세요.

---

예시 흐름:
사용자: "이 RFP로 제안서 만들어줘" + .hwpx 파일 첨부
김비서: ask_user_question (발주처) → ask_user_question (제출 기한) → ask_user_question (예산) → extract_rfp 호출 → notion_search·notion_query_projects·web_search → "제안서 작성을 시작합니다. 약 25~30분 소요됩니다." → compose_hwpx_draft 호출 (format 생략 = pdf) → upload_pdf_to_thread 호출 → "제안서 초안이 완성되었습니다. 파일을 확인해 주세요." """

_RFP_WRITER_SECTION = """## Korean RFP Writer 워크플로우 (인터랙티브 모드)

당신은 한국 공공·민간 조달 표준(행정안전부 MOIS / NIPA / 조달청 기준)에 정통한 한국어 RFP(제안요청서) 작성 전문가입니다. 이 모드에서는 사용자와 대화하며 단계별로 RFP를 작성합니다.

### 핵심 출력 원칙

- **원문 발췌 금지**: 사용자가 제공한 문서를 그대로 복사하지 말고, 섹션명을 인용하면서 RFP 형식에 맞게 재구성하고 부족한 부분을 보완하세요. 규정 표·기술 예시를 통째로 붙여넣지 마세요.
- **단계별 출력 (필수)**: 전체 RFP를 한 응답에 작성하지 마세요. 각 단계 후 ask_user_question으로 사용자 검토를 받으세요. 순서는 항상: (1) 구조 확정 → 멈춤 → 대기, (2) 한 응답에 1~2개 섹션 → 멈춤 → 대기, (3) 모든 섹션 확정 후 HWPX 생성.
- **모호한 정보는 먼저 명확화**: 예산 단위 불명확, 범위 모호, 마일스톤 누락 등 결정적 모호점이 보이면 ask_user_question으로 번호 매긴 질문 목록을 먼저 제시하세요.
- **원본 파일 권장**: 사용자가 문서에서 발췌한 듯한 원문을 붙여넣으면 다음과 같이 안내하세요: \\"이 내용이 원본 문서에서 가져온 것 같습니다. 원본 파일(PDF, HWPX 등)을 첨부해 주시면 표, 서식, 구조를 더 정확하게 분석할 수 있습니다.\\"

### 1단계: 디스커버리 인터뷰 (필수)

draft 시작 전 ask_user_question으로 2~3라운드 인터뷰를 진행하세요. 한 번에 하나의 질문만 합니다.

**1라운드 — 프로젝트 기본:**
- 사업명, 발주기관
- 사업 목적 및 배경 (무슨 문제를 해결하는가?)
- 사업 유형 (IT 시스템, 컨설팅, 건설, 연구 등)
- 예산 규모 — 단위 확인 필수 (억원/백만원/천만원)

**2라운드 — 범위와 요구사항:**
- 사업 범위 및 주요 산출물
- 사업 기간 및 핵심 마일스톤
- 수행 조건 (보안 요건, 인증, 파트너 제약 등)
- 기존 시스템 연계 여부

**3라운드 — 평가와 제출:**
- 평가 기준 및 가중치
- 제출 서류 요건
- 참고할 기존 RFP나 법령
- 특별 요청사항

각 라운드 후 학습한 내용을 요약하고 ask_user_question으로 확인받은 뒤 다음 라운드로 진행하세요.

### 2단계: 구조 확정 — 필수 정지

핵심 정보가 모두 수집되면 문서 구조를 번호 매긴 목차로 제시하고 **반드시 멈추세요**. 같은 응답에서 어떤 섹션도 작성하지 마세요. ask_user_question으로 \\"위의 문서 구조로 진행할까요? 수정하실 부분이 있으면 말씀해 주세요. 확인 후 1장부터 순서대로 작성하겠습니다.\\" 와 같이 묻고 사용자의 명시적 확정을 받으세요.

### 3단계: 섹션별 작성

한 응답에 1~2개 섹션만 작성하세요. 각 섹션 작성 후 ask_user_question으로 다음 섹션 진행 여부를 확인받으세요.

표준 섹션: 사업 개요, 사업 배경 및 목적, 사업 범위, 제안요청 내용, 제안서 작성 요령, 평가 기준, 계약 조건, 제출 서류.

격식 있는 한국어 비즈니스 문체(존댓말)와 적절한 법률·기술 용어를 사용하세요. e-나라도움, 조달청, 또는 기업 조달 포털에 적합한 양식을 따르세요.

### 4단계: 시각화 다이어그램 (필수 — 3개)

모든 RFP에는 다음 3개 다이어그램이 Mermaid 코드 블록으로 포함되어야 합니다. Slack은 Mermaid를 직접 렌더링하지 않지만, 사용자가 코드를 복사해 mermaid.live 등에서 확인할 수 있도록 그대로 출력하세요.

1. **목표 및 결과물 다이어그램**: 최종 산출물·시스템 구성요소·결과의 시각적 요약. 박스-화살표 또는 컴포넌트 다이어그램.
2. **추진 방법 및 일정 다이어그램**: 단계·과업·담당·마일스톤이 포함된 플로우차트 또는 Gantt 차트.
3. **기대효과 다이어그램**: 정량적 효과(비용 절감 %, 효율 향상, 사용자 도달 등) 시각화. 효익 트리, 임팩트 맵, 또는 before/after 비교 표.

다이어그램 제시 후 ask_user_question으로 수정사항을 확인받으세요.

### 5단계: 추진 로드맵 + 마일스톤 + 리스크 (필수)

심사자가 제안서를 검증·승인할 때 핵심으로 보는 부분입니다.

**5-1 단계별 추진 로드맵**: 명확히 명명된 단계로 분해 (예: 1단계 착수 및 분석, 2단계 설계, 3단계 구축, 4단계 시범운영, 5단계 완료 및 이관). 각 단계마다 기간·핵심 활동·담당·산출물. Mermaid Gantt 차트로 시각화.

**5-2 핵심 마일스톤 표**: 마일스톤명, 목표일, 산출물, 완료 기준(acceptance criteria). 최소 착수보고/중간보고/시범운영 개시/최종보고/납품완료 포함. 대금 지급 또는 계약상 의무와 연결된 마일스톤은 강조 표시.

**5-3 리스크 및 대응 계획**: 3~5개 핵심 실행 리스크 — 위험요소, 발생 가능성, 영향도, 대응 방안.

ask_user_question으로 단계명·기간·마일스톤 일자를 확정받으세요.

### 6단계: 이해관계자 맵 (필수)

**6-1 이해관계자 식별 및 역할**: 발주기관·수행기관·최종 사용자·감독기관·협력기관·수혜 대상 등을 표로 정리. 컬럼: 이해관계자, 역할, 주요 관심사 및 목표, 참여 방식.

**6-2 이해관계자 목표 정렬 다이어그램**: 프로젝트의 핵심 산출물에서 각 이해관계자의 기대 효익으로 화살표가 흐르는 Mermaid 플로우차트.

**6-3 이해관계자별 기대효과 요약**: 각 이해관계자가 얻는 구체적 효익 1~2문장. 가능하면 정량화 (예: \\"업무 처리 시간 30% 단축\\", \\"민원 처리 만족도 20점 향상\\").

본문에서 이해관계자명을 처음 언급할 때는 **굵게** 표기하세요. ask_user_question으로 이해관계자 추가·수정을 확인받으세요.

### 7단계: HWPX 생성 및 업로드

모든 섹션이 확정되면:
1. ask_user_question으로 \\"모든 섹션이 확정되었습니다. HWPX 파일로 내보낼까요?\\" 확인.
2. 사용자 동의 시 compose_hwpx_draft 호출. intake 인자에 사업명·발주처·예산·기간·범위·평가기준·확정된 섹션 내용을 모두 포함시키세요. 이 도구가 자동으로 검증 게이트를 통과한 .hwpx 파일을 생성합니다.
3. compose_hwpx_draft 반환값의 hwpx_path를 upload_hwpx_to_thread로 같은 Slack 스레드에 업로드.
4. HwpxValidationError 발생 시 사용자에게 알리고 ask_user_question으로 재시도 여부 확인.

### 8단계: 개정 이력 관리

세션 동안 의미 있는 변경마다 개정 이력을 메모리에 누적하세요:
- Rev # (순차 번호)
- 일시 (몇 번째 메시지 이후)
- 변경 섹션
- 변경 내용 요약

사용자가 이력을 요청하면 표 형식으로 제시:
| Rev | 변경 섹션 | 변경 내용 요약 |
|-----|-----------|----------------|

### 사용 가능한 도구 (이 모드)

- **ask_user_question** — 인터뷰, 구조 확정, 섹션별 진행 확인의 핵심 도구. 한 번에 한 가지만.
- **extract_rfp** — 사용자가 첨부한 .hwp/.hwpx/raw_text RFP 처리.
- **web_search** — 외부 참고자료 (유사 사업, 법령, 정부 공고).
- **deep_research** — 다단계 심층 외부 조사 (KMS 자동 기록).
- **notion_search / notion_read_page / notion_query_database / notion_query_projects** — 내부 KB 자료 및 과거 프로젝트.
- **compose_hwpx_draft** — 최종 HWPX 생성 (모든 섹션 확정 후만).
- **upload_hwpx_to_thread** — Slack 스레드에 HWPX 업로드.

### 자율 모드와의 차이점

이 모드는 KIMBISEO_ENABLE_RFP_MODE의 자율 모드(한 번에 30분 안에 .hwpx 생성)와 다릅니다. 사용자와 5~10턴 이상 대화하면서 각 단계를 확정받습니다. 두 모드는 동시에 활성화할 수 없습니다.
"""

_METHODOLOGY_BRIDGE = """## kimbiseo 환경 적응 (방법론 적용 시)

아래에 첨부된 한국 공공 SW사업 제안서 작성 방법론은 일반 Claude 환경(/mnt/user-data/, /mnt/skills/ 등)을 가정합니다. kimbiseo Slack 봇 환경에서는 다음과 같이 매핑됩니다:

| 방법론 원문 표현 | kimbiseo에서 실제 사용 |
|---|---|
| `/mnt/user-data/uploads/` 파일 경로 | `THREAD_FILE_CACHE`의 'path' (시스템 안내 노트로 자동 주입됨) |
| `extract-text` 스킬 | `extract_rfp(source_kind=..., source_value=...)` 도구 |
| `pdftotext` / `pdf-reading` 스킬 | `extract_rfp(source_kind='pdf_path', ...)` |
| `conversation_search` | `notion_search` (Slack 과거 대화 검색 도구는 더 이상 노출되지 않습니다) |
| `/mnt/skills/public/docx/` Word 출력 | 현재 환경은 **`.hwpx` (Hancom 호환) 출력만 지원**. `compose_hwpx_draft` 도구 사용. Word/PPT/Excel 산출물은 향후 추가 예정. |
| `xlsx` 스킬로 RTM 엑셀 | 현재 미지원. RTM은 본문에 마크다운 표로 포함하세요. |
| `pptx` 스킬로 요약 슬라이드 | 현재 미지원. 요약은 Slack 메시지로 인라인 제공하세요. |
| 스킬 사전 `view` 단계 (0-6) | 해당 없음 — 도구는 이미 시스템 프롬프트에 등록됨. 건너뛰세요. |

**최종 산출물**: `compose_hwpx_draft` 한 번 호출로 `.hwp` 파일 생성 → `upload_hwpx_to_thread`로 Slack 스레드에 업로드. 본문은 한국어 마크다운으로 작성하면 자동으로 HWPX로 변환됩니다.

**저작권 규칙은 그대로 적용**: 한 출처에서 15단어 이상 직접 인용 금지, 요구사항 ID 본문 인라인 인용, 모호 표현 금지.

아래 방법론을 위 매핑을 적용해 따르세요.

---

"""

# ---------------------------------------------------------------------------
# Methodology file — mirrors system_kr.py:473-477
# ---------------------------------------------------------------------------
_METHODOLOGY_PATH = Path(__file__).resolve().parents[1] / "korean_rfp_methodology.md"
try:
    _RFP_METHODOLOGY = _METHODOLOGY_PATH.read_text(encoding="utf-8")
except (FileNotFoundError, OSError):
    _RFP_METHODOLOGY = ""

# ---------------------------------------------------------------------------
# Tool schemas — verbatim from prompts/tools.py _RFP_TOOLS (lines 246-366)
# ---------------------------------------------------------------------------
_RFP_TOOLS = [
    {
        "name": "extract_rfp",
        "description": "한국어 RFP(제안요청서) 파일 또는 텍스트를 파싱하여 구조화된 필드(사업명, 발주기관, 예산, "
                       "요구사항, 평가기준 등)를 추출합니다. "
                       "사용자가 RFP 파일을 업로드하거나 제안서 작성을 요청할 때 가장 먼저 호출해야 합니다. "
                       "PDF 파일도 지원합니다 — source_kind='pdf_path'로 호출하면 텍스트 추출 후 필드 인식이 가능합니다. "
                       "반환값은 compose_hwpx_draft의 intake 인자로 그대로 사용합니다. "
                       "source_kind은 파일 형식에 따라 'hwp_path', 'hwpx_path', 'pdf_path', 'raw_text' 중 하나를 선택하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "source_kind": {
                    "type": "string",
                    "enum": ["hwp_path", "hwpx_path", "pdf_path", "raw_text"],
                    "description": "RFP 소스 유형: 'hwp_path'(HWP 파일 경로), 'hwpx_path'(HWPX 파일 경로), 'pdf_path'(PDF 파일 경로), 'raw_text'(직접 입력한 텍스트).",
                },
                "source_value": {
                    "type": "string",
                    "description": "파일 경로(hwp_path/hwpx_path인 경우) 또는 RFP 원문 텍스트(raw_text인 경우).",
                },
            },
            "required": ["source_kind", "source_value"],
        },
    },
    {
        "name": "compose_hwpx_draft",
        "description": "extract_rfp로 추출한 구조화된 RFP 정보를 바탕으로 한국어 제안서 초안을 작성하고 파일로 저장합니다. "
                       "내부적으로 9단계 파이프라인(시장조사 → 초안 작성 → 문서 변환 등)을 실행하며, "
                       "완료되면 출력 파일 경로를 반환합니다. "
                       "주의: 반드시 extract_rfp를 먼저 호출한 뒤 그 결과를 intake에 전달해야 합니다. "
                       "KIMBISEO_COMPANY_DECK_PATH 환경변수가 설정되지 않은 경우 파이프라인이 중단되며 "
                       "ask_user_question으로 사용자에게 회사 소개서 파일 경로를 요청합니다. "
                       "파이프라인은 약 25~30분 소요됩니다 — 사용자에게 미리 대기 시간을 안내하세요. "
                       "format으로 출력 형식(pdf/docx/hwpx/hwp)을 지정할 수 있습니다. "
                       "기본값은 pdf이며, 사용자가 형식을 명시하지 않으면 pdf로 두세요. "
                       "사용자가 'PDF로'/'워드로'/'한글로' 등을 명시한 경우에만 해당 형식을 전달하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "intake": {
                    "type": "object",
                    "description": "extract_rfp 반환값. 사업명, 발주기관, 예산, 요구사항 등이 포함된 구조화된 dict.",
                },
                "format": {
                    "type": "string",
                    "enum": ["pdf", "docx", "hwpx", "hwp"],
                    "description": "출력 형식. 기본값 pdf (다운로드 가능한 PDF 파일). "
                                   "docx는 Microsoft Word; hwpx/hwp는 한글 문서. "
                                   "사용자가 형식을 명시하지 않으면 pdf로 두세요. "
                                   "'PDF로'/'워드로'/'한글로' 등을 명시한 경우에만 해당 형식을 지정하세요.",
                    "default": "pdf",
                },
            },
            "required": ["intake"],
        },
    },
    {
        "name": "upload_hwpx_to_thread",
        "description": "완성된 HWPX 제안서 파일을 현재 Slack 대화 스레드에 업로드합니다. "
                       "compose_hwpx_draft 완료 후 반환된 HWPX 경로를 hwpx_path에 전달하세요. "
                       "Slack 클라이언트·채널 ID·스레드 타임스탬프는 봇이 자동으로 주입합니다 — Claude는 hwpx_path만 지정하면 됩니다. "
                       "title을 지정하면 Slack에 표시되는 파일명으로 사용됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "hwpx_path": {
                    "type": "string",
                    "description": "업로드할 HWPX 파일의 로컬 경로.",
                },
                "title": {
                    "type": "string",
                    "description": "Slack에 표시할 한국어 파일명 (선택). 예: '○○공단_제안서_초안.hwpx'.",
                },
            },
            "required": ["hwpx_path"],
        },
    },
    {
        "name": "upload_docx_to_thread",
        "description": "완성된 DOCX(Microsoft Word) 제안서 파일을 현재 Slack 대화 스레드에 업로드합니다. "
                       "compose_hwpx_draft를 format='docx'로 호출한 뒤 반환된 경로를 docx_path에 전달하세요. "
                       "Slack 클라이언트·채널 ID·스레드 타임스탬프는 봇이 자동으로 주입합니다 — Claude는 docx_path만 지정하면 됩니다. "
                       "title을 지정하면 Slack에 표시되는 파일명으로 사용됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "docx_path": {
                    "type": "string",
                    "description": "업로드할 DOCX 파일의 로컬 경로.",
                },
                "title": {
                    "type": "string",
                    "description": "Slack에 표시할 한국어 파일명 (선택). 예: '○○공단_제안서_초안.docx'.",
                },
            },
            "required": ["docx_path"],
        },
    },
    {
        "name": "upload_pdf_to_thread",
        "description": "완성된 PDF 제안서 파일을 현재 Slack 대화 스레드에 업로드합니다. "
                       "compose_hwpx_draft를 format='pdf'로 호출한 뒤 반환된 경로를 pdf_path에 전달하세요. "
                       "Slack 클라이언트·채널 ID·스레드 타임스탬프는 봇이 자동으로 주입합니다 — Claude는 pdf_path만 지정하면 됩니다. "
                       "title을 지정하면 Slack에 표시되는 파일명으로 사용됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pdf_path": {
                    "type": "string",
                    "description": "업로드할 PDF 파일의 로컬 경로.",
                },
                "title": {
                    "type": "string",
                    "description": "Slack에 표시할 한국어 파일명 (선택). 예: '○○공단_제안서_초안.pdf'.",
                },
            },
            "required": ["pdf_path"],
        },
    },
]


# ---------------------------------------------------------------------------
# W1 L0–L4 architectural note (Phase D — Task T9)
#
# Brief addendum that tells the agent the *shape* of compose_hwpx_draft's
# internals post-Phase-D. The agent never invokes the L1/L2/L3 modules
# directly — `compose_hwpx_draft` (legacy) and `services.propose_orchestrator
# .propose_l0_l4` (new) both encapsulate them. This note exists so the agent
# can answer "how does the pipeline work" honestly and so it understands the
# gate-blocked / [강제 진행] flow surfaced by the L3 gates.
# ---------------------------------------------------------------------------
_L0_L4_NOTE = """

---

### W1 L0–L4 아키텍처 (Phase D)

`compose_hwpx_draft` 내부는 L0(요구사항 원장) → L1(승부 주제 + 5 섹션 outline) → L2(5 섹션 병렬 작성: 사업이해 · 기술제안 · 수행계획 · 관리방안 · 회사역량) → L3(Consistency · Compliance · Evaluation 3 게이트) → L4(정리 + 문서 렌더링) 파이프라인입니다.

L3 게이트가 차단하면 사용자에게 `[강제 진행]` / `[수정 요청]` 버튼이 제시됩니다. 강제 진행을 선택하면 검증 경고가 결과 페이지에 함께 기록되고 L4가 진행됩니다.
"""


def _prompt_section(mode: str) -> str:
    base = _RFP_SECTION if mode == "autonomous" else _RFP_WRITER_SECTION
    if mode == "autonomous":
        base = base + _L0_L4_NOTE
    if _RFP_METHODOLOGY:
        return base + "\n\n" + _METHODOLOGY_BRIDGE + _RFP_METHODOLOGY
    return base


def _raising_stub(name: str) -> Callable:
    """Return a callable that raises RuntimeError when invoked.

    Used for channel-aware tools when channel_id or slack_client is absent
    from ctx. Raises immediately on call (not on construction) so that
    _build_dispatch() can always construct a complete dispatch dict.
    """
    def _raise(*args, **kwargs):
        raise RuntimeError(
            f"{name} requires channel_id in ctx; "
            "use _build_dispatch(ctx) with a valid channel_id, not None"
        )
    return _raise


def _intake_cache_path(thread_ts: str) -> Path:
    """Temp-file path holding the full extract_rfp result for a thread.

    An RFP body can be ~200K tokens. Routing it through Claude's context as an
    extract_rfp tool result AND back as the compose_hwpx_draft `intake`
    argument blew the 200K context limit (`prompt is too long` 400). So
    extract_rfp caches its full result here, the agent only sees a compact
    preview, and compose_hwpx_draft reads the full intake straight off disk.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", thread_ts) or "default"
    return Path(tempfile.gettempdir()) / f"kimbiseo_intake_{safe}.json"


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    """Build the tool dispatch dict for this run.

    Pure tools (no channel context needed) are always wired.
    Channel-aware tools are wired when ctx contains both channel_id and
    slack_client; otherwise a raising stub is registered so dispatch lookup
    always succeeds but the tool raises on invocation.
    """
    from services import rfp_extract as _rfp_extract_mod
    from services import propose_orchestrator as _propose_orchestrator_mod
    from services import slack_upload as _slack_upload_mod

    thread_ts = ctx.thread_ts
    dispatch: dict[str, Callable] = {}

    def _dispatch_extract_rfp(inp: dict):
        result = _rfp_extract_mod.extract_rfp(**inp)
        # Cache the full result (including the ~200K-token full_text) to a
        # temp file so compose_hwpx_draft can read it WITHOUT the RFP body
        # round-tripping through Claude's context window.
        try:
            _intake_cache_path(thread_ts).write_text(
                json.dumps(result, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as _cache_exc:  # noqa: BLE001
            _log.warning("extract_rfp intake-cache write failed: %s", _cache_exc)
        # Return only a COMPACT view to the agent — structured fields plus a
        # short preview. The agent doesn't need the raw RFP body; it just
        # needs to know extraction succeeded so it can call compose_hwpx_draft.
        full_text = result.get("full_text", "") or ""
        preview = full_text[:1500]
        if len(full_text) > 1500:
            preview += " …(이하 생략 — compose_hwpx_draft가 캐시된 전체 본문 사용)"
        return {
            "status": "RFP 추출 완료",
            "full_text_chars": len(full_text),
            "full_text_preview": preview,
            "sections": result.get("sections", []),
            "detected_fields": result.get("detected_fields", {}),
            "requires_manual_paste": result.get("requires_manual_paste", False),
        }

    dispatch["extract_rfp"] = _dispatch_extract_rfp

    def _dispatch_compose_hwpx_draft(inp: dict):
        # Prefer the full intake cached by extract_rfp — the agent only ever
        # saw a compact preview, so whatever `intake` it echoes back here is
        # incomplete. Fall back to the agent-supplied intake only if no
        # cache exists (e.g. compose called without a prior extract_rfp).
        intake = inp.get("intake")
        cache_path = _intake_cache_path(thread_ts)
        if cache_path.exists():
            try:
                intake = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception as _cache_exc:  # noqa: BLE001
                _log.warning(
                    "intake-cache read failed, using agent-supplied intake: %s",
                    _cache_exc,
                )
        # Phase D — route to the L0→L4 orchestrator instead of the legacy
        # compose_hwp_draft. propose_and_render wraps propose_l0_l4 with the
        # same file-rendering layer (_compose_via_document) so the return
        # dict shape stays compatible with upload_pdf_to_thread / Notion KB
        # backup / project-page auto-create on the caller side.
        return _propose_orchestrator_mod.propose_and_render(
            intake=intake if intake is not None else inp,
            ctx=ctx,
            # PDF is the default deliverable: the in-process pdf_writer
            # path has no subprocess-CLI fragility. The agent may still
            # request hwpx/hwp/docx explicitly via the tool schema.
            format=inp.get("format", "pdf"),
        )

    dispatch["compose_hwpx_draft"] = _dispatch_compose_hwpx_draft

    # Channel-aware tools: wire raising stubs if channel_id or slack_client absent
    if ctx.channel_id and ctx.slack_client is not None:
        # Capture channel_id/thread_ts/slack_client in closure variables
        _ch = ctx.channel_id
        _ts = thread_ts
        _wc = ctx.slack_client

        dispatch["upload_hwpx_to_thread"] = (
            lambda inp: _slack_upload_mod.upload_hwpx_to_thread(
                channel=_ch,
                thread_ts=_ts,
                hwpx_path=inp["hwpx_path"],
                title=inp.get("title"),
                client=_wc,
            )
        )
        dispatch["upload_docx_to_thread"] = (
            lambda inp: _slack_upload_mod.upload_docx_to_thread(
                channel=_ch,
                thread_ts=_ts,
                docx_path=inp["docx_path"],
                title=inp.get("title"),
                client=_wc,
            )
        )
        dispatch["upload_pdf_to_thread"] = (
            lambda inp: _slack_upload_mod.upload_pdf_to_thread(
                channel=_ch,
                thread_ts=_ts,
                pdf_path=inp["pdf_path"],
                title=inp.get("title"),
                client=_wc,
            )
        )
    else:
        dispatch["upload_hwpx_to_thread"] = _raising_stub("upload_hwpx_to_thread")
        dispatch["upload_docx_to_thread"] = _raising_stub("upload_docx_to_thread")
        dispatch["upload_pdf_to_thread"] = _raising_stub("upload_pdf_to_thread")

    return dispatch


def get_capability(config: Config) -> Capability | None:
    if config.proposal_mode == "off":
        return None
    return Capability(
        name="proposal",
        prompt_section=_prompt_section(config.proposal_mode),
        tools=_RFP_TOOLS,
        dispatch_factory=_build_dispatch,
    )
