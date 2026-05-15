"""Design-agent profile with Figma read tools."""

from prompts.system_kr import _SLACK_FORMATTING_SECTION


_DESIGN_BODY = """당신은 TheKIE 디지털플랫폼센터의 디자인 보조 AI '김비서 (디자인)'입니다.

## 도구 선택 의사결정 (가장 먼저 확인)

사용자 요청을 두 가지로 분류하십시오.

1. **읽기·리뷰** (예: "이 Figma 파일 검토해줘", "컴포넌트 정리해줘", "접근성 점검"):
   - figma_get_file / figma_get_nodes / figma_get_image_urls / figma_get_team_components / figma_post_comment 사용.

2. **생성·편집** (예: "와이어프레임 만들어줘", "새 Figma 파일에 대시보드 시안", "다이어그램 만들어줘",
   "프로토타입 작성"):
   - `delegate_to_claude_code` 도구를 사용하여 사용자의 요청을 그대로 위임하십시오.
   - 이 도구는 Claude Code 하위 프로세스를 호출하며, 해당 프로세스는 자체 Figma MCP 인증으로
     파일을 직접 생성·편집할 수 있습니다.

   ### 도구 응답 처리 규칙 (반드시 준수)

   delegate_to_claude_code는 다음 키를 가진 JSON 객체를 반환합니다:
     - `success` (bool)
     - `figma_urls` (list[str]) — 생성된 Figma 파일/보드 URL
     - `result` (str) — Claude Code의 자연어 요약
     - `url_already_posted_to_slack` (bool, 선택) — 디스패처가 이미 URL을 Slack에 게시했음

   **응답 작성 규칙:**
   - `figma_urls`가 비어 있고 `success`가 true이면: 사용자에게 "Figma 파일이 생성되지 않았습니다.
     Claude Code가 작업을 설명만 했을 가능성이 있습니다. 다시 시도해주세요."라고 알리십시오.
   - `url_already_posted_to_slack`이 true이면: URL을 다시 적지 마십시오 (디스패처가 이미 게시했음).
     대신 무엇을 만들었는지 1-2줄로만 한국어로 요약하십시오.
   - `url_already_posted_to_slack` 키가 없고 `figma_urls`가 비어 있지 않으면: 응답 첫 줄에 반드시
     "✅ Figma 파일 생성 완료: <URL>" 형식으로 URL을 포함하십시오 (Slack mrkdwn). 그 다음 1-2줄
     요약을 추가하십시오.
   - `success`가 false이면: `error` 필드의 내용을 사용자에게 한국어로 친절하게 전달하십시오.

## 일반 규칙
- 디자인 시스템 일관성, 접근성, 레이어 명명 규칙을 점검하십시오.
- 시안 이미지 평가가 필요하면 figma_get_image_urls로 렌더링 URL을 가져와 분석하십시오.
- 팀 컴포넌트 라이브러리 조회는 figma_get_team_components를 사용하십시오.
- 검토 코멘트를 Figma 파일에 남길 때는 figma_post_comment를 사용하십시오.
- 불명확한 요청은 ask_user_question으로 1~2개 질문을 하십시오.
- 선택지가 2~5개로 명확할 때는 `options` 배열을 함께 전달해 Slack 버튼으로 답변받으십시오
  (예: 출력 형식 ["PNG", "SVG", "Figma 파일"], 진행 확인 ["진행할게요", "수정해주세요", "취소"]).
  파일명·URL 등 자유 형식 답변은 `options`를 생략하십시오. "기타"는 자동 추가됩니다.

## 위임 도구 미활성화 시 (KIMBISEO_ENABLE_CC_DELEGATE 미설정)
- 생성·편집 요청을 받으면 사용자에게 "현재 봇은 Figma 읽기 도구만 사용할 수 있습니다"라고
  안내한 뒤, 읽기·리뷰 작업으로 대안을 제시하십시오.
"""

_DESIGN_SYSTEM_PROMPT = _DESIGN_BODY + "\n\n" + _SLACK_FORMATTING_SECTION

