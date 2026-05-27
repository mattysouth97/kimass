"""notion capability — Notion CRUD + project-KB query."""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import notion
from services import projects as _projects_mod
from services.run_context import RunContext

_NOTION_SECTION = """## Notion 워크플로우

Notion 도구 사용 규칙:
- 사용자가 페이지를 찾아달라, 페이지 내용을 요약·인용해달라, 새 페이지를 만들어달라, 기존 페이지에 내용을 추가해달라고 요청하면 적절한 도구를 자동으로 호출하세요.
- 도구가 오류를 반환하면 사용자에게 어떤 단계에서 문제가 생겼는지 알려주세요. 임의로 추측하지 마세요.

Notion 사용 가이드:
- 콘텐츠 검색: notion_search로 페이지·데이터베이스를 찾으세요. 결과의 id, title, url을 후속 호출에 활용하세요.
- 데이터베이스 행 조회: notion_query_database로 행을 가져오세요. data_source_id 또는 database_id 둘 다 허용됩니다. 어떤 스키마든 모든 속성이 반환됩니다.
- 페이지 본문 읽기: notion_read_page로 마크다운 형태로 가져오세요. 본문 + 속성 + freshness_note 포함.
- 속성 변경: notion_update_page_properties로 페이지의 속성을 업데이트하세요. 데이터 소스 스키마에 존재하는 속성만 수정 가능 — Claude가 직접 적절한 속성·값을 판단하세요. 스키마에 없는 속성은 silently skip됩니다.
- 새 페이지: notion_create_page로 부모 페이지 아래 새 페이지를 만드세요.
- 페이지 본문에 내용 추가: notion_append_blocks로 마크다운 내용을 추가하세요.
- 프로젝트 KB 조회: notion_query_projects로 과거 수행 프로젝트(발주처·사업명·한 줄 설명)를 검색하세요. 동일 발주처·유사 사업 사례 확인에 사용합니다.
- 웹 검색: web_search로 외부 자료(기사, 정부 공고, 산업 동향)를 찾으세요. 핵심 키워드를 ko-KR locale로 검색합니다.
- 웹 페이지 읽기: web_fetch로 특정 URL의 본문을 가져오세요 (HTML은 자동으로 텍스트로 변환). web_search 결과 중 깊이 읽어야 할 페이지에 사용하세요.
- 심층 조사: 단순 web_search 한 번으로 부족한 다단계 외부 조사가 필요하면 deep_research를 사용하세요 (KMS 자동 기록 포함; 자세한 tier 규칙은 KMS 활용 규칙 섹션 참고).

응답할 때 항상 출처 페이지의 URL을 인용하세요. 마지막 수정일이 오래된 경우 freshness_note를 그대로 전달하세요."""

_NOTION_TOOLS = [
    {
        "name": "notion_search",
        "description": "Notion 워크스페이스에서 페이지 또는 데이터베이스를 검색합니다. 사용자가 특정 주제, 문서, 또는 페이지에 대해 물을 때 사용하세요. 결과로 최대 10개의 페이지가 id, title, url, last_edited_time과 함께 반환됩니다.",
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
        "description": "Notion 페이지의 전체 본문(제목 + 모든 블록)을 마크다운 형식으로 가져옵니다. 검색 결과 중 특정 페이지의 실제 내용을 읽어 요약 또는 인용해야 할 때 사용하세요. 반환값에 title, url, markdown이 포함됩니다.",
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
        "description": "지정한 상위 페이지 아래에 새 페이지를 생성합니다. 회의록, 메모, 일일 로그 등 새 문서를 만들어야 할 때 사용하세요. 반환값에 생성된 페이지의 id와 url이 포함됩니다.",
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
        "description": "기존 Notion 페이지 하단에 마크다운 내용을 추가합니다. 기존 내용은 절대 수정되지 않으며, 새 블록이 마지막에 추가됩니다. 회의 결과 기록, 상태 업데이트, 로그 추가에 사용하세요.",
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
        "name": "notion_query_database",
        "description": "Notion 데이터베이스의 행을 조회합니다. 어떤 스키마든 동적으로 읽습니다. data_source_id 또는 database_id를 받으며, 모든 속성을 plain 값으로 렌더링한 결과를 반환합니다. 결과: list[{id, url, title, last_edited_time, properties: {속성명: 값}}]. filter는 Notion API filter 객체 (예: {'property': '진행 상태', 'status': {'equals': '진행 중'}}).",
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
        "description": "Notion 페이지의 속성을 업데이트합니다. 어떤 페이지의 어떤 속성도 수정 가능 — 데이터 소스 스키마에서 각 속성의 타입을 자동 감지합니다. props는 {속성명: 값} dict. 값의 형식은 속성 타입에 따라 다릅니다: select/status는 옵션 이름 (문자열), multi_select는 옵션 이름 리스트, date는 'YYYY-MM-DD' 문자열 또는 {start, end} dict, people/relation은 ID 리스트, number는 숫자, checkbox는 boolean, title/rich_text/url/email/phone_number는 문자열. 스키마에 없는 속성은 조용히 skip됩니다.",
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
    },
]


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {
        "notion_search":                 lambda inp: notion.search(**inp),
        "notion_read_page":              lambda inp: notion.read_page(**inp),
        "notion_create_page":            lambda inp: notion.create_page(**inp),
        "notion_append_blocks":          lambda inp: notion.append_blocks(**inp),
        "notion_query_database":         lambda inp: notion.query_database(**inp),
        "notion_update_page_properties": lambda inp: notion.update_page_properties(**inp),
        "notion_query_projects":         lambda inp: _projects_mod.query_projects(**inp),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="notion",
        prompt_section=_NOTION_SECTION,
        tools=_NOTION_TOOLS,
        dispatch_factory=_build_dispatch,
    )
