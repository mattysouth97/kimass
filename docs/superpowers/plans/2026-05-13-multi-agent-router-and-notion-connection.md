# Multi-Agent Router + Notion Connection — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor kimbiseo from a single-agent bot into a two-agent router (Planning agent + Design agent) selected per-turn by a keyword classifier, and close the one remaining Notion CRUD gap (`notion_archive_page` for 데이터 삭제).

**Architecture:** The existing `services/agent.py::run()` loop becomes router-aware. A new `services/agent_router.py` exposes `classify(user_text) -> 'planning' | 'design'` using a Korean+English keyword heuristic. Two agent profiles live under `prompts/agents/` — Planning wraps the existing SYSTEM_PROMPT_KR + NOTION_TOOLS (no behavior change for current flows); Design is a stub with `ask_user_question` only and a Korean "design tools coming soon" message. Notion archive support is added at `services/notion.py::archive_page` and registered as the 14th planning-mode tool.

**Tech Stack:** Python 3.11, slack_bolt, anthropic SDK (sonnet-4-5 / opus-4-7), pytest with monkeypatch, Notion SDK (already in deps).

---

## File Structure

**Create:**
- `prompts/agents/__init__.py` — package marker
- `prompts/agents/planning_agent.py` — `PLANNING_AGENT_PROFILE` (wraps existing prompt + tools)
- `prompts/agents/design_agent.py` — `DESIGN_AGENT_PROFILE` (stub system prompt + minimal tools)
- `services/agent_router.py` — `classify()` keyword routing
- `tests/services/test_agent_router.py` — classifier behavior tests
- `tests/prompts/test_agents.py` — profile shape tests

**Modify:**
- `services/agent.py:62-110` — `run()` selects profile, threads profile.system_prompt + profile.tools into the anthropic kwargs
- `services/notion.py` — add `archive_page(page_id)` near the existing `update_page_properties`
- `prompts/tools.py:_LEGACY_TOOLS` — append `notion_archive_page` schema (so it's always available regardless of RFP mode)
- `tests/services/test_notion_extensions.py` (or wherever update_page_properties is tested) — add `test_archive_page_*`

**Don't touch:** `prompts/system_kr.py` (its assembly logic still works as-is for the planning profile), `services/propose_pipeline.py`, `services/slack_upload.py`, all listeners, all RFP-mode tests.

---

## Task 1: Create the agents package skeleton

**Files:**
- Create: `prompts/agents/__init__.py`

- [ ] **Step 1: Create the empty package marker**

```python
"""Per-agent profiles (system prompt + tool list) for the router.

Each module exports a single PROFILE dict with keys:
- name: str  -- profile identifier used by the router
- system_prompt: str  -- assembled SYSTEM_PROMPT for this agent
- tools: list[dict]  -- Anthropic tool schemas this agent may call
"""
```

- [ ] **Step 2: Commit**

```bash
git add prompts/agents/__init__.py
git commit -m "feat(agents): create per-agent profile package skeleton"
```

---

## Task 2: Planning agent profile (wraps existing prompt + tools)

**Files:**
- Create: `prompts/agents/planning_agent.py`
- Test: `tests/prompts/test_agents.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/prompts/__init__.py  -- create if not present, empty

# tests/prompts/test_agents.py
def test_planning_profile_shape():
    from prompts.agents.planning_agent import PLANNING_AGENT_PROFILE
    assert PLANNING_AGENT_PROFILE["name"] == "planning"
    assert isinstance(PLANNING_AGENT_PROFILE["system_prompt"], str)
    assert len(PLANNING_AGENT_PROFILE["system_prompt"]) > 100
    assert isinstance(PLANNING_AGENT_PROFILE["tools"], list)
    assert len(PLANNING_AGENT_PROFILE["tools"]) >= 8  # at least legacy tools
    tool_names = {t["name"] for t in PLANNING_AGENT_PROFILE["tools"]}
    assert "notion_search" in tool_names
    assert "g2b_search_bids" in tool_names
    assert "ask_user_question" in tool_names
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/prompts/test_agents.py::test_planning_profile_shape -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'prompts.agents.planning_agent'`

- [ ] **Step 3: Write the implementation**

```python
# prompts/agents/planning_agent.py
"""Planning-agent profile.

Wraps the existing kimbiseo SYSTEM_PROMPT_KR + NOTION_TOOLS so that the
router can hand a turn to the planning flow without any behavior change.
"""

from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS

PLANNING_AGENT_PROFILE = {
    "name": "planning",
    "system_prompt": SYSTEM_PROMPT_KR,
    "tools": NOTION_TOOLS,
}
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/prompts/test_agents.py::test_planning_profile_shape -v
```

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add prompts/agents/planning_agent.py tests/prompts/__init__.py tests/prompts/test_agents.py
git commit -m "feat(agents): planning profile wraps existing prompt + tools"
```

---

## Task 3: Design agent profile (stub)

**Files:**
- Create: `prompts/agents/design_agent.py`
- Modify: `tests/prompts/test_agents.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/prompts/test_agents.py`:

```python
def test_design_profile_shape():
    from prompts.agents.design_agent import DESIGN_AGENT_PROFILE
    assert DESIGN_AGENT_PROFILE["name"] == "design"
    assert isinstance(DESIGN_AGENT_PROFILE["system_prompt"], str)
    assert "디자인" in DESIGN_AGENT_PROFILE["system_prompt"]
    assert "Figma" in DESIGN_AGENT_PROFILE["system_prompt"]
    tool_names = {t["name"] for t in DESIGN_AGENT_PROFILE["tools"]}
    assert tool_names == {"ask_user_question"}
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/prompts/test_agents.py::test_design_profile_shape -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'prompts.agents.design_agent'`

- [ ] **Step 3: Write the implementation**

```python
# prompts/agents/design_agent.py
"""Design-agent profile (stub).

The design agent will eventually hold Figma + design KB tools (Plan 5).
For now it carries only ask_user_question so it can clarify and
gracefully tell the user that design tooling is not yet wired up.
"""

_DESIGN_SYSTEM_PROMPT = """당신은 TheKIE 디지털플랫폼센터의 디자인 업무 보조 AI '김비서 (디자인)'입니다.

응답 원칙:
- 한국어로 공손하게 답합니다.
- 답변은 간결하고 실무적으로 작성합니다.
- 모르는 것은 솔직히 모른다고 답합니다.

현재 상태:
- 이 모드는 디자인 업무 전용입니다 (Figma 디자인, UI/UX 검토, 디자인 가이드 등).
- **Figma 도구와 디자인 KB 도구는 향후 추가 예정입니다.** 지금은 사용자의 디자인 관련 질문을 듣고 명확히 하는 작업만 가능합니다.
- 현재 제공 가능한 도구: ask_user_question (사용자에게 추가 정보를 묻기 위함).

응답 가이드:
- 사용자의 디자인 관련 요청을 받으면, 어떤 작업이 필요한지 ask_user_question으로 1~2개의 명확화 질문을 하세요. 예: "어떤 Figma 파일을 검토하시겠습니까?", "디자인 시스템의 어느 부분이 궁금하신가요?".
- 사용자 답변 후, Figma 도구가 아직 준비되지 않았음을 안내하고, 기획 업무로 라우팅이 필요한지 물으세요.
- 사용자가 기획 업무(제안서, Notion, 정부 과제 등)에 대해 묻는 것 같으면, "이 모드는 디자인 전용입니다. 기획 업무는 다른 키워드(예: 제안서, RFP, Notion)로 다시 요청해 주세요." 라고 안내하세요.
"""

DESIGN_AGENT_PROFILE = {
    "name": "design",
    "system_prompt": _DESIGN_SYSTEM_PROMPT,
    "tools": [
        {
            "name": "ask_user_question",
            "description": "사용자에게 명확화 질문을 합니다. 한 번에 한 가지만.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "사용자에게 할 질문 (한국어)."},
                },
                "required": ["question"],
            },
        },
    ],
}
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/prompts/test_agents.py::test_design_profile_shape -v
```

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add prompts/agents/design_agent.py tests/prompts/test_agents.py
git commit -m "feat(agents): design profile stub with ask_user_question only"
```

