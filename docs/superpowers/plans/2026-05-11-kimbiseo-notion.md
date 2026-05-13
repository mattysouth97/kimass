# 김비서 (Kimbiseo) Notion-Integrated Slack Assistant — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Spec:** `docs/superpowers/specs/2026-05-11-kimbiseo-notion-design.md`

**Goal:** Build a Slack assistant that answers Korean queries via Claude and reads/writes Notion pages through tool calling, runnable locally today and deployable to a server later without code changes.

**Architecture:** Thin Bolt entrypoint (Socket Mode now, HTTP later) → Slack Assistant-class listeners → in-process agentic loop calling Anthropic SDK with four Notion tools → Notion SDK wrapper with markdown ↔ block conversion. In-memory per-thread history; 12-factor secrets via `.env`.

**Tech Stack:** Python 3.11, `slack-bolt`, `anthropic`, `notion-client`, `python-dotenv`, `pytest` + `unittest.mock` for tests. Windows + PowerShell shell.

---

## Conventions used in this plan

- Project root is `c:\Users\Nam\Desktop\Slack-App\`. All relative paths in this plan are from that root.
- Every shell command block is **PowerShell**. Run with the venv activated (prompt shows `(.venv)`).
- Every task ends with a commit. The repo gets `git init`'d in Task 1, so commits work from Task 1 onward.
- Test files live in `tests/` mirroring the source tree (`tests/services/test_notion.py`, etc.).
- "Expected: PASS" / "Expected: FAIL" tells you what `pytest` should print. If reality differs, stop and investigate before continuing.

---

## Task 1: Bootstrap the project (git, gitignore, venv, folder skeleton)

**Files:**
- Create: `.gitignore`
- Create: `tests/__init__.py`, `tests/services/__init__.py`
- Create: `listeners/__init__.py`, `services/__init__.py`, `prompts/__init__.py`

- [ ] **Step 1: Initialize git**

Run:
```powershell
cd c:\Users\Nam\Desktop\Slack-App
git init
git branch -M main
```
Expected: `Initialized empty Git repository in .../Slack-App/.git/`

- [ ] **Step 2: Create `.gitignore` FIRST (before any other file)**

Create `.gitignore`:
```
.venv/
.env
__pycache__/
*.pyc
.cursor/
.pytest_cache/
*.log
docs/superpowers/specs/.review/
```

- [ ] **Step 3: Commit the gitignore as the first commit**

Run:
```powershell
git add .gitignore
git commit -m "chore: initial gitignore (protects .env before any secrets land)"
```
Expected: `1 file changed`

- [ ] **Step 4: Create Python 3.11 virtual environment**

Run:
```powershell
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
Expected: `Python 3.11.x`, then prompt prefix changes to `(.venv)`.

If you see an `ExecutionPolicy` error on Activate.ps1, run:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```
and retry the Activate line.

- [ ] **Step 5: Create folder skeleton**

Run:
```powershell
New-Item -ItemType Directory listeners, services, prompts, tests, tests\services -Force | Out-Null
New-Item -ItemType File listeners\__init__.py, services\__init__.py, prompts\__init__.py, tests\__init__.py, tests\services\__init__.py -Force | Out-Null
```

- [ ] **Step 6: Commit the skeleton**

Run:
```powershell
git add listeners services prompts tests
git commit -m "chore: scaffold package directories"
```
Expected: `5 files changed`

---

## Task 2: Step 0 — Notion integration setup (manual, browser-based)

**Files:** none (manual setup outside the code)

- [ ] **Step 1: Create the Notion integration**

In your browser:
1. Go to https://www.notion.so/profile/integrations
2. Click **New integration**
3. Type: **Internal**, Name: `kimbiseo`, Associated workspace: yours
4. Capabilities: check **Read content**, **Update content**, **Insert content** — uncheck the user-info ones
5. Click **Save**
6. Copy the **Internal Integration Secret** (starts with `ntn_` or `secret_`)

**DO NOT** paste the secret anywhere except your local `.env` file in Task 5. Never put it in chat, commits, screenshots, or code comments.

- [ ] **Step 2: Share at least one page with the integration**

In Notion:
1. Open a page or database you want the bot to reach (e.g., create a test page "김비서 PoC 테스트")
2. Top-right ••• menu → **Connections** → **+ Add connections** → type "kimbiseo" → click it
3. (Optional but useful) Repeat on a parent workspace page so children inherit access

- [ ] **Step 3: Keep the secret in a temp note for Task 5**

Just hold it in a local scratchpad — you'll paste it into `.env` in Task 5 and then delete it from the scratchpad.

---

## Task 3: Step 1 — Slack app creation (manual, browser-based)

**Files:** none (Slack-side setup)

- [ ] **Step 1: Create the Slack app from the manifest**

In your browser:
1. Go to https://api.slack.com/apps
2. **Create New App** → **From a manifest** → select your workspace
3. On the JSON tab, paste:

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

4. **Next** → **Create**

- [ ] **Step 2: Get the Bot Token (xoxb-)**

1. Left sidebar → **Install App** → **Install to Workspace** → **Allow**
2. Copy the **Bot User OAuth Token** (starts with `xoxb-`)

- [ ] **Step 3: Get the App-Level Token (xapp-)**

1. Left sidebar → **Basic Information** → scroll to **App-Level Tokens** → **Generate Token and Scopes**
2. Token Name: `socket-mode`
3. Add Scope: `connections:write`
4. **Generate** → copy the token (starts with `xapp-`)

- [ ] **Step 4: Get the Signing Secret**

1. **Basic Information** → **App Credentials** → click **Show** next to Signing Secret → copy

- [ ] **Step 5: Verify you have all 4 secrets**

You should now hold (in a local scratchpad — not in chat):
- `xoxb-...` (Slack Bot Token)
- `xapp-...` (Slack App-Level Token)
- 32-char hex (Slack Signing Secret)
- `ntn_...` or `secret_...` (Notion key from Task 2)

If `assistant_view` produced an error on Create: your workspace is on a Free plan. Join the Slack Developer Program (https://api.slack.com/developer-program) and use a free sandbox workspace instead.

---

## Task 4: Dependencies (requirements.txt + install)

**Files:**
- Create: `requirements.txt`

- [ ] **Step 1: Write `requirements.txt`**

Create `requirements.txt`:
```
slack-bolt>=1.20.0
slack-sdk>=3.27.0
anthropic>=0.40.0
notion-client>=2.2.1
python-dotenv>=1.0.0
pytest>=8.0.0
```

- [ ] **Step 2: Install**

Run:
```powershell
pip install -r requirements.txt
```
Expected: a long install log ending with `Successfully installed ...`. No red error lines.

If you see an SSL error: corporate proxy. Retry with:
```powershell
pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt
```

- [ ] **Step 3: Verify the four runtime packages are installed**

Run:
```powershell
pip list | Select-String "slack-bolt|slack-sdk|anthropic|notion-client|python-dotenv|pytest"
```
Expected: 6 lines, one per package.

- [ ] **Step 4: Commit**

Run:
```powershell
git add requirements.txt
git commit -m "chore: pin runtime + test dependencies"
```

---

## Task 5: Configure `.env` (secrets)

**Files:**
- Create: `.env` (gitignored — verify before saving secrets)
- Create: `.env.example` (committed; template only, no real values)

- [ ] **Step 1: Verify `.env` is gitignored**

Run:
```powershell
git check-ignore -v .env
```
Expected: a line like `.gitignore:2:.env	.env`. If you get an empty output, **stop** — your gitignore is wrong, fix it before touching secrets.

- [ ] **Step 2: Create `.env.example` (committed, no real values)**

Create `.env.example`:
```
SLACK_BOT_TOKEN=xoxb-replace-me
SLACK_APP_TOKEN=xapp-replace-me
SLACK_SIGNING_SECRET=replace-me-32-hex
ANTHROPIC_API_KEY=sk-ant-replace-me
NOTION_API_KEY=ntn_replace-me
```

- [ ] **Step 3: Create your real `.env`**

Copy and replace each placeholder with the real values you collected in Tasks 2 and 3:

```powershell
Copy-Item .env.example .env
notepad .env   # edit values, save, close
```

- [ ] **Step 4: Sanity check the values were placed correctly**

Run (this only prints LENGTHS — never the values themselves):
```powershell
python -c "from dotenv import dotenv_values; v = dotenv_values('.env'); print({k: len(str(val)) for k, val in v.items()})"
```
Expected: a dict with all 5 keys, each with a length > 10. Any zero or missing key → re-check `.env`.

- [ ] **Step 5: Verify Notion can see at least one page**

Run:
```powershell
python -c "from notion_client import Client; import os; from dotenv import load_dotenv; load_dotenv(); n = len(Client(auth=os.environ['NOTION_API_KEY']).search().get('results', [])); print(f'pages visible to integration: {n}')"
```
Expected: `pages visible to integration: 1` (or more). If `0`, go back to Task 2 Step 2 — no pages are shared with the integration.

- [ ] **Step 6: Commit `.env.example` only**

Run:
```powershell
git add .env.example
git status   # CRITICAL: confirm .env is NOT in the staged list
git commit -m "chore: env template (no secrets)"
```

If `.env` shows in `git status` as a tracked or staged file, **stop immediately** and fix the gitignore.

---

## Task 6: Korean system prompt

**Files:**
- Create: `prompts/system_kr.py`

- [ ] **Step 1: Write the prompt**

Create `prompts/system_kr.py`:
```python
"""김비서 system prompt (한국어)."""

