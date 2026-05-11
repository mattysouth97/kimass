# 김비서 (Kimbiseo)

TheKIE 디지털플랫폼센터 사내 AI 어시스턴트 PoC — Slack + Anthropic Claude + Notion.

## 실행

```powershell
.\.venv\Scripts\Activate.ps1
python app.py
```

정지: `Ctrl+C`.

## 테스트

```powershell
pytest -v
```

## 폴더 구조

```
.
├── app.py                  Bolt 진입점 (Socket Mode)
├── listeners/assistant.py  Slack Assistant 핸들러
├── services/
│   ├── agent.py            Claude agentic loop (Notion 도구 호출)
│   └── notion.py           Notion SDK 래퍼
├── prompts/
│   ├── system_kr.py        한국어 시스템 프롬프트
│   └── tools.py            Notion tool JSON schema
└── tests/                  pytest 테스트
```

## 환경 변수

`.env.example`을 `.env`로 복사하고 실제 값을 채우세요. 5개 필요:
- `SLACK_BOT_TOKEN` (xoxb-)
- `SLACK_APP_TOKEN` (xapp-)
- `SLACK_SIGNING_SECRET`
- `ANTHROPIC_API_KEY`
- `NOTION_API_KEY`

## 보안

- `.env`는 절대 git에 commit하지 마세요 (`.gitignore`에 포함됨).
- 토큰은 채팅, 스크린샷, 코드 주석에 노출하지 마세요.
- 운영 환경 배포 전 Socket Mode → HTTP 모드 전환 검토.