---

## Task 4: Keyword classifier (router)

**Files:**
- Create: `services/agent_router.py`
- Test: `tests/services/test_agent_router.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/services/test_agent_router.py
"""Tests for services.agent_router.classify — keyword-based agent selection."""

import pytest

from services.agent_router import classify


@pytest.mark.parametrize("text", [
    "Figma 파일 검토 부탁드립니다",
    "로고 디자인 시안 만들어줘",
    "UI 컴포넌트 정리해줘",
    "포스터 디자인 의견 부탁",
    "design system 검토",
    "디자인 가이드라인 만들어줘",
    "와이어프레임 봐줘",
    "UX 흐름 검토",
    "mockup 만들어줘",
])
def test_design_keywords_route_to_design(text):
    assert classify(text) == "design"


@pytest.mark.parametrize("text", [
    "EMS 제안서 초안 작성해줘",
    "오늘 입찰공고 알려줘",
    "Notion 페이지 찾아줘",
    "정부 과제 검색",
    "회의록 작성",
    "안녕",
    "도움말",
])
def test_non_design_routes_to_planning(text):
    assert classify(text) == "planning"


def test_empty_text_routes_to_planning():
    assert classify("") == "planning"


def test_case_insensitive():
    assert classify("FIGMA 파일") == "design"
    assert classify("DESIGN 시스템") == "design"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_agent_router.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'services.agent_router'`

- [ ] **Step 3: Write the implementation**

```python
# services/agent_router.py
"""Keyword-based router selecting which agent profile handles a turn.

Returns 'design' if the user message contains any of the design vocabulary;
'planning' otherwise (default). Korean + English keywords supported.

For the v1 router we use simple substring matching: predictable, fast,
zero cost. If false-positive / false-negative rates become a problem we
can upgrade to a small LLM classification call (Haiku 4.5 at ~$0.0001/turn).
"""

_DESIGN_KEYWORDS = (
    "figma",
    "design",
    "디자인",
    "로고",
    "포스터",
    "ui",
    "ux",
    "와이어프레임",
    "wireframe",
    "목업",
    "mockup",
    "시안",
    "design system",
    "디자인 시스템",
    "design guideline",
    "디자인 가이드",
)


def classify(user_text: str) -> str:
    """Return 'design' or 'planning' for the given user message.

    Args:
        user_text: The Slack user's raw message text.

    Returns:
        'design' if any design keyword is present (case-insensitive
        substring match), 'planning' otherwise.
    """
    if not user_text:
        return "planning"
    text_lower = user_text.lower()
    for kw in _DESIGN_KEYWORDS:
        if kw in text_lower:
            return "design"
    return "planning"
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_agent_router.py -v
```