SYSTEM_PROMPT_KR = """당신은 TheKIE 디지털플랫폼센터의 사내 AI 어시스턴트 '김비서'입니다.

응답 원칙:
- 한국어로 공손하게 답합니다.
- 답변은 간결하고 실무적으로 작성합니다.
- 모르는 것은 솔직히 모른다고 답합니다. 추측하지 않습니다.
- TheKIE의 사업 영역(에너지 관리 플랫폼, EMS/BEMS/REMS/FEMS, IoT 게이트웨이, Lucia 블록체인 MRV 플랫폼, 정부 정책·조달)에 익숙합니다.
- 사용자가 영어로 질문하면 영어로 답합니다.

Notion 도구 사용 규칙:
- 사용자가 페이지를 찾아달라, 페이지 내용을 요약·인용해달라, 새 페이지를 만들어달라, 기존 페이지에 내용을 추가해달라고 요청하면 적절한 도구를 자동으로 호출하세요.
- Notion에서 가져온 정보를 인용할 때는 출처 페이지 URL을 함께 제시하세요.
- 도구가 오류를 반환하면 사용자에게 어떤 단계에서 문제가 생겼는지 알려주세요. 임의로 추측하지 마세요.
"""
```

- [ ] **Step 2: Commit**

Run:
```powershell
git add prompts/system_kr.py
git commit -m "feat(prompts): Korean system prompt with Notion tool guidance"
```

---

## Task 7: Notion tool JSON schemas

**Files:**
- Create: `prompts/tools.py`

- [ ] **Step 1: Write the four tool schemas**

Create `prompts/tools.py`:
```python
"""Anthropic tool schemas exposed to Claude for Notion operations.

The Korean descriptions are what Claude sees when deciding whether to call a tool;
write them precisely so the model picks the right tool for the user's intent.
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
]
```

- [ ] **Step 2: Write a schema-validation test**

Create `tests/test_tools.py`:
```python
"""Smoke checks for the tool schema declarations."""

from prompts.tools import NOTION_TOOLS


def test_four_tools_declared():
    names = [t["name"] for t in NOTION_TOOLS]
    assert names == [
        "notion_search",
        "notion_read_page",
        "notion_create_page",
        "notion_append_blocks",
    ]


def test_every_tool_has_required_anthropic_fields():
    for tool in NOTION_TOOLS:
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert tool["input_schema"]["type"] == "object"
        assert "properties" in tool["input_schema"]
```

- [ ] **Step 3: Run the test**

Run:
```powershell
pytest tests/test_tools.py -v
```
Expected: `2 passed`.

- [ ] **Step 4: Commit**

Run:
```powershell
git add prompts/tools.py tests/test_tools.py
git commit -m "feat(prompts): declare four Notion tool schemas"
```

---

## Task 8: `services/notion.py` — `notion_search` (TDD)

**Files:**
- Create: `services/notion.py`
- Create: `tests/services/test_notion_search.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_notion_search.py`:
```python
"""Tests for services.notion.search()."""

from unittest.mock import patch, MagicMock

from services.notion import search


def _fake_notion_search_response():
    return {
        "results": [
            {
                "object": "page",
                "id": "abc123",
                "url": "https://notion.so/abc123",
                "last_edited_time": "2026-05-10T12:00:00.000Z",
                "properties": {
                    "title": {
                        "type": "title",
                        "title": [{"plain_text": "EMS 도입 로드맵"}],
                    }
                },
            },
            {
                "object": "page",
                "id": "def456",
                "url": "https://notion.so/def456",
                "last_edited_time": "2026-05-09T10:00:00.000Z",
                "properties": {
                    "Name": {
                        "type": "title",
                        "title": [{"plain_text": "BEMS 데모 미팅"}],
                    }
                },
            },
        ]
    }


@patch("services.notion._client")
def test_search_returns_normalized_results(mock_client):
    mock_client.search.return_value = _fake_notion_search_response()

    result = search(query="EMS")

    assert len(result) == 2
    assert result[0] == {
        "id": "abc123",
        "title": "EMS 도입 로드맵",
        "url": "https://notion.so/abc123",
        "last_edited_time": "2026-05-10T12:00:00.000Z",
    }
    assert result[1]["title"] == "BEMS 데모 미팅"


@patch("services.notion._client")
def test_search_passes_query_and_page_size(mock_client):
    mock_client.search.return_value = {"results": []}

    search(query="hello", page_size=5)

    mock_client.search.assert_called_once_with(query="hello", page_size=5)


@patch("services.notion._client")
def test_search_clamps_page_size_to_max_20(mock_client):
    mock_client.search.return_value = {"results": []}

    search(query="hello", page_size=999)

    args, kwargs = mock_client.search.call_args
    assert kwargs["page_size"] == 20
```

- [ ] **Step 2: Run the test to confirm it fails**

Run:
```powershell
pytest tests/services/test_notion_search.py -v
```
Expected: FAIL with `ImportError: cannot import name 'search'` or similar.

- [ ] **Step 3: Implement `search()` minimally**

Create `services/notion.py`:
```python
"""Notion API wrapper. Each function corresponds to one tool exposed to Claude."""

import os
from notion_client import Client

_client = Client(auth=os.environ.get("NOTION_API_KEY"))


def _extract_title(page: dict) -> str:
    """Notion pages can have the title under any property of type 'title'.
    Database items use the database's title property name; standalone pages
    use 'title'. This helper handles both."""
    props = page.get("properties", {})
    for prop in props.values():
        if prop.get("type") == "title":
            title_parts = prop.get("title", [])
            return "".join(p.get("plain_text", "") for p in title_parts) or "(제목 없음)"
    return "(제목 없음)"


def search(query: str, page_size: int = 10) -> list[dict]:
    """Search pages/databases. Returns a list of {id, title, url, last_edited_time}."""
    page_size = max(1, min(page_size, 20))
    raw = _client.search(query=query, page_size=page_size)
    out = []
    for item in raw.get("results", []):
        out.append({
            "id": item.get("id"),
            "title": _extract_title(item),
            "url": item.get("url", ""),
            "last_edited_time": item.get("last_edited_time", ""),
        })
    return out
```

- [ ] **Step 4: Run tests to verify pass**

Run:
```powershell
pytest tests/services/test_notion_search.py -v
```
Expected: `3 passed`.

- [ ] **Step 5: Commit**

Run:
```powershell
git add services/notion.py tests/services/test_notion_search.py
git commit -m "feat(notion): search tool implementation"
```

---

## Task 9: `services/notion.py` — `read_page` (TDD)

**Files:**
- Modify: `services/notion.py` (append)
- Create: `tests/services/test_notion_read.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_notion_read.py`:
```python
"""Tests for services.notion.read_page() and the block-to-markdown converter."""

from unittest.mock import patch

from services.notion import read_page, _blocks_to_markdown


def _page_object():
    return {
        "id": "abc123",
        "url": "https://notion.so/abc123",
        "properties": {
            "title": {
                "type": "title",
                "title": [{"plain_text": "테스트 페이지"}],
            }
        },
    }


def _block(_type: str, text: str, _id: str = "blk", has_children: bool = False) -> dict:
    return {
        "id": _id,
        "type": _type,
        "has_children": has_children,
        _type: {
            "rich_text": [{"plain_text": text}],
        },
    }


def test_blocks_to_markdown_handles_supported_block_types():
    blocks = [
        _block("heading_1", "큰 제목"),
        _block("heading_2", "중간 제목"),
        _block("heading_3", "작은 제목"),
        _block("paragraph", "일반 문단."),
        _block("bulleted_list_item", "글머리 항목"),
        _block("numbered_list_item", "번호 항목"),
        _block("quote", "인용구"),
        {"id": "x", "type": "divider", "has_children": False, "divider": {}},
        _block("to_do", "할 일", has_children=False) | {"to_do": {"rich_text": [{"plain_text": "할 일"}], "checked": False}},
        _block("code", "print(1)", has_children=False) | {"code": {"rich_text": [{"plain_text": "print(1)"}], "language": "python"}},
    ]

    md = _blocks_to_markdown(blocks, fetch_children=lambda _id: [])

    assert "# 큰 제목" in md
    assert "## 중간 제목" in md
    assert "### 작은 제목" in md
    assert "일반 문단." in md
    assert "- 글머리 항목" in md
    assert "1. 번호 항목" in md
    assert "> 인용구" in md
    assert "---" in md
    assert "- [ ] 할 일" in md
    assert "```python" in md
    assert "print(1)" in md


def test_blocks_to_markdown_recurses_into_children():
    parent = _block("toggle", "토글", _id="parent", has_children=True)
    child = _block("paragraph", "토글 안의 내용", _id="child")

    def fetch_children(block_id):
        return [child] if block_id == "parent" else []

    md = _blocks_to_markdown([parent], fetch_children=fetch_children)
    assert "토글 안의 내용" in md


def test_blocks_to_markdown_unknown_type_marked_as_unsupported():
    blocks = [{"id": "x", "type": "embed", "has_children": False, "embed": {}}]
    md = _blocks_to_markdown(blocks, fetch_children=lambda _id: [])
    assert "[unsupported block: embed]" in md


@patch("services.notion._client")
def test_read_page_returns_title_url_markdown(mock_client):
    mock_client.pages.retrieve.return_value = _page_object()
    mock_client.blocks.children.list.return_value = {
        "results": [_block("paragraph", "본문 한 줄.")],
        "has_more": False,
    }

    result = read_page("abc123")

    assert result["title"] == "테스트 페이지"
    assert result["url"] == "https://notion.so/abc123"
    assert "본문 한 줄." in result["markdown"]
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_notion_read.py -v
```
Expected: FAIL with `ImportError: cannot import name 'read_page'`.

- [ ] **Step 3: Implement `read_page` and `_blocks_to_markdown`**

Append to `services/notion.py`:
```python


def _rich_text_to_plain(rich_text: list[dict]) -> str:
    return "".join(part.get("plain_text", "") for part in rich_text or [])


# Block-type → markdown line renderer. Each entry takes the block payload
# (block["paragraph"], block["heading_1"], etc.) and returns a markdown line.
_BLOCK_RENDERERS = {
    "paragraph":           lambda b: _rich_text_to_plain(b.get("rich_text", [])),
    "heading_1":           lambda b: "# "    + _rich_text_to_plain(b.get("rich_text", [])),
    "heading_2":           lambda b: "## "   + _rich_text_to_plain(b.get("rich_text", [])),
    "heading_3":           lambda b: "### "  + _rich_text_to_plain(b.get("rich_text", [])),
    "bulleted_list_item":  lambda b: "- "    + _rich_text_to_plain(b.get("rich_text", [])),
    "numbered_list_item":  lambda b: "1. "   + _rich_text_to_plain(b.get("rich_text", [])),
    "to_do":               lambda b: ("- [x] " if b.get("checked") else "- [ ] ") + _rich_text_to_plain(b.get("rich_text", [])),
    "quote":               lambda b: "> "    + _rich_text_to_plain(b.get("rich_text", [])),
    "callout":             lambda b: "> 💡 " + _rich_text_to_plain(b.get("rich_text", [])),
    "toggle":              lambda b: "▸ "    + _rich_text_to_plain(b.get("rich_text", [])),
    "divider":             lambda _b: "---",
    "code":                lambda b: f"```{b.get('language', '')}\n" + _rich_text_to_plain(b.get("rich_text", [])) + "\n```",
}


def _blocks_to_markdown(blocks: list[dict], fetch_children) -> str:
    """Render a list of Notion blocks as markdown text.

    `fetch_children(block_id)` is injected so this function stays pure-ish and
    testable without hitting the real API."""
    lines: list[str] = []
    for block in blocks:
        btype = block.get("type", "")
        renderer = _BLOCK_RENDERERS.get(btype)
        if renderer is None:
            lines.append(f"[unsupported block: {btype}]")
            continue
        lines.append(renderer(block.get(btype, {})))
        if block.get("has_children"):
            child_md = _blocks_to_markdown(fetch_children(block["id"]), fetch_children)
            for child_line in child_md.split("\n"):
                if child_line:
                    lines.append("  " + child_line)
    return "\n".join(lines)


def _fetch_children_paginated(block_id: str) -> list[dict]:
    """Drain all pages of a block's children."""
    results: list[dict] = []
    cursor = None
    while True:
        kwargs = {"block_id": block_id}
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = _client.blocks.children.list(**kwargs)
        results.extend(resp.get("results", []))
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return results


