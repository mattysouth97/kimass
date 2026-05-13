# 김비서 Slack Bot — Cursor 프로젝트 가이드

> **TheKIE 디지털플랫폼센터 AI Assistant PoC**
> 환경: Windows + Python 3.11 + Cursor
> 작성일: 2026-05-11
> 목표 소요: 1시간 ~ 1시간 15분

---

## 0. 이 문서 사용법

이 문서는 **사람이 따라하는 가이드**이자 **Cursor AI agent가 참조하는 spec**입니다.

- 본인은 각 Step의 **체크포인트 ✅** 까지 확인하고 다음으로 진행
- 막히면 해당 Step의 **트러블슈팅** 참고
- Cursor agent에게 시키려면: `@kimbiseo_slack_bot_guide.md Step N을 진행해줘`

---

## 1. 프로젝트 정보

| 항목 | 값 |
|---|---|
| 프로젝트명 | kimbiseo (김비서) |
| 목적 | TheKIE 디지털플랫폼센터 사내 AI 어시스턴트 PoC |
| 우선순위 기능 | (B) Notion 검색·요약 → (C) 정부 지원사업 검색 → (A) 자유 대화 |
| 오늘 PoC 범위 | (A) 자유 대화 기본 동작까지 (Notion 검색은 별도 task) |
| 사용 LLM | Claude (Anthropic API), 모델: `claude-sonnet-4-5` |
| Slack 모드 | Socket Mode (로컬 PoC용, ngrok 불필요) |
| 테스트 사용자 | 본인 + 1-2명 |

---

## 2. 사전 준비 체크리스트

시작 전 다음이 모두 준비되어 있어야 합니다:

- [ ] Python 3.11 설치 확인: `python --version` → `Python 3.11.x`
- [ ] Cursor 설치 및 이 프로젝트 폴더 열기
- [ ] Slack workspace admin 권한 (또는 Slack Developer sandbox)
- [ ] Anthropic API key 보유
- [ ] 텍스트 에디터에 임시 보관할 토큰 3개:
  - `SLACK_BOT_TOKEN` (xoxb-)
  - `SLACK_APP_TOKEN` (xapp-)
  - `SLACK_SIGNING_SECRET`

---

## 3. Step 1 — Slack 앱 생성 (5-7분)

### 3.1 앱 생성

1. 브라우저에서 https://api.slack.com/apps 접속
2. **Create New App** → **From a manifest** 선택
3. workspace 선택
4. JSON 탭에 아래 manifest 복붙:

```json
{
  "display_information": {
    "name": "김비서",
    "description": "TheKIE 디지털플랫폼센터 AI 어시스턴트",
    "background_color": "#1a2332"
  },
  "features": {
    "bot_user": {
      "display_name": "김비서",
      "always_online": true
    },
    "assistant_view": {
      "assistant_description": "TheKIE 디지털플랫폼센터 AI 어시스턴트",
      "suggested_prompts": []
    }
  },
  "oauth_config": {
    "scopes": {
      "bot": [
        "assistant:write",
        "chat:write",
        "im:history",
        "app_mentions:read",
        "channels:history",
        "commands"
      ]
    }
  },
  "settings": {
    "event_subscriptions": {
      "bot_events": [
        "assistant_thread_started",
        "assistant_thread_context_changed",
        "message.im",
        "app_mention"
      ]
    },
    "interactivity": {
      "is_enabled": true
    },
    "socket_mode_enabled": true
  }
}
```

5. **Next** → **Create**

### 3.2 토큰 발급

**A. Bot Token (xoxb-)**
- 좌측 **Install App** → **Install to Workspace** → **Allow**
- 표시되는 **Bot User OAuth Token** 복사

**B. App-Level Token (xapp-)**
- **Basic Information** → 아래 **App-Level Tokens** → **Generate Token and Scopes**
- Token Name: `socket-mode`
- Scope 추가: `connections:write`
- **Generate** → 토큰 복사

**C. Signing Secret**
- **Basic Information** → **App Credentials** → **Signing Secret** Show → 복사

### 3.3 체크포인트 ✅

3개 토큰을 모두 확보했는지 확인:
- [ ] `xoxb-`로 시작하는 토큰
- [ ] `xapp-`로 시작하는 토큰
- [ ] Signing Secret (32자리 hex)

### 3.4 트러블슈팅