Expected: PASS (all parametrized cases + edge cases)

- [ ] **Step 5: Commit**

```bash
git add services/agent_router.py tests/services/test_agent_router.py
git commit -m "feat(router): keyword classifier picks planning vs design agent"
```

---

## Task 5: Wire router into agent.run()

**Files:**
- Modify: `services/agent.py` (imports at top, body of `run()`)
- Modify: `tests/services/test_agent_dispatch.py` (append router-integration test)

- [ ] **Step 1: Write the failing integration test**

Append to `tests/services/test_agent_dispatch.py`:

```python
def test_run_uses_planning_profile_for_planning_intent(monkeypatch):
    """run() with a planning-intent message should select the planning profile."""
    from unittest.mock import MagicMock, patch
    from services import agent as agent_mod

    # Capture the kwargs passed to messages.create
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        resp = MagicMock()
        resp.content = [MagicMock(type="text", text="ok")]
        resp.stop_reason = "end_turn"
        return resp

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = fake_create
        agent_mod.run(user_text="EMS 제안서 작성해줘", thread_ts="T1")

    # Planning profile uses NOTION_TOOLS (>=8 tools)
    assert len(captured["tools"]) >= 8
    tool_names = {t["name"] for t in captured["tools"]}
    assert "notion_search" in tool_names
    assert "g2b_search_bids" in tool_names


def test_run_uses_design_profile_for_design_intent(monkeypatch):
    """run() with a design-intent message should select the design profile."""
    from unittest.mock import MagicMock, patch
    from services import agent as agent_mod

    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        resp = MagicMock()
        resp.content = [MagicMock(type="text", text="ok")]
        resp.stop_reason = "end_turn"
        return resp

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = fake_create
        agent_mod.run(user_text="Figma 시안 검토 부탁", thread_ts="T2")

    # Design profile carries only ask_user_question
    tool_names = {t["name"] for t in captured["tools"]}
    assert tool_names == {"ask_user_question"}
    assert "디자인" in captured["system"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_agent_dispatch.py::test_run_uses_planning_profile_for_planning_intent tests/services/test_agent_dispatch.py::test_run_uses_design_profile_for_design_intent -v
```

Expected: FAIL — both tests fail because `run()` currently uses module-level `SYSTEM_PROMPT_KR` and `NOTION_TOOLS`, not the per-turn profile.

- [ ] **Step 3: Update imports in `services/agent.py`**

Replace the existing imports block (around lines 16-19):

```python
from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS
from services import notion, g2b
from services.run_budget import RunBudget
```

With:

```python
from prompts.agents.planning_agent import PLANNING_AGENT_PROFILE
from prompts.agents.design_agent import DESIGN_AGENT_PROFILE
from services import notion, g2b
from services.agent_router import classify as _classify_agent
from services.run_budget import RunBudget
```

Note: `SYSTEM_PROMPT_KR` and `NOTION_TOOLS` are no longer imported here. They're still imported INDIRECTLY via `PLANNING_AGENT_PROFILE`.

- [ ] **Step 4: Update `run()` body to use profile selection**

In `services/agent.py::run`, replace the kwargs construction block (around lines 96-101):

```python
        kwargs = {
            "model": _select_model(),
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT_KR,
            "messages": list(messages),    # shallow copy for test-stability
        }
        if not is_last:
            kwargs["tools"] = NOTION_TOOLS
```

With:

```python
        kwargs = {
            "model": _select_model(),
            "max_tokens": MAX_TOKENS,
            "system": profile["system_prompt"],
            "messages": list(messages),    # shallow copy for test-stability
        }
        if not is_last:
            kwargs["tools"] = profile["tools"]
```

And add profile selection at the top of `run()` (right after the `_log.info START` line, before `ctx = ...`):

```python
    profile_name = _classify_agent(user_text)
    profile = PLANNING_AGENT_PROFILE if profile_name == "planning" else DESIGN_AGENT_PROFILE
    _log.info(f"  agent profile selected: {profile_name}")
```

- [ ] **Step 5: Run integration tests to verify they pass**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_agent_dispatch.py::test_run_uses_planning_profile_for_planning_intent tests/services/test_agent_dispatch.py::test_run_uses_design_profile_for_design_intent -v
```

Expected: PASS

- [ ] **Step 6: Run the FULL suite to catch regressions**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: all previously-passing tests still pass (296 + the new ones added in this plan). If any test fails because it imported `SYSTEM_PROMPT_KR` or `NOTION_TOOLS` from `services.agent`, fix it by importing from the original module (`prompts.system_kr` / `prompts.tools`) instead.

- [ ] **Step 7: Commit**

```bash
git add services/agent.py tests/services/test_agent_dispatch.py
git commit -m "feat(agent): router selects planning vs design profile per turn"
```

---

## Task 6: Add notion.archive_page() service function

**Files:**
- Modify: `services/notion.py` (append a new public function)
- Modify: `tests/services/test_notion_extensions.py` (or create `tests/services/test_notion_archive.py`)

- [ ] **Step 1: Find the right place to add the function**

Open `services/notion.py` and locate `update_page_properties()`. The new `archive_page()` goes immediately after it (same neighborhood — both are page-property writes).

- [ ] **Step 2: Write the failing test**

Create `tests/services/test_notion_archive.py`:

```python
"""Tests for services.notion.archive_page."""