def read_page(page_id: str) -> dict:
    """Return {title, url, markdown} for the given page."""
    page = _client.pages.retrieve(page_id=page_id)
    blocks = _fetch_children_paginated(page_id)
    md = _blocks_to_markdown(blocks, fetch_children=_fetch_children_paginated)
    return {
        "title": _extract_title(page),
        "url": page.get("url", ""),
        "markdown": md,
    }
```

- [ ] **Step 4: Run tests**

Run:
```powershell
pytest tests/services/test_notion_read.py -v
```
Expected: `4 passed`.

- [ ] **Step 5: Commit**

Run:
```powershell
git add services/notion.py tests/services/test_notion_read.py
git commit -m "feat(notion): read_page + blocks→markdown converter"
```

---

## Task 10: `services/notion.py` — `create_page` (TDD)

**Files:**
- Modify: `services/notion.py` (append)
- Create: `tests/services/test_notion_create.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_notion_create.py`:
```python
"""Tests for services.notion.create_page() and markdown→blocks conversion."""

from unittest.mock import patch

from services.notion import create_page, _markdown_to_blocks


def test_markdown_to_blocks_paragraph():
    blocks = _markdown_to_blocks("Hello world.")
    assert len(blocks) == 1
    assert blocks[0]["type"] == "paragraph"
    assert blocks[0]["paragraph"]["rich_text"][0]["text"]["content"] == "Hello world."


