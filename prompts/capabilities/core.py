"""core capability — always on.

Owns the ask_user_question tool. The agent loop short-circuits this tool
before dispatch (it pauses the loop to ask the user), so it has no handler.
The prompt rules for asking questions live in frame.HEADER, so core
contributes no prompt section of its own.
"""
from __future__ import annotations

from config import Config
from prompts.capabilities.base import ASK_USER_TOOL, Capability
from services.run_context import RunContext

# ASK_USER_TOOL is re-exported from base (its single source of truth) so that
# `core.ASK_USER_TOOL` resolves for callers such as agent.py.

_ASK_USER_QUESTION_TOOL = {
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
}


def _build_dispatch(ctx: RunContext) -> dict:
    return {}


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="core",
        prompt_section="",
        tools=[_ASK_USER_QUESTION_TOOL],
        dispatch_factory=_build_dispatch,
    )