from unittest.mock import patch, MagicMock

from services import notion


@patch("services.notion._client")
def test_archive_page_calls_pages_update_with_archived_true(mock_client):
    mock_client.pages.update.return_value = {
        "id": "abc-123",
        "archived": True,
        "url": "https://notion.so/abc-123",
    }

    result = notion.archive_page(page_id="abc-123")

    mock_client.pages.update.assert_called_once_with(page_id="abc-123", archived=True)
    assert result["id"] == "abc-123"
    assert result["archived"] is True
    assert result["url"] == "https://notion.so/abc-123"


@patch("services.notion._client")
def test_archive_page_handles_missing_url_in_response(mock_client):
    """Notion sometimes omits url for already-archived pages."""
    mock_client.pages.update.return_value = {"id": "abc-123", "archived": True}

    result = notion.archive_page(page_id="abc-123")

    assert result["url"] == ""


@patch("services.notion._client")
def test_archive_page_propagates_notion_api_errors(mock_client):
    mock_client.pages.update.side_effect = RuntimeError("notion API error")

    import pytest
    with pytest.raises(RuntimeError, match="notion API error"):
        notion.archive_page(page_id="abc-123")
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_notion_archive.py -v
```

Expected: FAIL with `AttributeError: module 'services.notion' has no attribute 'archive_page'`

- [ ] **Step 4: Implement archive_page in services/notion.py**

Append (immediately after `update_page_properties` ends):

```python
def archive_page(page_id: str) -> dict:
    """Archive (soft-delete) a Notion page.

    Notion treats archival as a property update with archived=True. The
    page is hidden from views but recoverable via the Notion UI for 30
    days. There is no hard-delete API.

    Args:
        page_id: The Notion page ID (UUID or hyphen-free 32-char).

    Returns:
        Dict with id, archived (always True on success), and url
        (may be empty if Notion omits it in the response).
    """
    resp = _client.pages.update(page_id=page_id, archived=True)
    return {
        "id": resp["id"],
        "archived": True,
        "url": resp.get("url", ""),
    }
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_notion_archive.py -v
```

Expected: PASS (all 3 tests)

- [ ] **Step 6: Commit**

```bash
git add services/notion.py tests/services/test_notion_archive.py
git commit -m "feat(notion): archive_page (soft-delete via pages.update)"
```

---

## Task 7: Register notion_archive_page tool schema + dispatch

**Files:**
- Modify: `prompts/tools.py` (append a schema to `_LEGACY_TOOLS`)
- Modify: `services/agent.py` (`_build_dispatch` adds the dispatch entry)
- Modify: `tests/test_tools.py` (update legacy-count assertions: 8 → 9)
- Modify: `tests/services/test_agent_dispatch.py` (add a dispatch test for archive)

- [ ] **Step 1: Update test_tools.py legacy-mode expectations**

Find `test_expected_tools_declared_legacy_mode` in `tests/test_tools.py`. Update the expected name set:

Replace:
```python
assert names == {
    "notion_search",
    "notion_read_page",
    "notion_create_page",
    "notion_append_blocks",
    "g2b_search_bids",
    "notion_query_database",
    "notion_update_page_properties",
    "ask_user_question",
}
```

With:
```python
assert names == {
    "notion_search",
    "notion_read_page",
    "notion_create_page",
    "notion_append_blocks",
    "g2b_search_bids",
    "notion_query_database",
    "notion_update_page_properties",
    "notion_archive_page",
    "ask_user_question",
}
```

Also update `test_expected_tools_declared_rfp_mode` — its count goes from 13 to 14 (the new tool is in `_LEGACY_TOOLS`, so it's present in both modes). Find any explicit count assertions (`len(names) == 13`) and bump to 14. Same for `test_writer_mode_registers_5_rfp_tools` if it checks count rather than RFP-specific names.

- [ ] **Step 2: Run the test_tools tests to verify failures**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/test_tools.py -v
```