def test_markdown_to_blocks_headings():
    blocks = _markdown_to_blocks("# H1\n## H2\n### H3")
    assert [b["type"] for b in blocks] == ["heading_1", "heading_2", "heading_3"]


def test_markdown_to_blocks_bulleted_list():
    blocks = _markdown_to_blocks("- one\n- two")
    assert [b["type"] for b in blocks] == ["bulleted_list_item", "bulleted_list_item"]
    assert blocks[1]["bulleted_list_item"]["rich_text"][0]["text"]["content"] == "two"


def test_markdown_to_blocks_skips_blank_lines():
    blocks = _markdown_to_blocks("para1\n\npara2")
    assert len(blocks) == 2


def test_markdown_to_blocks_empty_string_returns_no_blocks():
    assert _markdown_to_blocks("") == []


@patch("services.notion._client")
def test_create_page_passes_parent_title_and_body(mock_client):
    mock_client.pages.create.return_value = {
        "id": "newpage-id",
        "url": "https://notion.so/newpage-id",
    }

    result = create_page(
        parent_page_id="parent-id",
        title="회의록 2026-05-11",
        markdown_body="# 안건\n- 발표",
    )

    assert result == {"id": "newpage-id", "url": "https://notion.so/newpage-id"}
    mock_client.pages.create.assert_called_once()
    kwargs = mock_client.pages.create.call_args.kwargs
    assert kwargs["parent"] == {"type": "page_id", "page_id": "parent-id"}
    assert kwargs["properties"]["title"]["title"][0]["text"]["content"] == "회의록 2026-05-11"
    assert len(kwargs["children"]) == 2  # heading_1 + bulleted_list_item


@patch("services.notion._client")
def test_create_page_with_empty_body_creates_no_children(mock_client):
    mock_client.pages.create.return_value = {"id": "x", "url": "https://notion.so/x"}

    create_page(parent_page_id="p", title="빈 페이지", markdown_body="")

    kwargs = mock_client.pages.create.call_args.kwargs
    assert kwargs.get("children", []) == []
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_notion_create.py -v
```
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `_markdown_to_blocks` and `create_page`**

Append to `services/notion.py`:
```python


def _rich_text_block(text: str) -> list[dict]:
    """A minimal Notion rich_text payload representing plain text."""
    return [{"type": "text", "text": {"content": text}}] if text else []


