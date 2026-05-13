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
        "name": "notion_db_query_projects",
        "description": "프로젝트 데이터베이스에서 프로젝트를 조회합니다. "
                       "사용자가 특정 프로젝트의 현황·상태를 물을 때 또는 활성 프로젝트 목록이 필요할 때 사용합니다. "
                       "filter는 Notion API filter 객체. 결과는 id, 제목, 단계, 진행상황, 담당자, 마지막 업데이트, url 포함.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filter": {"type": "object", "description": "Notion API filter 객체 (예: {'property': '제목', 'title': {'contains': 'Lucia'}})."},
                "limit":  {"type": "integer", "description": "최대 반환 수 (기본 10).", "default": 10},
            },
            "required": ["filter"],
        },
    },
    {
        "name": "notion_update_project_properties",
        "description": "프로젝트 페이지의 속성을 업데이트합니다. "
                       "허용되는 속성: 단계, 진행상황, 마지막 업데이트, 기여자, 의존 프로젝트 (5개). "
                       "다른 속성(제목·담당자·부서 등)을 쓰려고 하면 거부됩니다. "
                       "사용자가 명시적으로 변경을 요청한 속성만 포함하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id": {"type": "string", "description": "프로젝트 페이지 ID."},
                "props":   {"type": "object", "description": "변경할 속성과 값. 예: {'단계': '🟡 보류', '진행상황': '🔴 위험'}."},
            },
            "required": ["page_id", "props"],
        },
    },
    {
        "name": "notion_replace_body_section",
        "description": "프로젝트 페이지 본문의 명명된 섹션 (예: '📋 현황 요약')을 새 내용으로 교체합니다. "
                       "원본 내용은 snapshot으로 반환되어 복구가 가능합니다. "
                       "사용자 승인 후에만 호출하세요.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id":       {"type": "string"},
                "heading_text":  {"type": "string", "description": "이모지 포함 정확한 제목 (예: '📋 현황 요약')."},
                "new_markdown":  {"type": "string"},
            },
            "required": ["page_id", "heading_text", "new_markdown"],
        },
    },
    {
        "name": "notion_append_to_section",
        "description": "프로젝트 페이지의 명명된 섹션에 마크다운 내용을 추가합니다. "
                       "기존 내용은 보존됩니다. '📥 이번 주 받은 업데이트', '📝 업데이트 로그' 섹션에 사용.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id":      {"type": "string"},
                "heading_text": {"type": "string"},
                "markdown":     {"type": "string"},
            },
            "required": ["page_id", "heading_text", "markdown"],
        },
    },
    {
        "name": "notion_clear_section",
        "description": "프로젝트 페이지의 명명된 섹션을 비웁니다. "
                       "삭제된 내용은 snapshot으로 반환됩니다. 주로 '📥 이번 주 받은 업데이트' 섹션을 큐레이션 후 정리할 때 사용.",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_id":      {"type": "string"},
                "heading_text": {"type": "string"},
            },
            "required": ["page_id", "heading_text"],
        },
    },
    {
        "name": "slack_send_dm",
        "description": "특정 Slack 사용자에게 DM을 보냅니다. "
                       "프로젝트 동기화 요청·승인 요청 등 봇이 능동적으로 사용자에게 메시지를 보낼 때 사용. "
                       "한국어 권장.",
        "input_schema": {
            "type": "object",
            "properties": {
                "user_id": {"type": "string", "description": "Slack 사용자 ID (U로 시작)."},
                "text":    {"type": "string", "description": "메시지 내용."},
            },
            "required": ["user_id", "text"],
        },
    },
    {
        "name": "slack_post_to_channel",
        "description": "Slack 채널에 메시지를 게시합니다. 채널 이름(#projects-weekly) 또는 채널 ID 사용 가능.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string"},
                "text":    {"type": "string"},
            },
            "required": ["channel", "text"],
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