Expected: FAIL — assertions mismatch (sets don't include `notion_archive_page`).

- [ ] **Step 3: Add the tool schema to prompts/tools.py**

In `prompts/tools.py`, find the `_LEGACY_TOOLS` list. Append a new entry immediately before the `ask_user_question` entry:

```python
{
    "name": "notion_archive_page",
    "description": "Notion 페이지를 보관 처리(아카이브, soft-delete)합니다. "
                   "Notion API는 hard-delete를 제공하지 않으므로, 페이지를 archived=True로 표시합니다. "
                   "보관된 페이지는 사용자가 30일 이내에 Notion UI에서 복구할 수 있습니다. "
                   "사용자가 '삭제', '아카이브', '보관', '제거'를 요청할 때 사용하세요. "
                   "반환값에 id와 archived=true가 포함됩니다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "page_id": {
                "type": "string",
                "description": "보관 처리할 페이지의 ID (UUID 또는 하이픈 없는 32자리).",
            },
        },
        "required": ["page_id"],
    },
},
```

- [ ] **Step 4: Add dispatch entry in services/agent.py**

In `services/agent.py::_build_dispatch`, find the existing notion entries in the pure-tools section (the part that's always-on, NOT inside the RFP-mode gate). Add immediately after `notion_update_page_properties`:

```python
    "notion_archive_page":           lambda inp: notion.archive_page(**inp),
```

- [ ] **Step 5: Write a dispatch test**

Append to `tests/services/test_agent_dispatch.py`:

```python
@patch("services.agent.notion")
def test_dispatch_archive_page(mock_notion):
    mock_notion.archive_page.return_value = {"id": "abc-123", "archived": True, "url": "u"}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_archive_page", {"page_id": "abc-123"}), dispatch)

    mock_notion.archive_page.assert_called_once_with(page_id="abc-123")
    assert result["type"] == "tool_result"
    assert "archived" in result["content"]
```

- [ ] **Step 6: Run all changed tests**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/test_tools.py tests/services/test_agent_dispatch.py::test_dispatch_archive_page -v
```

Expected: PASS — test_tools assertions now match the 9-tool legacy set / 14-tool RFP set, and the new dispatch test verifies routing.

- [ ] **Step 7: Run the FULL suite**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: 305+ passed, 3 skipped. No regressions.

- [ ] **Step 8: Commit**

```bash
git add prompts/tools.py services/agent.py tests/test_tools.py tests/services/test_agent_dispatch.py
git commit -m "feat(notion): register notion_archive_page tool (closes 데이터 삭제 gap)"
```

---

## Task 8: Update system_kr.py Notion-section text to mention archive

**Files:**
- Modify: `prompts/system_kr.py` (`_NOTION_SECTION` content)

- [ ] **Step 1: Locate the Notion section**

Open `prompts/system_kr.py`. Find `_NOTION_SECTION = """..."""`. It currently lists 5 operations (search, read, query_database, update_page_properties, create_page, append_blocks). The archive operation needs to be added.

- [ ] **Step 2: Modify the bulleted list**

Find the line that reads (approximately):
```
- 새 페이지: notion_create_page로 부모 페이지 아래 새 페이지를 만드세요.
- 페이지 본문에 내용 추가: notion_append_blocks로 마크다운 내용을 추가하세요.
```

Append immediately after:
```
- 페이지 보관 처리(삭제): notion_archive_page로 페이지를 아카이브하세요. Notion API는 hard-delete를 제공하지 않으며, 보관된 페이지는 30일 이내에 사용자가 Notion UI에서 복구할 수 있습니다.
```

- [ ] **Step 3: Smoke-test the prompt assembly**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -c "
from prompts.system_kr import SYSTEM_PROMPT_KR
assert 'notion_archive_page' in SYSTEM_PROMPT_KR
assert '보관 처리' in SYSTEM_PROMPT_KR
print('Notion section updated correctly')
"
```

Expected: prints `Notion section updated correctly`

- [ ] **Step 4: Run the full suite**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -3
```

Expected: still 305+ passed.

- [ ] **Step 5: Commit**

```bash
git add prompts/system_kr.py
git commit -m "docs(prompt): mention notion_archive_page in Notion workflow section"
```

---

## Task 9: Integration smoke test — full router cycle end-to-end

**Files:**
- Create: `tests/integration/test_router_e2e.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/integration/test_router_e2e.py
"""End-to-end smoke test: router selects right agent based on user text."""

from unittest.mock import MagicMock, patch

from services import agent as agent_mod


def _ok_response():
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text="ok")]
    resp.stop_reason = "end_turn"
    return resp


def test_e2e_planning_message_uses_planning_profile():
    captured = {"system": None, "tools": None}

    def capture(**kwargs):
        captured["system"] = kwargs["system"]
        captured["tools"] = kwargs.get("tools")
        return _ok_response()

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = capture
        agent_mod.run(user_text="EMS 제안서 작성", thread_ts="T_planning")

    assert "Notion" in captured["system"] or "notion" in captured["system"]
    tool_names = {t["name"] for t in captured["tools"]}
    assert "g2b_search_bids" in tool_names
    assert "notion_archive_page" in tool_names


def test_e2e_design_message_uses_design_profile():
    captured = {"system": None, "tools": None}

    def capture(**kwargs):
        captured["system"] = kwargs["system"]
        captured["tools"] = kwargs.get("tools")
        return _ok_response()

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = capture
        agent_mod.run(user_text="Figma 디자인 시안 검토", thread_ts="T_design")

    assert "디자인" in captured["system"]
    assert "Figma" in captured["system"]
    tool_names = {t["name"] for t in captured["tools"]}
    assert tool_names == {"ask_user_question"}
```

- [ ] **Step 2: Run the test**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/integration/test_router_e2e.py -v
```

Expected: PASS — by this point the router + profiles + dispatch are all wired.

- [ ] **Step 3: Run full suite one more time**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -3
```

Expected: 307+ passed, 3 skipped.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_router_e2e.py
git commit -m "test(integration): router end-to-end picks correct profile by intent"
```

---

## Task 10: Update context.md to document the new architecture

**Files:**
- Modify: `context.md` (tool inventory table + new section on agent routing)

- [ ] **Step 1: Update the tool inventory table**