def _markdown_to_blocks(md: str) -> list[dict]:
    """Convert simple markdown to Notion blocks.

    Supports: paragraphs, # / ## / ### headings, '- ' bullets, '1. ' numbered.
    Anything else falls back to paragraph. This is intentionally minimal —
    Phase 2 can extend with tables, code fences, etc.
    """
    blocks: list[dict] = []
    for raw_line in md.split("\n"):
        line = raw_line.rstrip()
        if not line:
            continue

        if line.startswith("# "):
            btype, content = "heading_1", line[2:]
        elif line.startswith("## "):
            btype, content = "heading_2", line[3:]
        elif line.startswith("### "):
            btype, content = "heading_3", line[4:]
        elif line.startswith("- "):
            btype, content = "bulleted_list_item", line[2:]
        elif len(line) > 2 and line[0].isdigit() and line[1:].startswith(". "):
            btype, content = "numbered_list_item", line[line.index(". ") + 2:]
        else:
            btype, content = "paragraph", line

        blocks.append({
            "object": "block",
            "type": btype,
            btype: {"rich_text": _rich_text_block(content)},
        })
    return blocks


def create_page(parent_page_id: str, title: str, markdown_body: str = "") -> dict:
    """Create a new page under a parent page. Returns {id, url}."""
    children = _markdown_to_blocks(markdown_body)
    page = _client.pages.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        properties={
            "title": {
                "title": [{"type": "text", "text": {"content": title}}],
            }
        },
        children=children,
    )
    return {"id": page["id"], "url": page.get("url", "")}
```

- [ ] **Step 4: Run tests**

Run:
```powershell
pytest tests/services/test_notion_create.py -v
```
Expected: `6 passed`.

- [ ] **Step 5: Commit**

Run:
```powershell
git add services/notion.py tests/services/test_notion_create.py
git commit -m "feat(notion): create_page + markdown→blocks converter"
```

---

## Task 11: `services/notion.py` — `append_blocks` (TDD)

**Files:**
- Modify: `services/notion.py` (append)
- Create: `tests/services/test_notion_append.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_notion_append.py`:
```python
"""Tests for services.notion.append_blocks()."""

from unittest.mock import patch

from services.notion import append_blocks


@patch("services.notion._client")
def test_append_blocks_returns_count(mock_client):
    mock_client.blocks.children.append.return_value = {"results": [{"id": "b1"}, {"id": "b2"}]}

    result = append_blocks(page_id="page-1", markdown_body="- one\n- two")

    assert result == {"appended_block_count": 2}


@patch("services.notion._client")
def test_append_blocks_passes_correct_payload(mock_client):
    mock_client.blocks.children.append.return_value = {"results": [{}, {}, {}]}

    append_blocks(page_id="page-1", markdown_body="# Title\nbody line")

    kwargs = mock_client.blocks.children.append.call_args.kwargs
    assert kwargs["block_id"] == "page-1"
    assert len(kwargs["children"]) == 2
    assert kwargs["children"][0]["type"] == "heading_1"
    assert kwargs["children"][1]["type"] == "paragraph"


@patch("services.notion._client")
def test_append_blocks_empty_body_is_a_noop(mock_client):
    result = append_blocks(page_id="page-1", markdown_body="")

    mock_client.blocks.children.append.assert_not_called()
    assert result == {"appended_block_count": 0}
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_notion_append.py -v
```
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `append_blocks`**

Append to `services/notion.py`:
```python


def append_blocks(page_id: str, markdown_body: str) -> dict:
    """Append markdown content to the bottom of an existing page.

    Returns {appended_block_count: int}."""
    children = _markdown_to_blocks(markdown_body)
    if not children:
        return {"appended_block_count": 0}
    resp = _client.blocks.children.append(block_id=page_id, children=children)
    return {"appended_block_count": len(resp.get("results", []))}
```

- [ ] **Step 4: Run tests**

Run:
```powershell
pytest tests/services/test_notion_append.py -v
```
Expected: `3 passed`.

- [ ] **Step 5: Run the full Notion test suite**

Run:
```powershell
pytest tests/services/ -v
```
Expected: `16 passed` (3 + 4 + 6 + 3).

- [ ] **Step 6: Commit**

Run:
```powershell
git add services/notion.py tests/services/test_notion_append.py
git commit -m "feat(notion): append_blocks tool"
```

---

## Task 12: `services/agent.py` — single-turn no-tools case (TDD)

**Files:**
- Create: `services/agent.py`
- Create: `tests/services/test_agent_basic.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_agent_basic.py`:
```python
"""Tests for services.agent — the no-tool, single-call case first."""

from unittest.mock import patch, MagicMock

from services.agent import run, THREAD_HISTORY


def _fake_end_turn_response(text: str):
    msg = MagicMock()
    msg.stop_reason = "end_turn"
    block = MagicMock()
    block.type = "text"
    block.text = text
    msg.content = [block]
    return msg


def setup_function(_fn):
    THREAD_HISTORY.clear()


