"""Anthropic tool schemas exposed to Claude.

Includes four Notion CRUD tools plus one conversational tool (ask_user_question)
that lets Claude pause for clarification. The Korean descriptions are what Claude
sees when deciding whether to call a tool; write them precisely so the model
picks the right tool for the user's intent.

The variable is still named NOTION_TOOLS for backward compatibility with the
existing imports; conceptually it's "all tools the agent can call."
"""

NOTION_TOOLS = [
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
        "name": "ask_user_question",
        "description": "사용자에게 명확한 답이 필요한 질문을 합니다. "
                       "요청이 모호하거나, 검색 결과 중 어느 것을 선택할지 불분명하거나, "
                       "새 페이지의 부모/제목/내용에 대해 확인이 필요할 때 사용하세요. "
                       "이 도구를 호출하면 대화가 일시 중지되고 질문이 사용자에게 전달됩니다. "
                       "사용자의 답변은 다음 메시지로 전달됩니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "사용자에게 할 질문 (한국어). 한 번에 한 가지만 묻습니다.",
                },
            },
            "required": ["question"],
        },
    },
]