Open `context.md`. Find the "Tool inventory (current)" section. Add a row:

```markdown
| Always | `notion_archive_page` | Soft-delete (archive) any Notion page; closes 데이터 삭제 gap |
```

- [ ] **Step 2: Add a new section explaining the router**

Insert a new section after "Boundaries" and before "Activation":

```markdown
---

## Multi-agent routing

Since commit `<replace with this plan's last commit hash>`, kimbiseo is a router that selects one of two agent profiles per turn:

- **Planning agent** (`prompts/agents/planning_agent.py`): wraps the existing SYSTEM_PROMPT_KR + 9 legacy tools + (RFP mode tools if env-gated). Handles Notion, g2b, RFP, marketing campaigns, competitor research.
- **Design agent** (`prompts/agents/design_agent.py`): stub for Figma + design KB work. Currently carries only `ask_user_question` and a Korean placeholder system prompt explaining that design tools are coming.

The router (`services/agent_router.py::classify`) uses keyword heuristics — Korean+English design vocabulary (Figma, 디자인, 로고, UI, UX, 와이어프레임, 시안...) routes to Design; everything else defaults to Planning.

Design tools (Figma API, design KB queries) will be added in a follow-up plan.
```

- [ ] **Step 3: Verify links still resolve**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && for p in prompts/agents/planning_agent.py prompts/agents/design_agent.py services/agent_router.py; do [ -e "$p" ] && echo "OK $p" || echo "MISS $p"; done
```

Expected: all three OK.

- [ ] **Step 4: Commit**

```bash
git add context.md
git commit -m "docs(context): document multi-agent router + planning/design profiles"
```

---

## Task 11: Manus integration — delegate_to_manus tool

**Context:** Manus is an external autonomous research service that does competitor discovery and government task search per your architecture diagram. Kimbiseo does NOT implement Manus's logic — it triggers Manus tasks via HTTP and lets Manus write results to Notion (which kimbiseo's existing `notion_query_database` tool can then read).

**Assumptions to verify against Manus's actual API docs:**
- POST endpoint at `MANUS_API_URL` (full URL).
- `Authorization: Bearer <MANUS_API_KEY>` header for auth.
- JSON request body: `{"task_type": str, "prompt": str, "notion_target_db": str | null}`.
- JSON response body: `{"id": str, "status_url": str, "estimated_completion": str}`.

If Manus's real API differs (different auth header name, different request/response shape), adjust `services/manus.py` and the test fixtures — the plan's structure stays the same.

**Files:**
- Create: `services/manus.py`
- Create: `tests/services/test_manus.py`
- Modify: `prompts/tools.py` (append schema to `_LEGACY_TOOLS`)
- Modify: `services/agent.py` (`_build_dispatch` adds entry)
- Modify: `prompts/system_kr.py` (`_NOTION_SECTION` mentions delegate_to_manus for deep research)
- Modify: `.env.example` (document MANUS_API_URL + MANUS_API_KEY)
- Modify: `tests/test_tools.py` (legacy-mode count goes from 9 to 10; RFP-mode from 14 to 15)

- [ ] **Step 1: Write the failing test**

```python
# tests/services/test_manus.py
"""Tests for services.manus.delegate_task — HTTP wrapper for Manus delegation."""

import pytest
from unittest.mock import patch, MagicMock

from services import manus


@patch("services.manus.requests")
def test_delegate_task_happy_path(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "test-key-abc")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "id": "manus_task_123",
        "status_url": "https://manus.im/tasks/manus_task_123",
        "estimated_completion": "2026-05-13T18:00:00Z",
    }
    mock_resp.raise_for_status.return_value = None
    mock_requests.post.return_value = mock_resp

    result = manus.delegate_task(
        task_type="competitor_research",
        prompt="EMS 시장 경쟁사 5곳 조사",
    )

    assert result["manus_task_id"] == "manus_task_123"
    assert result["status_url"] == "https://manus.im/tasks/manus_task_123"

    # Verify request shape
    call_kwargs = mock_requests.post.call_args
    assert call_kwargs[0][0] == "https://api.manus.im/v1/tasks"
    assert call_kwargs[1]["json"]["task_type"] == "competitor_research"
    assert call_kwargs[1]["headers"]["Authorization"] == "Bearer test-key-abc"


def test_delegate_task_raises_when_env_missing(monkeypatch):
    monkeypatch.delenv("MANUS_API_URL", raising=False)
    monkeypatch.delenv("MANUS_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="MANUS_API_URL"):
        manus.delegate_task(task_type="general", prompt="test")


@patch("services.manus.requests")
def test_delegate_task_sanitizes_token_in_errors(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "secret-token-xyz")

    # requests.post raises an exception containing the URL AND the token
    import requests as real_requests
    mock_requests.exceptions.RequestException = real_requests.exceptions.RequestException
    mock_requests.post.side_effect = real_requests.exceptions.RequestException(
        "Connection failed: GET https://api.manus.im/v1/tasks with token secret-token-xyz"
    )

    with pytest.raises(RuntimeError) as exc_info:
        manus.delegate_task(task_type="general", prompt="test")

    err_msg = str(exc_info.value)
    assert "secret-token-xyz" not in err_msg
    assert "https://api.manus.im/v1/tasks" not in err_msg


@patch("services.manus.requests")
def test_delegate_task_passes_optional_notion_db(mock_requests, monkeypatch):
    monkeypatch.setenv("MANUS_API_URL", "https://api.manus.im/v1/tasks")
    monkeypatch.setenv("MANUS_API_KEY", "k")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"id": "t1", "status_url": "u", "estimated_completion": ""}
    mock_resp.raise_for_status.return_value = None
    mock_requests.post.return_value = mock_resp

    manus.delegate_task(
        task_type="competitor_research",
        prompt="조사",
        notion_target_db="abc-def-123",
    )

    body = mock_requests.post.call_args[1]["json"]
    assert body["notion_target_db"] == "abc-def-123"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_manus.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'services.manus'`