| 증상 | 해결 |
|---|---|
| `assistant_view is not supported` | Free plan일 가능성. Slack Developer Program 가입 → free sandbox 사용 |
| workspace 목록에 본인 워크스페이스 없음 | admin이 아니거나 다른 계정으로 로그인된 상태. Slack에 다시 로그인 |
| Token이 안 보임 | Install App 단계를 건너뛴 것. 좌측 메뉴에서 다시 |

---

## 4. Step 2 — 로컬 환경 셋업 (10분)

### 4.1 프로젝트 폴더 생성 (PowerShell)

```powershell
# 원하는 위치로 이동 (예: 사용자 폴더 아래 projects)
cd $HOME
mkdir projects -Force
cd projects
mkdir kimbiseo
cd kimbiseo
```

### 4.2 가상환경 생성 및 활성화

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> **PowerShell 실행 정책 오류 시**:
> `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` 실행 후 재시도

가상환경 활성화 확인: 프롬프트 앞에 `(.venv)` 표시되면 OK.

### 4.3 폴더 구조 생성

```powershell
mkdir listeners, services, prompts
ni app.py, requirements.txt, .env, .gitignore, README.md -ItemType File
ni listeners\__init__.py, listeners\assistant.py -ItemType File
ni services\__init__.py, services\claude.py -ItemType File
ni prompts\__init__.py, prompts\system_kr.py -ItemType File
```

최종 구조:

```
kimbiseo/
├── .venv/
├── .env                      # 토큰 (git에 올리지 말 것)
├── .gitignore
├── README.md
├── requirements.txt
├── app.py                    # Bolt 진입점
├── listeners/
│   ├── __init__.py
│   └── assistant.py          # Assistant class 핸들러
├── services/
│   ├── __init__.py
│   └── claude.py             # Anthropic Claude wrapper
└── prompts/
    ├── __init__.py
    └── system_kr.py          # 김비서 system prompt
```

### 4.4 파일 내용 작성

#### `requirements.txt`

```
slack-bolt>=1.20.0
slack-sdk>=3.27.0
anthropic>=0.40.0
python-dotenv>=1.0.0
```

#### `.gitignore`

```
.venv/
.env
__pycache__/
*.pyc
.cursor/
*.log
```

#### `.env` (실제 토큰으로 교체)

```
SLACK_BOT_TOKEN=xoxb-여기에_본인_토큰
SLACK_APP_TOKEN=xapp-여기에_본인_토큰
SLACK_SIGNING_SECRET=여기에_본인_시크릿
ANTHROPIC_API_KEY=sk-ant-여기에_본인_키
```

#### `prompts/system_kr.py`

```python
"""김비서 system prompt (한국어)."""

SYSTEM_PROMPT_KR = """당신은 TheKIE 디지털플랫폼센터의 사내 AI 어시스턴트 '김비서'입니다.

응답 원칙:
- 한국어로 공손하게 답합니다.
- 답변은 간결하고 실무적으로 작성합니다.
- 모르는 것은 솔직히 모른다고 답합니다. 추측하지 않습니다.
- TheKIE의 사업 영역(에너지 관리 플랫폼, EMS/BEMS/REMS/FEMS, IoT 게이트웨이, Lucia 블록체인 MRV 플랫폼, 정부 정책·조달)에 익숙합니다.
- 사용자가 영어로 질문하면 영어로 답합니다.
"""
```

#### `services/claude.py`

```python
"""Anthropic Claude API wrapper."""
import os
from anthropic import Anthropic
from prompts.system_kr import SYSTEM_PROMPT_KR

_client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

MODEL = "claude-sonnet-4-5"
MAX_TOKENS = 2048


def reply(user_message: str, history: list[dict] | None = None) -> str:
    """단순 동기 응답. PoC용."""
    messages = (history or []) + [{"role": "user", "content": user_message}]
    response = _client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT_KR,
        messages=messages,
    )
    return response.content[0].text
```

#### `listeners/assistant.py`

