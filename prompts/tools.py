"""Anthropic tool schemas exposed to Claude.

Includes four Notion CRUD tools plus one conversational tool (ask_user_question)
that lets Claude pause for clarification. The Korean descriptions are what Claude
sees when deciding whether to call a tool; write them precisely so the model
picks the right tool for the user's intent.

The variable is still named NOTION_TOOLS for backward compatibility with the
existing imports; conceptually it's "all tools the agent can call."

When KIMBISEO_ENABLE_RFP_MODE=1 is set, five additional RFP→HWPX tools are
appended to NOTION_TOOLS. Otherwise the legacy 8-tool set is used unchanged.
"""

import os

_LEGACY_TOOLS = [
    {
        "name": "notion_search",
        "description": "Notion 워크스페이스에서 페이지 또는 데이터베이스를 검색합니다. "
                       "사용자가 특정 주제, 문서, 또는 페이지에 대해 물을 때 사용하세요. "
                       "결과로 최대 10개의 페이지가 id, title, url, last_edited_time과 함께 반환됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "검색어. 페이지 제목 또는 내용의 일부.",
                },
                "page_size": {
                    "type": "integer",
                    "description": "반환할 최대 결과 수 (1-20, 기본 10).",
                    "default": 10,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "notion_read_page",
        "description": "Notion 페이지의 전체 본문(제목 + 모든 블록)을 마크다운 형식으로 가져옵니다. "
                       "검색 결과 중 특정 페이지의 실제 내용을 읽어 요약 또는 인용해야 할 때 사용하세요. "
                       "반환값에 title, url, markdown이 포함됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id": {
                    "type": "string",
                    "description": "Notion 페이지 ID (UUID 또는 하이픈 없는 32자리).",
                },
            },
            "required": ["page_id"],
        },
    },
    {
        "name": "notion_create_page",
        "description": "지정한 상위 페이지 아래에 새 페이지를 생성합니다. "
                       "회의록, 메모, 일일 로그 등 새 문서를 만들어야 할 때 사용하세요. "
                       "반환값에 생성된 페이지의 id와 url이 포함됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "parent_page_id": {
                    "type": "string",
                    "description": "새 페이지가 생성될 상위 페이지의 ID.",
                },
                "title": {
                    "type": "string",
                    "description": "새 페이지의 제목.",
                },
                "markdown_body": {
                    "type": "string",
                    "description": "페이지 본문 (마크다운). 비워두면 빈 페이지가 생성됩니다.",
                    "default": "",
                },
            },
            "required": ["parent_page_id", "title"],
        },
    },
    {
        "name": "notion_append_blocks",
        "description": "기존 Notion 페이지 하단에 마크다운 내용을 추가합니다. "
                       "기존 내용은 절대 수정되지 않으며, 새 블록이 마지막에 추가됩니다. "
                       "회의 결과 기록, 상태 업데이트, 로그 추가에 사용하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id": {
                    "type": "string",
                    "description": "내용을 추가할 기존 페이지의 ID.",
                },
                "markdown_body": {
                    "type": "string",
                    "description": "추가할 내용 (마크다운).",
                },
            },
            "required": ["page_id", "markdown_body"],
        },
    },
    {
        "name": "g2b_search_bids",
        "description": "나라장터(g2b)의 입찰공고를 키워드로 검색합니다. "
                       "EMS, BEMS, FEMS, REMS 등 xEMS 관련 공고를 일일 또는 주간 단위로 조회할 때 사용하세요. "
                       "사용자가 '오늘 입찰공고', '이번 주 EMS 공고', '조달청 공고' 등을 물을 때 호출합니다. "
                       "결과는 공고번호로 중복 제거되고, 입찰마감일시 순으로 정렬되어 반환됩니다. "
                       "각 레코드는 공고번호, 공고명, 발주기관, 공고일시, 입찰마감일시, 입찰방식, 분류(용역/물품/공사/외자), URL을 포함합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "검색 키워드 목록. 비워두면 기본값 [EMS, BEMS, FEMS, REMS]가 사용됩니다.",
                },
                "days_back": {
                    "type": "integer",
                    "description": "오늘부터 며칠 전까지 등록된 공고를 조회할지 (1-30, 기본 1=오늘).",
                    "default": 1,
                },
            },
            "required": [],
        },
    },
    {
        "name": "notion_query_database",
        "description": "Notion 데이터베이스의 행을 조회합니다. 어떤 스키마든 동적으로 읽습니다. "
                       "data_source_id 또는 database_id를 받으며, 모든 속성을 plain 값으로 렌더링한 결과를 반환합니다. "
                       "결과: list[{id, url, title, last_edited_time, properties: {속성명: 값}}]. "
                       "filter는 Notion API filter 객체 (예: {'property': '진행 상태', 'status': {'equals': '진행 중'}}).",
        "input_schema": {
            "type": "object",
            "properties": {
                "data_source_id": {"type": "string", "description": "data_source_id 또는 database_id."},
                "filter":         {"type": "object", "description": "Notion API filter 객체 (선택)."},
                "sorts":          {"type": "array",  "description": "정렬 조건 배열 (선택)."},
                "limit":          {"type": "integer", "description": "최대 반환 수 (기본 20).", "default": 20},
            },
            "required": ["data_source_id"],
        },
    },
    {
        "name": "notion_update_page_properties",
        "description": "Notion 페이지의 속성을 업데이트합니다. "
                       "어떤 페이지의 어떤 속성도 수정 가능 — 데이터 소스 스키마에서 각 속성의 타입을 자동 감지합니다. "
                       "props는 {속성명: 값} dict. 값의 형식은 속성 타입에 따라 다릅니다: "
                       "select/status는 옵션 이름 (문자열), multi_select는 옵션 이름 리스트, "
                       "date는 'YYYY-MM-DD' 문자열 또는 {start, end} dict, "
                       "people/relation은 ID 리스트, number는 숫자, checkbox는 boolean, "
                       "title/rich_text/url/email/phone_number는 문자열. "
                       "스키마에 없는 속성은 조용히 skip됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id": {"type": "string", "description": "수정할 페이지의 ID."},
                "props":   {"type": "object", "description": "변경할 속성과 값. 예: {'진행 상태': '진행 중', '우선순위': 'P0'}."},
            },
            "required": ["page_id", "props"],
        },
    },
    {
        "name": "web_search",
        "description": "인터넷 웹 검색을 수행합니다. "
                       "사용자가 직접 최신 정보나 외부 자료를 요청할 때 호출합니다. "
                       "locale 기본값은 'ko-KR'이며 한국어 검색에 최적화되어 있습니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "검색어.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "반환할 최대 결과 수 (1-20, 기본 8).",
                    "default": 8,
                },
                "locale": {
                    "type": "string",
                    "description": "검색 로케일 (기본 'ko-KR').",
                    "default": "ko-KR",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_fetch",
        "description": "공개 URL의 내용을 텍스트로 가져옵니다. HTML 페이지, 기사, 정부 공고, "
                       "디자인 가이드, 외부 문서 등을 읽을 때 사용하세요. web_search 결과 중 "
                       "특정 URL을 깊이 읽고 싶을 때 자주 web_search → web_fetch 순으로 호출합니다. "
                       "최대 5MB까지 다운로드하며, 기본 8000자까지 반환합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "가져올 페이지의 HTTP/HTTPS URL.",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "반환 텍스트의 최대 길이 (기본 8000).",
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "ask_user_question",
        "description": "사용자에게 명확한 답이 필요한 질문을 합니다. "
                       "요청이 모호하거나, 검색 결과 중 어느 것을 선택할지 불분명하거나, "
                       "새 페이지의 부모/제목/내용에 대해 확인이 필요할 때 사용하세요. "
                       "이 도구를 호출하면 대화가 일시 중지되고 질문이 사용자에게 전달됩니다. "
                       "사용자의 답변은 다음 메시지로 전달됩니다. "
                       "\n\n"
                       "**버튼 옵션 제공 규칙 (매우 중요):** "
                       "가능한 답이 2~5개의 명확한 선택지로 좁혀지면 반드시 `options` 배열을 "
                       "함께 제공하세요. Slack 버튼으로 렌더링되어 사용자가 클릭 한 번으로 "
                       "답할 수 있습니다. '기타(직접 입력)' 버튼은 자동으로 추가되므로 "
                       "options에 포함하지 마세요. "
                       "options를 *생략*해야 하는 경우: 자유 형식 입력이 필요한 질문 "
                       "(예: 새 페이지 제목, 검색어, 회사명, URL 등). "
                       "예시 — options 제공: \"PDF로 만들까요, 한글(HWPX)로 만들까요?\" → "
                       "options=[\"PDF\", \"한글(HWPX)\", \"워드(DOCX)\"]. "
                       "예시 — options 생략: \"새 페이지의 제목은 무엇으로 할까요?\".",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "사용자에게 할 질문 (한국어). 한 번에 한 가지만 묻습니다.",
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "버튼으로 표시할 한국어 선택지. 2~5개 권장 (최대 8개). "
                                   "각 항목은 75자 이내의 짧고 명확한 라벨. "
                                   "'기타' 또는 '직접 입력' 항목은 추가하지 마세요 — 자동으로 붙습니다. "
                                   "자유 형식 답변이 필요한 질문에는 이 필드를 생략하세요.",
                },
            },
            "required": ["question"],
        },
    },
]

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