- [ ] **Step 3: Write services/manus.py**

```python
# services/manus.py
"""Thin HTTP client for delegating tasks to Manus.

Manus is an external autonomous research service. Per the kimbiseo
architecture, Manus handles 경쟁사/아이템 발굴 and 정부 과제 검색/정리,
writing results back to Notion. Kimbiseo's only job is to trigger
Manus tasks via this thin wrapper — no Manus internals here.

Env vars (required when this tool is called):
- MANUS_API_URL: Full POST endpoint (e.g., https://api.manus.im/v1/tasks)
- MANUS_API_KEY: Bearer token

If your Manus deployment uses a different auth header or request shape,
adjust the payload+headers below to match. The public function signature
stays the same.
"""

import logging
import os
import requests

_log = logging.getLogger("kimbiseo.manus")

_TIMEOUT_S = 30


def delegate_task(
    task_type: str,
    prompt: str,
    notion_target_db: str | None = None,
) -> dict:
    """Send a task to Manus and return its tracking handle.

    Args:
        task_type: One of 'competitor_research', 'government_task_search', or 'general'.
                   Manus uses this to pick a research strategy.
        prompt: Korean description of what Manus should do.
        notion_target_db: Optional Notion data_source_id where Manus should write results.
                          If None, Manus writes to its default workspace location.

    Returns:
        Dict with manus_task_id, status_url, estimated_completion.

    Raises:
        RuntimeError: If env vars are missing or Manus returns an error.
                      Error messages are sanitized to strip token/URL leakage.
    """
    api_url = os.environ.get("MANUS_API_URL")
    api_key = os.environ.get("MANUS_API_KEY")

    if not api_url or not api_key:
        raise RuntimeError(
            "Manus 통합이 설정되지 않았습니다. "
            "MANUS_API_URL과 MANUS_API_KEY 환경변수를 확인하세요."
        )

    payload = {"task_type": task_type, "prompt": prompt}
    if notion_target_db:
        payload["notion_target_db"] = notion_target_db

    _log.info(f"manus.delegate_task START type={task_type} prompt={prompt[:60]!r}")

    try:
        resp = requests.post(
            api_url,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
        _log.info(f"manus.delegate_task OK id={data.get('id', 'unknown')}")
        return {
            "manus_task_id": data.get("id", "unknown"),
            "status_url": data.get("status_url", ""),
            "estimated_completion": data.get("estimated_completion", "unknown"),
        }
    except requests.exceptions.RequestException as e:
        sanitized = str(e).replace(api_url, "[manus-api-url]").replace(api_key, "[redacted]")
        _log.warning(f"manus.delegate_task FAILED: {sanitized}")
        raise RuntimeError(f"Manus 호출 실패: {sanitized}") from None
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_manus.py -v
```

Expected: PASS (all 4 tests)

- [ ] **Step 5: Register tool schema in prompts/tools.py**

In `_LEGACY_TOOLS`, append a new entry immediately before `ask_user_question`:

```python
{
    "name": "delegate_to_manus",
    "description": "경쟁사 발굴이나 정부 과제 검색을 Manus에 위임합니다. "
                   "Manus가 자율적으로 깊이 있는 조사를 수행하고 결과를 Notion에 기록합니다. "
                   "사용자가 '경쟁사 조사', '시장 분석', '정부 과제 검색', '입찰 가능 과제 찾기' 등 "
                   "단순 web_search보다 깊은 조사가 필요한 작업을 요청할 때 사용하세요. "
                   "반환값에 manus_task_id와 status_url이 포함되며, 결과는 Manus가 Notion에 기록한 뒤 "
                   "notion_query_database로 조회할 수 있습니다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_type": {
                "type": "string",
                "enum": ["competitor_research", "government_task_search", "general"],
                "description": "작업 유형. competitor_research=경쟁사 발굴, government_task_search=정부 과제 검색, general=기타.",
            },
            "prompt": {
                "type": "string",
                "description": "Manus에게 전달할 한국어 작업 설명. 구체적인 키워드와 범위를 포함하세요.",
            },
            "notion_target_db": {
                "type": "string",
                "description": "결과를 기록할 Notion 데이터베이스 data_source_id (선택). 비워두면 Manus 기본 위치에 기록.",
            },
        },
        "required": ["task_type", "prompt"],
    },
},
```

- [ ] **Step 6: Register dispatch entry in services/agent.py**

In `_build_dispatch`, in the pure-tools section (NOT inside the RFP-mode gate), add:

```python
    "delegate_to_manus":             lambda inp: manus.delegate_task(**inp),
```

And add `from services import manus` to the imports at the top of the file (next to the other `from services import ...` lines).

