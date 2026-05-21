"""g2b capability — 나라장터 입찰공고 search."""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import g2b
from services.run_context import RunContext

_G2B_SECTION = """## g2b 워크플로우

나라장터(g2b) 입찰공고 도구 사용 규칙:
- 사용자가 "오늘 입찰공고", "이번 주 EMS 공고", "조달청 공고", "나라장터 공고", "최근 공고" 등을 물으면 g2b_search_bids 도구를 사용하세요.
- 키워드를 명시하지 않으면 기본값 [EMS, BEMS, FEMS, REMS]가 자동 적용됩니다.
- "오늘"은 days_back=1, "이번 주"는 days_back=7, "이번 달"은 days_back=30로 매핑하세요.
- 결과를 정리할 때는 다음을 포함하세요:
  • 공고명 (굵게)
  • 발주기관과 분류 (용역/물품/공사/외자)
  • 입찰마감일시 (마감 임박 순으로 정렬해서 보여줌)
  • 공고 URL (각 공고마다 링크 제공)
- 결과가 0개이면 "검색 조건에 맞는 공고가 없습니다"라고 솔직히 답하고, days_back을 늘려볼지 제안하세요.
- 결과가 10개 이상이면 마감일이 임박한 순으로 상위 10개만 보여주고, 나머지는 "외 N건 더 있음"으로 요약하세요.

예시 응답 형식:
사용자: 오늘 EMS 관련 입찰공고 있어?
김비서:
오늘 등록된 xEMS 관련 공고 3건을 찾았습니다.

1. **○○공단 건물에너지관리시스템(BEMS) 구축 용역**
   - 발주: ○○공단 | 분류: 용역 | 마감: 2026-05-25 18:00
   - 입찰방식: 협상에 의한 계약
   - https://www.g2b.go.kr/...

2. ...

출처: 나라장터 입찰공고 (data.go.kr OpenAPI), 조회일시: <오늘 날짜>"""

_G2B_TOOLS = [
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
]


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {"g2b_search_bids": lambda inp: g2b.search_bids(**inp)}


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="g2b",
        prompt_section=_G2B_SECTION,
        tools=_G2B_TOOLS,
        dispatch_factory=_build_dispatch,
    )