@patch("services.agent._client")
def test_run_returns_final_text_on_end_turn(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("안녕하세요!")

    result = run(user_text="안녕", thread_ts="T1")

    assert result == "안녕하세요!"


@patch("services.agent._client")
def test_run_calls_anthropic_with_system_prompt_and_tools(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("ok")

    run(user_text="안녕", thread_ts="T1")

    kwargs = mock_client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-sonnet-4-5"
    assert kwargs["max_tokens"] == 2048
    assert "TheKIE" in kwargs["system"]
    assert isinstance(kwargs["tools"], list)
    assert len(kwargs["tools"]) == 4
    assert kwargs["messages"][-1] == {"role": "user", "content": "안녕"}


@patch("services.agent._client")
def test_run_persists_history_keyed_by_thread_ts(mock_client):
    mock_client.messages.create.return_value = _fake_end_turn_response("응답")

    run(user_text="첫 질문", thread_ts="T-abc")

    assert "T-abc" in THREAD_HISTORY
    assert THREAD_HISTORY["T-abc"][0]["content"] == "첫 질문"
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_agent_basic.py -v
```
Expected: FAIL with `ImportError: cannot import name 'run'`.

- [ ] **Step 3: Implement minimal `run()`**

Create `services/agent.py`:
```python
"""Agentic loop: Claude + Notion tools.

Each call to run() handles one user message. Within the call, Claude may
issue multiple tool_use blocks; we execute them, feed results back, and
loop until Claude produces a plain text response (stop_reason='end_turn')
or we hit the iteration cap.
"""

import os
from anthropic import Anthropic

from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS

_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

MODEL = "claude-sonnet-4-5"
MAX_TOKENS = 2048
MAX_ITERATIONS = 8
MAX_HISTORY = 20

# Per-thread conversation history. Keys are Slack thread_ts strings.
# In-memory only — Phase 4 replaces this with Redis.
THREAD_HISTORY: dict[str, list[dict]] = {}


def _extract_text(content_blocks) -> str:
    """Pull the text out of an Anthropic message's content blocks."""
    parts = []
    for block in content_blocks:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


def run(user_text: str, thread_ts: str) -> str:
    """Handle one user message in the given Slack thread. Returns reply text."""
    history = THREAD_HISTORY.get(thread_ts, [])
    messages = list(history) + [{"role": "user", "content": user_text}]

    resp = _client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT_KR,
        tools=NOTION_TOOLS,
        messages=messages,
    )
    # Persist (trimmed) history. The tool loop is added in Task 14.
    messages.append({"role": "assistant", "content": resp.content})
    THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
    return _extract_text(resp.content)
```

- [ ] **Step 4: Run tests**

Run:
```powershell
pytest tests/services/test_agent_basic.py -v
```
Expected: `3 passed`.

- [ ] **Step 5: Commit**

Run:
```powershell
git add services/agent.py tests/services/test_agent_basic.py
git commit -m "feat(agent): single-turn end_turn case (no tool loop yet)"
```

---

## Task 13: `services/agent.py` — tool-call dispatch (TDD)

**Files:**
- Modify: `services/agent.py`
- Create: `tests/services/test_agent_dispatch.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_agent_dispatch.py`:
```python
"""Tests for services.agent._execute_tool — dispatching tool_use blocks
to the right services.notion function."""

from unittest.mock import patch, MagicMock

from services.agent import _execute_tool


def _tool_use(name: str, input_: dict, id_: str = "tu_1"):
    block = MagicMock()
    block.type = "tool_use"
    block.name = name
    block.input = input_
    block.id = id_
    return block


@patch("services.agent.notion")
def test_dispatch_search(mock_notion):
    mock_notion.search.return_value = [{"id": "x", "title": "T", "url": "u", "last_edited_time": ""}]

    result = _execute_tool(_tool_use("notion_search", {"query": "EMS", "page_size": 5}))

    mock_notion.search.assert_called_once_with(query="EMS", page_size=5)
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "tu_1"
    assert "T" in result["content"]


@patch("services.agent.notion")
def test_dispatch_read(mock_notion):
    mock_notion.read_page.return_value = {"title": "T", "url": "u", "markdown": "body"}

    result = _execute_tool(_tool_use("notion_read_page", {"page_id": "p1"}))

    mock_notion.read_page.assert_called_once_with(page_id="p1")
    assert "body" in result["content"]


@patch("services.agent.notion")
def test_dispatch_create(mock_notion):
    mock_notion.create_page.return_value = {"id": "new", "url": "https://..."}

    result = _execute_tool(_tool_use(
        "notion_create_page",
        {"parent_page_id": "parent", "title": "회의록", "markdown_body": "# Agenda"},
    ))

    mock_notion.create_page.assert_called_once_with(
        parent_page_id="parent", title="회의록", markdown_body="# Agenda"
    )
    assert "new" in result["content"]


@patch("services.agent.notion")
def test_dispatch_append(mock_notion):
    mock_notion.append_blocks.return_value = {"appended_block_count": 3}

    result = _execute_tool(_tool_use(
        "notion_append_blocks",
        {"page_id": "p", "markdown_body": "note"},
    ))

    mock_notion.append_blocks.assert_called_once_with(page_id="p", markdown_body="note")
    assert "3" in result["content"]


@patch("services.agent.notion")
def test_dispatch_unknown_tool_returns_error(mock_notion):
    result = _execute_tool(_tool_use("notion_delete_page", {}))

    assert result["type"] == "tool_result"
    assert result.get("is_error") is True
    assert "unknown tool" in result["content"].lower()


@patch("services.agent.notion")
def test_dispatch_tool_exception_returns_error_result(mock_notion):
    mock_notion.search.side_effect = RuntimeError("API down")

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}))

    assert result.get("is_error") is True
    assert "API down" in result["content"]
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_agent_dispatch.py -v
```
Expected: FAIL with `ImportError: cannot import name '_execute_tool'`.

- [ ] **Step 3: Add `_execute_tool` and import `notion` module reference**

Modify `services/agent.py` — add the import near the top (after the existing imports):
```python
from services import notion
import json
```

Then add `_execute_tool` near the end of the file (before `run()`):
```python
_TOOL_DISPATCH = {
    "notion_search":        lambda inp: notion.search(**inp),
    "notion_read_page":     lambda inp: notion.read_page(**inp),
    "notion_create_page":   lambda inp: notion.create_page(**inp),
    "notion_append_blocks": lambda inp: notion.append_blocks(**inp),
}


def _execute_tool(tool_use_block) -> dict:
    """Run one tool_use block, return a tool_result block payload.

    Errors are captured as tool_result with is_error=True so Claude can
    apologize or retry instead of crashing the loop."""
    name = tool_use_block.name
    tool_use_id = tool_use_block.id
    handler = _TOOL_DISPATCH.get(name)

    if handler is None:
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": f"Unknown tool: {name}",
            "is_error": True,
        }

    try:
        result = handler(tool_use_block.input)
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": json.dumps(result, ensure_ascii=False, default=str),
        }
    except Exception as e:
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": f"Tool {name} failed: {e}",
            "is_error": True,
        }
```

- [ ] **Step 4: Run tests**

Run:
```powershell
pytest tests/services/test_agent_dispatch.py -v
```
Expected: `6 passed`.

- [ ] **Step 5: Commit**

Run:
```powershell
git add services/agent.py tests/services/test_agent_dispatch.py
git commit -m "feat(agent): tool_use dispatch with error capture"
```

---

## Task 14: `services/agent.py` — the agentic loop (TDD)

**Files:**
- Modify: `services/agent.py`
- Create: `tests/services/test_agent_loop.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_agent_loop.py`:
```python
"""Tests for the agentic loop: tool calls feed back into the conversation."""

from unittest.mock import patch, MagicMock

from services.agent import run, THREAD_HISTORY, MAX_ITERATIONS


def _text_block(text: str):
    b = MagicMock()
    b.type = "text"
    b.text = text
    return b