- [ ] **Step 7: Update prompts/system_kr.py _NOTION_SECTION**

Find `_NOTION_SECTION`. Append at the end (after the archive_page line added in Task 8):

```
- 깊은 외부 조사: 단순 web_search 이상의 자율적 경쟁사·정부 과제 조사가 필요하면 delegate_to_manus로 Manus에 위임하세요. Manus가 결과를 Notion에 기록하면 notion_query_database로 가져올 수 있습니다.
```

- [ ] **Step 8: Update .env.example**

Append a new section:

```
# --- Manus 통합 (delegate_to_manus 도구를 사용할 때만 필요) ---
# Manus는 외부 자율 조사 서비스로, 경쟁사 발굴 및 정부 과제 검색을 수행합니다.
# Manus가 결과를 Notion에 기록하면, kimbiseo가 notion_query_database로 조회합니다.
MANUS_API_URL=
MANUS_API_KEY=
```

- [ ] **Step 9: Update tests/test_tools.py legacy/RFP counts**

Find `test_expected_tools_declared_legacy_mode`. Add `"delegate_to_manus"` to the expected name set. Bump any count assertions from 9 → 10.

Find `test_expected_tools_declared_rfp_mode`. Same — add `delegate_to_manus`, bump 14 → 15.

Find `test_writer_mode_registers_5_rfp_tools` — if it asserts `len(names) == 13`, bump to 14 (since `delegate_to_manus` is in `_LEGACY_TOOLS`, present in all modes).

- [ ] **Step 10: Write a dispatch test**

Append to `tests/services/test_agent_dispatch.py`:

```python
@patch("services.agent.manus")
def test_dispatch_delegate_to_manus(mock_manus):
    mock_manus.delegate_task.return_value = {
        "manus_task_id": "t1",
        "status_url": "https://manus.im/t1",
        "estimated_completion": "2026-05-13T18:00",
    }
    dispatch = _make_dispatch()

    result = _execute_tool(
        _tool_use("delegate_to_manus", {"task_type": "competitor_research", "prompt": "EMS 경쟁사 5곳"}),
        dispatch,
    )

    mock_manus.delegate_task.assert_called_once_with(
        task_type="competitor_research", prompt="EMS 경쟁사 5곳"
    )
    assert result["type"] == "tool_result"
    assert "t1" in result["content"]
```

- [ ] **Step 11: Run all touched tests**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest tests/services/test_manus.py tests/test_tools.py tests/services/test_agent_dispatch.py::test_dispatch_delegate_to_manus -v
```

Expected: PASS (4 manus tests + updated test_tools + dispatch test).

- [ ] **Step 12: Run the FULL suite**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: 313+ passed, 3 skipped (Task 1-10 adds ~12 tests; Task 11 adds ~5).

- [ ] **Step 13: Commit**

```bash
git add services/manus.py tests/services/test_manus.py prompts/tools.py prompts/system_kr.py services/agent.py .env.example tests/test_tools.py tests/services/test_agent_dispatch.py
git commit -m "feat(manus): delegate_to_manus tool (HTTP trigger; results land in Notion)"
```

---

## Final verification

- [ ] **Step 1: Full suite green**

```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: ~308 passed, 3 skipped. (296 baseline + ~12 new tests across Tasks 2, 3, 4, 5, 6, 7, 9.)

- [ ] **Step 2: Live smoke test (after restart)**

Stop the running bot, then relaunch:
```bash
cd "c:/Users/Nam/Desktop/Slack-App" && .venv/Scripts/python.exe app.py
```

In Slack DM with the bot:
- Send "Figma 시안 봐줘" → bot should respond as the Design agent (placeholder Korean message about design tools not yet ready, ask a clarifying question).
- Send "오늘 EMS 입찰공고 알려줘" → bot should respond as the Planning agent (g2b_search_bids fires, returns Korean summary).
- Send "Notion에서 회의록 페이지 보관해줘" → bot should call `notion_archive_page` after a clarifying question about which page.

- [ ] **Step 3: Optional — extend the keyword list if classification proves brittle**

Watch for misrouted turns in `_log.info("  agent profile selected: ...")` log lines. Add edge-case keywords to `_DESIGN_KEYWORDS` if needed (e.g., 그래픽, 일러스트, 브랜딩, branding). Each addition gets a new parametrized test row.

---

## Out of scope (separate plans)

This plan does not deliver:

- **Figma tool implementations** — Plan 5 in the original decomposition. Design agent is a stub here; real Figma tools (Figma MCP, design KB queries) come later.
- **Manus integration** — Plan 2. External-service wrapper for 경쟁사/아이템 발굴 and 정부 과제 검색.
- **마케팅 관리 capability** — partial: Notion CRUD now supports campaign tracking and SEO research data, but no dedicated tool schemas (e.g., `notion_marketing_summary`) are introduced. If the planning agent's existing notion_query_database isn't sufficient in practice, write a focused Plan 4 for marketing-specific tooling.
- **LLM-based router fallback** — Plan upgrade. v1 ships with keyword heuristics only.
- **Per-agent THREAD_HISTORY isolation** — currently both profiles share the same in-memory history dict. If cross-profile context leaks become a problem (e.g., user switches mid-thread), partition the history by `(thread_ts, profile_name)`.