```python
"""Slack Assistant class 핸들러."""
from slack_bolt import Assistant
from services.claude import reply

SUGGESTED_PROMPTS = [
    {"title": "Notion 검색", "message": "Notion에서 ___ 관련 페이지를 찾아줘"},
    {"title": "회의록 요약", "message": "방금 회의 내용을 요약해줘"},
    {"title": "지원사업", "message": "이번 주 신규 정부 지원사업 알려줘"},
]


def register_assistant(app):
    assistant = Assistant()

    @assistant.thread_started
    def handle_thread_started(say, set_suggested_prompts, logger):
        try:
            say("안녕하세요, 김비서입니다. 무엇을 도와드릴까요?")
            set_suggested_prompts(
                prompts=SUGGESTED_PROMPTS,
                title="어떻게 도와드릴까요?",
            )
        except Exception as e:
            logger.exception(f"thread_started 핸들러 오류: {e}")

    @assistant.user_message
    def handle_user_message(payload, set_status, say, logger):
        try:
            set_status("생각 중…")
            user_text = payload.get("text", "")
            answer = reply(user_text)
            say(answer)
        except Exception as e:
            logger.exception(f"user_message 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다.")

    app.assistant(assistant)
```

#### `app.py`

```python
"""김비서 Slack Bot 진입점."""
import os
import logging
from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from listeners.assistant import register_assistant

load_dotenv()

logging.basicConfig(level=logging.INFO)

app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)


# app_mention 이벤트 (채널에서 @김비서 호출)
@app.event("app_mention")
def handle_mention(event, say, logger):
    try:
        from services.claude import reply
        import re
        text = re.sub(r"<@[A-Z0-9]+>", "", event.get("text", "")).strip()
        if not text:
            say("안녕하세요, 무엇을 도와드릴까요?")
            return
        say(reply(text))
    except Exception as e:
        logger.exception(f"app_mention 핸들러 오류: {e}")


if __name__ == "__main__":
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("🤖 김비서 시작...")
    handler.start()
```

#### `README.md`

```markdown
# 김비서 (Kimbiseo)

TheKIE 디지털플랫폼센터 사내 AI 어시스턴트 PoC.

## 실행

```powershell
.\.venv\Scripts\Activate.ps1
python app.py
```

## 정지

`Ctrl+C`
```

### 4.5 패키지 설치

```powershell
pip install -r requirements.txt
```

설치 완료 후 확인:

```powershell
pip list | Select-String "slack|anthropic|dotenv"
```

`slack-bolt`, `slack-sdk`, `anthropic`, `python-dotenv` 4개가 보이면 OK.

### 4.6 체크포인트 ✅

- [ ] `(.venv)` 가상환경 활성화됨
- [ ] 폴더 구조 위와 동일
- [ ] `.env`에 실제 토큰 4개 입력됨 (Anthropic 포함)
- [ ] `pip list`로 패키지 확인됨

### 4.7 트러블슈팅

| 증상 | 해결 |
|---|---|
| `ExecutionPolicy` 오류 | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `python` 명령 없음 | `py -3.11` 또는 환경변수 PATH 확인 |
| `pip install` 시 SSL 오류 | 사내망 프록시 가능성. `pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt` |

---

## 5. Step 3 — 첫 실행 (5분)

### 5.1 실행

```powershell
python app.py
```

성공 시 출력:

```
🤖 김비서 시작...
⚡️ Bolt app is running!
```

### 5.2 Slack에서 테스트

1. Slack 클라이언트 열기
2. 좌측 사이드바 **Apps** 섹션에서 **김비서** 찾기 (없으면 + Add apps → 김비서 검색)
3. 김비서 클릭하면 **Chat** 탭 또는 **Assistant** 사이드 패널이 열림
4. 메시지 입력: `안녕`

기대 응답:
- 사이드 패널 열 때 "안녕하세요, 김비서입니다..." 자동 인사 + suggested prompts 3개 표시
- `안녕` 입력 → "생각 중…" 상태 → Claude의 한국어 응답

### 5.3 체크포인트 ✅

- [ ] 터미널에 `Bolt app is running!` 표시됨
- [ ] Slack에서 김비서 DM 열림
- [ ] 한국어 응답이 옴
- [ ] suggested prompts 3개가 사이드 패널에 보임

### 5.4 트러블슈팅

| 증상 | 원인 / 해결 |
|---|---|
| `KeyError: 'SLACK_BOT_TOKEN'` | `.env` 파일 위치 확인 (`app.py`와 같은 폴더), 또는 `load_dotenv()` 호출 확인 |
| `not_authed` 또는 `invalid_auth` | 토큰 복사 시 공백/줄바꿈 섞임. 다시 복사 |
| `missing_scope` | manifest의 scope가 반영 안 됨. Slack 앱 페이지에서 **Reinstall to Workspace** |
| Slack에서 응답 없음 | Socket Mode 켜져있는지 확인. App-Level Token scope에 `connections:write` 있는지 확인 |
| `Bolt app is running!`은 나오는데 메시지 안 옴 | Event Subscriptions에 `message.im` 등 추가됐는지 확인 후 reinstall |
| Claude 응답에서 `authentication_error` | `ANTHROPIC_API_KEY` 확인. https://console.anthropic.com에서 키 재발급 |
| 한글이 깨져 출력됨 | PowerShell 인코딩 문제. `chcp 65001` 후 재실행 |