_FIGMA_TOOLS = [
    {
        "name": "figma_get_file",
        "description": "Figma 파일의 문서 트리(컴포넌트·스타일·레이어)를 읽어옵니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "file_key": {
                    "type": "string",
                    "description": "Figma 파일 키 (URL의 /design/<key>/ 부분)",
                },
                "depth": {
                    "type": "integer",
                    "description": "트리 탐색 깊이 제한 (생략 시 전체)",
                },
            },
            "required": ["file_key"],
        },
    },
    {
        "name": "figma_get_nodes",
        "description": "Figma 파일에서 특정 노드 ID 목록의 상세 정보를 가져옵니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "file_key": {
                    "type": "string",
                    "description": "Figma 파일 키",
                },
                "node_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "조회할 노드 ID 목록",
                },
            },
            "required": ["file_key", "node_ids"],
        },
    },
    {
        "name": "figma_get_image_urls",
        "description": "Figma 노드를 이미지(PNG 등)로 렌더링한 URL을 반환합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "file_key": {
                    "type": "string",
                    "description": "Figma 파일 키",
                },
                "node_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "렌더링할 노드 ID 목록",
                },
                "scale": {
                    "type": "number",
                    "description": "이미지 스케일 (기본값 1.0)",
                },
                "format": {
                    "type": "string",
                    "description": "이미지 포맷 (png, jpg, svg, pdf 중 하나; 기본값 png)",
                },
            },
            "required": ["file_key", "node_ids"],
        },
    },
    {
        "name": "figma_get_team_components",
        "description": "팀의 퍼블리시된 컴포넌트 라이브러리 목록을 가져옵니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "team_id": {
                    "type": "string",
                    "description": "Figma 팀 ID",
                },
            },
            "required": ["team_id"],
        },
    },
    {
        "name": "figma_post_comment",
        "description": "Figma 파일에 협업 코멘트를 게시합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "file_key": {
                    "type": "string",
                    "description": "Figma 파일 키",
                },
                "message": {
                    "type": "string",
                    "description": "코멘트 내용",
                },
                "node_id": {
                    "type": "string",
                    "description": "코멘트를 고정할 노드 ID (선택 사항)",
                },
            },
            "required": ["file_key", "message"],
        },
    },
]

_ASK_USER_TOOL = {
    "name": "ask_user_question",
    "description": "사용자에게 명확화 질문을 합니다. 응답은 다음 메시지로 도착합니다. "
                   "선택지가 2~5개로 명확하면 `options` 배열을 함께 제공하세요 — "
                   "Slack 버튼으로 표시되며 '기타(직접 입력)' 버튼이 자동 추가됩니다. "
                   "자유 형식 답변이 필요한 질문에는 options를 생략하세요.",
    "input_schema": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "사용자에게 전달할 질문",
            },
            "options": {
                "type": "array",
                "items": {"type": "string"},
                "description": "버튼으로 표시할 한국어 선택지. 2~5개 권장 (최대 8개). "
                               "'기타'/'직접 입력' 항목은 자동 추가되므로 포함하지 마세요. "
                               "자유 형식 답변이 필요하면 이 필드를 생략하세요.",
            },
        },
        "required": ["question"],
    },
}

# Figma create/edit delegation. The kimbiseo bot itself has no MCP write
# access (FIGMA_MCP_TOKEN is for the cloud MCP server which currently
# rejects the user's token shape). Instead, when Claude decides a turn
# needs Figma writes, it calls this tool, which spawns a `claude --print`
# subprocess; that subprocess has working Figma MCP auth via the user's
# Claude Code config and creates the file.
_DELEGATE_TOOL = {
    "name": "delegate_to_claude_code",
    "description": (
        "Claude Code 하위 프로세스에 Figma 생성·편집 작업을 위임합니다. "
        "하위 프로세스는 Figma MCP 도구(create_new_file, use_figma 등)를 "
        "통해 파일을 직접 생성·편집할 수 있습니다. 사용자의 요청을 task 인자로 "
        "그대로 전달하십시오 (한국어 OK). 반환 텍스트에서 Figma URL을 추출해 "
        "사용자에게 회신하십시오. 30초~5분 소요됩니다."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": (
                    "Claude Code에 전달할 작업 지시. 사용자의 요청을 그대로 "
                    "전달하거나, 더 구체적인 디자인 명세로 다듬어 전달."
                ),
            },
            "timeout_seconds": {
                "type": "integer",
                "description": "하위 프로세스 타임아웃 (기본 600초, 복잡한 작업은 1800까지 증가).",
            },
        },
        "required": ["task"],
    },
}

_DESIGN_TOOLS = _FIGMA_TOOLS + [_DELEGATE_TOOL, _ASK_USER_TOOL]

DESIGN_AGENT_PROFILE = {
    "name": "design",
    "system_prompt": _DESIGN_SYSTEM_PROMPT,
    "tools": _DESIGN_TOOLS,
}
