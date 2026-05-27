"""research capability — web search/fetch, deep research, and KMS tools."""
from __future__ import annotations

import datetime as _dt
import logging
from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import web_search, web_fetch
from services import deep_research as _dr_mod
from services import notion_kb as _notion_kb_mod
from services import response_blocks as _rb_mod
from services.run_context import RunContext

_log = logging.getLogger("kimbiseo.capabilities.research")

# ---------------------------------------------------------------------------
# KMS rules prompt section — verbatim split of system_kr.py:434-460
# HEAD + branch + TAIL reproduces each golden byte-for-byte.
# ---------------------------------------------------------------------------
_KMS_RULES_HEAD = """## KMS 활용 규칙 (research-flywheel)

답변에 자료 조사가 필요할 때:
"""

_KMS_RULES_PRIMARY = """- 먼저 kms_query 또는 kms_find_page로 기존 KMS 페이지를 확인하세요. 관련 페이지가 있으면 인용하여 답하세요.
- KMS에 답이 없을 때 web_search 또는 deep_research를 호출하세요.
- KIMBISEO_KMS_PRIMARY=1이 설정되어 있어 KMS가 우선됩니다.
"""

_KMS_RULES_WEB_FIRST = """- 우선 web_search 또는 deep_research로 외부 자료를 조사하세요. (현재 KMS가 충분히 갖춰지지 않았습니다.)
- 환경변수 KIMBISEO_KMS_PRIMARY=1이 설정되면 먼저 kms_query 또는 kms_find_page로 KMS를 확인하도록 전환됩니다.
- 그 동안에도 deep_research 결과는 자동으로 raw 형식으로 KMS에 기록되어 점차 KMS가 풍부해집니다.
"""

_KMS_RULES_TAIL = """
**deep_research tier 선택 규칙:**
- `tier='deep'` (기본값) — 사용자가 "깊이 조사", "심층", "철저히 알아봐", "deep research" 등을 명시하거나 `/김비서 research <주제>` 슬래시 명령으로 트리거한 경우. 또한 트렌드·시장·경쟁사·정책 등 다출처 종합이 필요한 조사 주제는 기본적으로 deep입니다. Web + Notion KMS cross-reference 4단계 (~3-5분).
- `tier='normal'` — 단일 사실 한 가지(예: 회사명·날짜·정의)만 확인하면 충분한 짧은 후속 질문. 현재 Slack 스레드 맥락 + Web만 사용 (KMS cross-reference 생략, ~30-60초). 애매하면 `deep`을 선택하세요.
- 단순 한 줄 답변이 필요한 일반 질의는 deep_research 대신 web_search를 호출하세요. deep_research는 결과를 KMS에 영구 기록하므로 의미 있는 조사 주제에만 사용합니다.

**중요 — KMS 기록 시 사전 요약 금지:**
- deep_research가 작성하는 KMS 페이지는 raw 형식 (출처 + 요약 본문) 그대로 기록됩니다.
- 봇 측에서 추가로 요약·태그·인사이트 등을 미리 생성하지 마세요. (요약하지 않습니다.)
- KMS의 자체 AI 파이프라인(KMSLinter / PageReviser)이 비동기로 요약(AI Summary)과 태그(Tags)를 채워넣습니다.
- AI Summary, Tags 필드는 항상 비워둡니다.

**출처 표기 (반드시):**
- 외부 자료에서 가져온 모든 사실은 출처 URL과 함께 제시하세요.
- 답변 끝에 출처 섹션을 두고 <URL|페이지 제목> 형식으로 인용하세요.
- KMS 페이지를 참고했다면 답변 끝에 KMS 페이지 링크도 함께 인용하세요."""


def _kms_rules_section(kms_primary: bool) -> str:
    branch = _KMS_RULES_PRIMARY if kms_primary else _KMS_RULES_WEB_FIRST
    return _KMS_RULES_HEAD + branch + _KMS_RULES_TAIL


# ---------------------------------------------------------------------------
# Tool schemas — verbatim from prompts/tools.py
# ---------------------------------------------------------------------------
_RESEARCH_TOOLS = [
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


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    channel_id = ctx.channel_id
    thread_ts = ctx.thread_ts
    slack_client = ctx.slack_client
    user_id = ctx.user_id

    def _post_progress(progress) -> None:
        """Out-of-band progress emit — Block Kit card to the Slack thread."""
        if not (slack_client and channel_id and thread_ts):
            return
        try:
            blocks = _rb_mod.progress_update_card(
                round_num=progress.round_num,
                total=progress.total,
                status=progress.status,
                detail=getattr(progress, "detail", ""),
            )
            slack_client.chat_postMessage(
                channel=channel_id, thread_ts=thread_ts, blocks=blocks,
            )
        except Exception:  # noqa: BLE001
            _log.warning("progress_post_failed", exc_info=True)

    return {
        "web_search": lambda inp: web_search.web_search(**inp),
        "web_fetch":  lambda inp: web_fetch.fetch(**inp),
        "deep_research": lambda inp: _dr_mod.deep_research(
            query=inp["query"],
            ctx={"user_id": user_id, "channel_id": channel_id, "thread_ts": thread_ts},
            progress_callback=_post_progress,
            tier=inp.get("tier", "deep"),
        ),
        "kms_record_slack_thread": lambda inp: _notion_kb_mod.kms_record_slack_thread(
            name=inp["name"],
            original_link=inp["original_link"],
            participants=inp.get("participants", []),
            date=inp.get("date") or _dt.datetime.now(),
            body_blocks=inp.get("body_blocks", []),
            triggered_by=user_id,
        ),
        "kms_record_research_session": lambda inp: _notion_kb_mod.kms_record_research_session(
            name=inp["name"],
            query=inp["query"],
            tier=inp.get("tier", "normal"),
            inputs=inp.get("inputs", ["Web"]),
            triggered_by=user_id,
            sources=inp.get("sources", []),
            raw_notes_md=inp.get("raw_notes_md", ""),
            original_link=inp.get("original_link", ""),
        ),
        "kms_query": lambda inp: _notion_kb_mod.kms_query(
            inp["filter_text"], inp.get("limit", 5),
        ),
        "kms_find_page": lambda inp: _notion_kb_mod.kms_find_page(
            inp["name_query"],
        ),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="research",
        prompt_section=_kms_rules_section(config.kms_primary),
        tools=_RESEARCH_TOOLS,
        dispatch_factory=_build_dispatch,
    )