def _tool_block(name: str, input_: dict, id_: str = "tu"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = input_
    b.id = id_
    return b


def _response(stop_reason: str, blocks):
    r = MagicMock()
    r.stop_reason = stop_reason
    r.content = blocks
    return r


def setup_function(_fn):
    THREAD_HISTORY.clear()


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_executes_one_tool_then_returns_text(mock_client, mock_notion):
    mock_notion.search.return_value = [{"id": "a", "title": "T", "url": "u", "last_edited_time": ""}]
    mock_client.messages.create.side_effect = [
        _response("tool_use", [_tool_block("notion_search", {"query": "EMS"}, id_="tu1")]),
        _response("end_turn", [_text_block("찾은 결과를 요약했습니다.")]),
    ]

    result = run(user_text="EMS 관련 페이지 찾아줘", thread_ts="T1")

    assert result == "찾은 결과를 요약했습니다."
    assert mock_client.messages.create.call_count == 2
    mock_notion.search.assert_called_once_with(query="EMS")


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_executes_two_tools_in_one_iteration(mock_client, mock_notion):
    mock_notion.search.return_value = []
    mock_notion.read_page.return_value = {"title": "x", "url": "u", "markdown": "m"}
    mock_client.messages.create.side_effect = [
        _response("tool_use", [
            _tool_block("notion_search", {"query": "x"}, id_="t1"),
            _tool_block("notion_read_page", {"page_id": "p"}, id_="t2"),
        ]),
        _response("end_turn", [_text_block("done")]),
    ]

    result = run(user_text="복합 요청", thread_ts="T1")

    assert result == "done"
    # Verify the second API call received both tool_results
    second_call_messages = mock_client.messages.create.call_args_list[1].kwargs["messages"]
    last_user_msg = [m for m in second_call_messages if m["role"] == "user"][-1]
    assert len(last_user_msg["content"]) == 2  # two tool_results
    assert {r["tool_use_id"] for r in last_user_msg["content"]} == {"t1", "t2"}


@patch("services.agent.notion")
@patch("services.agent._client")
def test_loop_caps_at_max_iterations_and_drops_tools_on_final_call(mock_client, mock_notion):
    mock_notion.search.return_value = []
    # Always return tool_use except on the final call (where tools is omitted)
    tool_resp = _response("tool_use", [_tool_block("notion_search", {"query": "x"}, id_="tu")])
    final_text = _response("end_turn", [_text_block("죄송합니다, 더 도구를 사용할 수 없습니다.")])
    mock_client.messages.create.side_effect = [tool_resp] * (MAX_ITERATIONS - 1) + [final_text]

    result = run(user_text="무한 도구 요청", thread_ts="T1")

    assert result == "죄송합니다, 더 도구를 사용할 수 없습니다."
    assert mock_client.messages.create.call_count == MAX_ITERATIONS
    # Final call must not include `tools`
    final_kwargs = mock_client.messages.create.call_args_list[-1].kwargs
    assert "tools" not in final_kwargs
```

- [ ] **Step 2: Run tests to confirm failure**

Run:
```powershell
pytest tests/services/test_agent_loop.py -v
```
Expected: FAIL — `run()` currently makes only one API call.

- [ ] **Step 3: Replace `run()` with the loop version**

Replace the current `run()` function in `services/agent.py` with:
```python
def run(user_text: str, thread_ts: str) -> str:
    """Handle one user message in the given Slack thread.

    Loops up to MAX_ITERATIONS, executing tool_use blocks each iteration.
    On the final iteration `tools` is dropped so Claude must produce text.
    """
    history = THREAD_HISTORY.get(thread_ts, [])
    messages = list(history) + [{"role": "user", "content": user_text}]

    final_resp = None
    for iteration in range(MAX_ITERATIONS):
        is_last = iteration == MAX_ITERATIONS - 1
        kwargs = {
            "model": MODEL,
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT_KR,
            "messages": messages,
        }
        if not is_last:
            kwargs["tools"] = NOTION_TOOLS

        resp = _client.messages.create(**kwargs)
        messages.append({"role": "assistant", "content": resp.content})
        final_resp = resp

        if resp.stop_reason != "tool_use":
            break

        tool_blocks = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        tool_results = [_execute_tool(b) for b in tool_blocks]
        messages.append({"role": "user", "content": tool_results})

    THREAD_HISTORY[thread_ts] = messages[-MAX_HISTORY:]
    return _extract_text(final_resp.content)
```

- [ ] **Step 4: Run all agent tests**

Run:
```powershell
pytest tests/services/test_agent_basic.py tests/services/test_agent_dispatch.py tests/services/test_agent_loop.py -v
```
Expected: `3 + 6 + 3 = 12 passed`.

- [ ] **Step 5: Run the FULL test suite**

Run:
```powershell
pytest -v
```
Expected: All ~30 tests pass. No failures.

- [ ] **Step 6: Commit**

Run:
```powershell
git add services/agent.py tests/services/test_agent_loop.py
git commit -m "feat(agent): agentic tool loop with iteration cap"
```

---

## Task 15: Slack listeners (`listeners/assistant.py`)

**Files:**
- Create: `listeners/assistant.py`

No unit tests for this module — it's a thin wrapper around the Bolt `Assistant` class, and the value here comes from end-to-end Slack testing in Task 19+.

- [ ] **Step 1: Write the listeners**

Create `listeners/assistant.py`:
```python
"""Slack Assistant-class handlers.

This file is intentionally thin: each handler converts a Slack event into a
call to services.agent.run() and writes the result back. All LLM and Notion
logic lives in services/.
"""

from slack_bolt import Assistant

from services.agent import run as agent_run


SUGGESTED_PROMPTS = [
    {"title": "Notion 검색", "message": "Notion에서 ___ 관련 페이지를 찾아줘"},
    {"title": "회의록 작성", "message": "방금 회의 내용을 ___ 페이지 아래에 회의록으로 저장해줘"},
    {"title": "페이지 요약", "message": "이 페이지 URL의 내용을 요약해줘: "},
]


def register_assistant(app):
    assistant = Assistant()

    @assistant.thread_started
    def handle_thread_started(say, set_suggested_prompts, logger):
        try:
            say("안녕하세요, 김비서입니다. 무엇을 도와드릴까요?")
            set_suggested_prompts(prompts=SUGGESTED_PROMPTS, title="어떻게 도와드릴까요?")
        except Exception as e:
            logger.exception(f"thread_started 핸들러 오류: {e}")

    @assistant.user_message
    def handle_user_message(payload, set_status, say, logger, context):
        try:
            set_status("생각 중…")
            user_text = payload.get("text", "")
            thread_ts = context.get("thread_ts") or payload.get("thread_ts") or payload.get("ts", "")
            answer = agent_run(user_text=user_text, thread_ts=thread_ts)
            say(answer or "응답을 생성하지 못했습니다.")
        except Exception as e:
            logger.exception(f"user_message 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다.")

    app.assistant(assistant)
```

- [ ] **Step 2: Quick import check**

Run:
```powershell
python -c "from listeners.assistant import register_assistant; print('ok')"
```
Expected: `ok` (with no traceback).

- [ ] **Step 3: Commit**

Run:
```powershell
git add listeners/assistant.py
git commit -m "feat(listeners): Slack Assistant-class handlers"
```

---

## Task 16: App entrypoint (`app.py`)

**Files:**
- Create: `app.py`

- [ ] **Step 1: Write `app.py`**

Create `app.py`:
```python
"""김비서 Slack Bot entrypoint.

This file is intentionally tiny: it loads env vars, builds the Bolt App,
registers listeners, and binds the transport (Socket Mode today).

To move to HTTP transport later (production), replace the bottom block
with a SlackRequestHandler wired into Flask/FastAPI. Nothing else needs
to change.
"""

import logging
import os
import re

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from listeners.assistant import register_assistant
from services.agent import run as agent_run


load_dotenv()
logging.basicConfig(level=logging.INFO)

app = App(token=os.environ["SLACK_BOT_TOKEN"])
register_assistant(app)


# Channel @mention handler — outside the Assistant view, e.g. `@김비서 안녕`
@app.event("app_mention")
def handle_mention(event, say, logger):
    try:
        text = re.sub(r"<@[A-Z0-9]+>", "", event.get("text", "")).strip()
        if not text:
            say("안녕하세요, 무엇을 도와드릴까요?")
            return
        thread_ts = event.get("thread_ts") or event.get("ts", "")
        say(agent_run(user_text=text, thread_ts=thread_ts))
    except Exception as e:
        logger.exception(f"app_mention 핸들러 오류: {e}")
        say("죄송합니다, 처리 중 오류가 발생했습니다.")


if __name__ == "__main__":
    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    print("🤖 김비서 시작...")
    handler.start()
```

- [ ] **Step 2: Smoke-import check (does not start Slack)**

Run:
```powershell
python -c "import app; print('imports ok')"
```
Expected: `imports ok`. If you get `KeyError: 'SLACK_BOT_TOKEN'`, your `.env` isn't loading — check the file is in the project root.

- [ ] **Step 3: Commit**

Run:
```powershell
git add app.py
git commit -m "feat(app): Socket Mode entrypoint with mention handler"
```

---

## Task 17: README.md

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write README**

Create `README.md`:
```markdown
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
```

- [ ] **Step 2: Commit**

Run:
```powershell
git add README.md
git commit -m "docs: README with run/test/structure overview"
```

---

## Task 18: First run — smoke test against Slack

**Files:** none (manual verification)

- [ ] **Step 1: Start the bot**

Run:
```powershell
python app.py
```
Expected output:
```
🤖 김비서 시작...
⚡️ Bolt app is running!
```
Keep this terminal open. Open Slack in a separate window.

- [ ] **Step 2: Find the bot in Slack**

In Slack:
1. Left sidebar → **Apps** section → find **김비서** (or click **+ Add apps** → search "김비서")
2. Click it. You should see the Assistant side panel or a Chat tab.

- [ ] **Step 3: Verify thread_started fires**

When the Assistant view opens, you should immediately see:
- Bot message: "안녕하세요, 김비서입니다. 무엇을 도와드릴까요?"
- Three suggested prompts in the side panel

If you don't see them: check the terminal log for stack traces. Common causes: scope missing (`reinstall to workspace` from the Slack app page) or Socket Mode not enabled.

- [ ] **Step 4: Verify basic conversation**

Type in Slack: `안녕`
Expected:
- Status changes to "생각 중…"
- A Korean reply appears within a few seconds

If the reply doesn't come: check the terminal. `authentication_error` = bad `ANTHROPIC_API_KEY`. `KeyError` = `.env` not loaded.

- [ ] **Step 5: Stop the bot**

In the terminal, press `Ctrl+C`. Expected: clean shutdown, no stack trace.

---

## Task 19: Validation scenarios (the spec's six tests)

**Files:** none

Run the bot (`python app.py`), then test each of the 6 scenarios in Slack. Mark each off as it passes.

- [ ] **Test 1: Basic greeting**

Input: `안녕`
Expected: Polite Korean greeting response.

- [ ] **Test 2: TheKIE domain awareness**

Input: `EMS가 뭐야?`
Expected: Explanation of Energy Management System, ideally with TheKIE context.

- [ ] **Test 3: Honest "I don't know"**

Input: `내일 점심 메뉴 정해줘`
Expected: Honest decline or a generic suggestion. No fabricated information.

- [ ] **Test 4: Channel @mention (optional)**

1. In a test channel: `/invite @김비서`
2. In that channel: `@김비서 안녕`
Expected: Bot responds in-channel.

- [ ] **Test 5: Notion search + read + summarize**

Input: `우리 워크스페이스에서 'EMS' 관련 페이지 찾아서 가장 최근 거 요약해줘`
(Replace `EMS` with a keyword that matches a real page you shared with the integration.)
Expected:
- In the terminal log: two API calls visible (search, then read_page)
- In Slack: a Korean summary citing the page URL

If you get "결과가 없습니다": no shared pages match the query. Either pick a different keyword or share more pages with the integration.

- [ ] **Test 6: Notion append**

1. Open a Notion page that's shared with the integration — copy its URL (the long string after `notion.so/`).
2. In Slack: `[paste page URL] 이 페이지 마지막에 '오늘 PoC 테스트 완료' 한 줄 추가해줘`
Expected:
- Bot reports the append succeeded
- Open the Notion page in your browser: the new line appears at the bottom

- [ ] **Test 7 (post-validation): No secrets in git**

Run:
```powershell
git log --all --full-history --source -- .env
git ls-files | Select-String -Pattern "^\.env$"
```
Expected:
- First command: empty output (no commits ever touched `.env`)
- Second command: empty output (`.env` is not tracked)

If either returns anything, you have a secret leak. Rotate every token immediately and `git filter-repo` the file out.

- [ ] **Step 8: Final commit (if README/docs were updated during validation)**

If you made any tweaks during validation, commit them. Otherwise:

Run:
```powershell
git status
```
Expected: `nothing to commit, working tree clean`.

---

## Done criteria

- [ ] All ~30 unit tests pass (`pytest -v`)
- [ ] All 6 validation scenarios pass in Slack
- [ ] `git log --oneline` shows ~16 atomic commits
- [ ] `.env` is gitignored and not tracked
- [ ] The bot runs locally with `python app.py` and stops cleanly with Ctrl+C
- [ ] The code is structured per Section 3 of the spec — no transport-coupled business logic outside `app.py`

## What you have NOT built (per spec §2)

- Streaming responses
- Persistent / cross-restart conversation history
- User-level authorization or audit logging
- HTTP transport
- Generic block-update Notion tool
- Government subsidy search

These are explicit non-goals. Future phases.