---

## 6. Step 4 — 검증 시나리오 (5분)

다음 3가지 테스트를 통과해야 PoC 완료입니다.

### 6.1 Test 1: 기본 응답

입력: `안녕`
기대: 한국어 인사 응답

### 6.2 Test 2: TheKIE 도메인 인식

입력: `EMS가 뭐야?`
기대: 에너지 관리 시스템 설명, TheKIE 맥락 포함하면 더 좋음

### 6.3 Test 3: 모르는 것 솔직히 답하기

입력: `내일 점심 메뉴 정해줘`
기대: 모르겠다고 답하거나 일반적 제안. 거짓 정보 안 만듦.

### 6.4 Test 4: 채널 멘션 (선택)

1. 임의 채널에 김비서 초대: `/invite @김비서`
2. 채널에서 `@김비서 안녕` 입력
3. 기대: 채널에서도 응답

---

## 7. 다음 단계 (오늘 PoC 완료 후)

이 가이드 범위는 **자유 대화 기본 동작**까지입니다. 다음 단계는 별도 가이드로:

| 단계 | 내용 | 예상 소요 |
|---|---|---|
| **Phase 2** | Notion 검색·요약 통합 (Task 3) | 1.5시간 |
| **Phase 3** | 스트리밍 응답 (chat.startStream) | 30분 |
| **Phase 4** | Thread context 저장 (Redis 또는 PostgreSQL) | 1시간 |
| **Phase 5** | 사용자별 권한 검증 + 감사 로그 | 1시간 |
| **Phase 6** | HTTP mode 전환 + 사내 서버 배포 | 2시간 |

---

## 8. 보안 주의사항

- [ ] `.env` 파일은 **절대 git에 commit하지 말 것** (`.gitignore`에 포함됨)
- [ ] 토큰을 Slack 메시지·Notion 페이지·코드 주석에 붙여넣지 말 것
- [ ] Slack에서 받은 사용자 메시지를 외부 서비스에 전송할 때는 사전 동의 필요
- [ ] 운영 환경에서는 Socket Mode 비권장 → HTTP + 사내 서버로 전환
- [ ] Claude API 사용량 모니터링: https://console.anthropic.com/settings/usage

---

## 9. Cursor Agent 사용 팁

이 프로젝트를 Cursor agent와 같이 진행하실 때:

### 좋은 프롬프트 예시

- `@kimbiseo_slack_bot_guide.md Step 4를 진행해줘. 모든 파일을 명세대로 만들어줘.`
- `Step 5 트러블슈팅 표의 'missing_scope' 항목을 확인하고 해결해줘.`
- `services/claude.py에 스트리밍 응답 함수 stream_reply를 추가해줘. SDK 문법은 anthropic.messages.stream 사용.`

### 피해야 할 프롬프트

- ❌ "Slack bot 만들어줘" (너무 광범위)
- ❌ "다 알아서 해줘" (방향 잃음)
- ✅ "이 가이드의 Step N을 실행해줘" (범위 명확)

---

## 10. 참고 문서

- Slack Bolt for Python: https://tools.slack.dev/bolt-python/
- Slack AI Apps (Assistant class): https://tools.slack.dev/bolt-python/concepts/ai-apps/
- Anthropic Python SDK: https://docs.claude.com/en/api/client-sdks
- Slack Manifest 문법: https://api.slack.com/reference/manifests

---

## 11. 진행 상황 체크리스트

오늘 PoC 완료 기준:

- [ ] **Step 1**: Slack 앱 생성 + 토큰 3개 발급
- [ ] **Step 2**: 로컬 환경 셋업 + 파일 8개 생성 + 패키지 설치
- [ ] **Step 3**: `python app.py` 실행 → Slack에서 한국어 응답 확인
- [ ] **Step 4**: 검증 시나리오 4개 통과
- [ ] **마무리**: `.env`가 git에 들어가지 않았는지 확인