_KMS_TOOLS = [
    {
        "name": "deep_research",
        "description": (
            "특정 주제에 대해 다단계 심층 조사를 실행합니다. "
            "5단계 L0~L4 파이프라인 (질문 분해 → 조사 계획 → 병렬 조사 · 종합 → 인용·모순 검증 → KMS 기록) "
            "로 진행되며, 단계별 진행 상황이 Slack 스레드에 표시됩니다. "
            "L3 검증에서 인용 오류 또는 출처 모순이 발견되면 KMS 기록 전에 사용자에게 [강제 기록] 옵션을 제시합니다. "
            "전체 약 3~5분 소요. 결과는 raw 형식으로 KMS에 자동 저장됩니다 "
            "(KMS의 KMSLinter/PageReviser가 비동기로 요약·태그를 추가합니다). "
            "tier='deep'은 KMS도 cross-reference하고, tier='normal'은 web만 조사합니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "조사 주제 (한국어 권장)."},
                "tier": {
                    "type": "string",
                    "enum": ["normal", "deep"],
                    "description": "조사 깊이. 기본 'deep'. 'normal'은 짧은 일반 조사.",
                    "default": "deep",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "kms_record_slack_thread",
        "description": (
            "Slack 스레드를 raw 구조로 KMS에 기록합니다. "
            "사용자가 명시적으로 특정 스레드를 캡처하라고 요청할 때만 호출하세요. "
            "본문은 # Context + # Transcript 형식으로 자동 포맷됩니다. "
            "AI Summary와 Tags 필드는 비워두며 KMSLinter가 비동기로 채웁니다. "
            "\n\n"
            "참고: participants(참여자 목록), date(시각), body_blocks(전사 블록), triggered_by(트리거 사용자)는 "
            "이 도구에서 노출되지 않으며 봇이 자동으로 스레드 컨텍스트에서 채웁니다. "
            "Claude는 name과 original_link만 정확히 지정하면 됩니다 — 빈 값으로 호출하면 빈 페이지가 만들어집니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "KMS 페이지 제목 (e.g. '[Slack] 회의 요약')."},
                "original_link": {"type": "string", "description": "원본 Slack 스레드 deep link."},
            },
            "required": ["name", "original_link"],
        },
    },
    {
        "name": "kms_record_research_session",
        "description": (
            "조사 세션 결과를 raw 구조로 KMS에 기록합니다. "
            "\n\n"
            "**이 도구를 직접 호출하지 마세요.** deep_research가 4단계 파이프라인을 마친 뒤 "
            "자동으로 호출하여 sources·raw_notes·tier·inputs 등을 채워넣습니다. "
            "Claude가 name과 query만으로 직접 호출하면 sources, raw_notes_md, inputs가 비어 있는 "
            "쓸모없는 KMS 페이지가 생성됩니다. 조사 결과를 기록하려면 항상 deep_research를 사용하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "KMS 페이지 제목."},
                "query": {"type": "string", "description": "조사 주제."},
            },
            "required": ["name", "query"],
        },
    },
    {
        "name": "kms_query",
        "description": (
            "KMS의 페이지를 제목 부분 일치로 검색합니다. "
            "KIMBISEO_KMS_PRIMARY=1이 설정된 경우, 답변 전에 먼저 호출하여 "
            "기존 페이지를 확인하세요. 기본은 web-first지만 deep_research의 "
            "Round 2.5에서 자동 cross-reference에 사용됩니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filter_text": {"type": "string", "description": "검색어 (페이지 제목 부분 일치)."},
                "limit": {"type": "integer", "description": "최대 결과 수 (기본 5).", "default": 5},
            },
            "required": ["filter_text"],
        },
    },
    {
        "name": "kms_find_page",
        "description": (
            "KMS에서 토픽명 부분 일치로 단일 페이지를 찾습니다. "
            "여러 결과 중 첫 번째를 반환합니다. None이면 일치하는 페이지가 없습니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name_query": {"type": "string", "description": "찾을 페이지 제목 키워드."},
            },
            "required": ["name_query"],
        },
    },
]

_rfp_autonomous = os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1"
_rfp_writer = os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1"
if _rfp_autonomous and _rfp_writer:
    raise RuntimeError(
        "KIMBISEO_ENABLE_RFP_MODE와 KIMBISEO_ENABLE_RFP_WRITER_MODE는 동시에 활성화할 수 없습니다. "
        "두 모드 중 하나만 선택하세요."
    )

# Project-memory retrieval — always exposed (not gated by RFP mode) so the
# planning agent can pull past 발주처/사업 context on every turn, not only
# during RFP drafts. Defined here rather than in _LEGACY_TOOLS to keep this
# new addition reviewable as a focused diff.
_NOTION_QUERY_PROJECTS_TOOL = {
    "name": "notion_query_projects",
    "description": (
        "프로젝트 KB(Notion 데이터베이스)에서 과거 수행 프로젝트를 검색합니다. "
        "새 RFP를 시작하기 전 동일 발주처·유사 사업 사례를 확인하거나, "
        "사용자가 '이전에 한 X 프로젝트 찾아줘'라고 요청할 때 사용하세요. "
        "filter_text는 제목과 한 줄 설명 양쪽에 매칭됩니다."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "filter_text": {
                "type": "string",
                "description": "검색어 (예: '한국해양교통안전공단', '블록체인', 'EMS').",
            },
            "limit": {
                "type": "integer",
                "description": "반환 최대 결과 수 (기본 5).",
                "default": 5,
            },
        },
        "required": ["filter_text"],
    },
}

NOTION_TOOLS = (
    _LEGACY_TOOLS
    + _KMS_TOOLS
    + [_NOTION_QUERY_PROJECTS_TOOL]
    + (_RFP_TOOLS if (_rfp_autonomous or _rfp_writer) else [])
)
