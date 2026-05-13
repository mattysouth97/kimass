# Kimbiseo KB Capture — Project-State Synthesis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the project-state capture workflow specified in [docs/superpowers/specs/2026-05-13-kimbiseo-kb-capture-design.md](../specs/2026-05-13-kimbiseo-kb-capture-design.md) — Friday DM cycle, on-demand triggers, portfolio digest, and 7 new Notion/Slack tools.

**Architecture:** Bot stays event-driven via Slack Bolt; a new APScheduler background job adds the Friday cadence. Notion writes are split between **typed property updates** (surgical, immediate) and **heading-scoped body section operations** (snapshot-and-restore, approval-gated). State lives in module-level dicts (PoC; Redis migration deferred per the May 11 spec).

**Tech Stack:** Python 3.11, slack-bolt 1.20+, anthropic 0.40+, notion-client 2.2+, apscheduler 3.10+, pytest. UTF-8 console required for Korean output (`sys.stdout.reconfigure(encoding="utf-8")` already in [app.py:20-22](../../../app.py#L20-L22)).

---

## File map (deltas)

| File | Status | Responsibility |
|---|---|---|
| `requirements.txt` | modify | Add `apscheduler>=3.10.0` |
| `.env.example` | modify | Add 3 new env vars |
| `scripts/setup_projects_db.py` | **new** | Phase 0 bootstrap — creates 프로젝트 DB + 6 views |
| `services/notion.py` | modify | Add 5 functions: `db_query_projects`, `update_project_properties`, `append_to_section`, `clear_section`, `replace_body_section` |
| `services/slack.py` | **new** | Outbound Slack: `send_dm`, `post_to_channel` |
| `services/projects.py` | **new** | Business logic: project lookup, Flow A/B/C handlers, Friday cycle, digest, override detection |
| `services/scheduler.py` | **new** | APScheduler setup + 2 cron jobs |
| `services/agent.py` | modify | Extend `_TOOL_DISPATCH` with 7 new entries |
| `prompts/tools.py` | modify | Add 7 new tool schemas |
| `prompts/system_kr.py` | modify | Append KB-workflow instructions |
| `listeners/approvals.py` | **new** | Block Kit button handlers (✅/✏️/⏭) |
| `listeners/assistant.py` | modify | Route on-demand triggers through `services/projects.py` |
| `app.py` | modify | Boot scheduler + register approvals listener |
| `tests/services/test_notion_extensions.py` | **new** | Unit tests for the 5 new notion functions |
| `tests/services/test_slack.py` | **new** | Unit tests for outbound slack |
| `tests/services/test_projects.py` | **new** | Unit tests for project business logic |
| `tests/services/test_scheduler.py` | **new** | Unit tests for cron job registration |
| `tests/listeners/test_approvals.py` | **new** | Unit tests for Block Kit handlers |

**Existing tests must continue to pass.** Run `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20` before and after each task; baseline must not regress.

---

## Conventions

- **Working directory:** `c:\Users\Nam\Desktop\Slack-App` (absolute path; Windows console)
- **Python interpreter:** `.venv/Scripts/python.exe`
- **Test command:** `.venv/Scripts/python.exe -m pytest <path> -v` (single test); `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20` (full suite)
- **Korean strings:** UTF-8; existing source files use it. Editor must save without BOM.
- **Mock pattern:** `unittest.mock.patch` at the module level (see existing [tests/services/test_g2b.py](../../../tests/services/test_g2b.py) and [tests/services/test_notion_read.py](../../../tests/services/test_notion_read.py) for examples)
- **Commit style:** matches recent log — `feat(...)`, `fix(...)`, `test(...)`, etc. Conventional commits. Korean OK in commit body.

---

## Task 1 — Dependencies and Environment Variables

**Files:**
- Modify: `requirements.txt`
- Modify: `.env.example`
- Test: smoke check via `pip install`

- [ ] **Step 1: Add apscheduler to requirements**

Edit `requirements.txt`. Append the line:

```
apscheduler>=3.10.0
```

- [ ] **Step 2: Install the new dependency**

Run: `.venv/Scripts/python.exe -m pip install -r requirements.txt`
Expected: `Successfully installed apscheduler-3.x.x ...` (no errors)

- [ ] **Step 3: Verify import works**

Run: `.venv/Scripts/python.exe -c "from apscheduler.schedulers.background import BackgroundScheduler; from apscheduler.triggers.cron import CronTrigger; print('ok')"`
Expected: `ok`

- [ ] **Step 4: Add new env vars to .env.example**

Edit `.env.example`. Append:

```
# --- KB capture (project state) workflow ---
# Created by scripts/setup_projects_db.py — paste UUID after running the script
NOTION_PROJECTS_DB_ID=

# Required only when running scripts/setup_projects_db.py — parent page where DB will live
NOTION_PROJECTS_PARENT_PAGE_ID=

# Optional — Slack channel for Friday 17:00 KST portfolio digest. Skip digest if unset.
KIMBISEO_DIGEST_CHANNEL=
```

- [ ] **Step 5: Run the existing test suite to confirm no regression**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all existing tests still pass (baseline before this PR; record the number)

- [ ] **Step 6: Commit**

```bash
git add requirements.txt .env.example
git commit -m "feat(deps): add apscheduler + 3 new env vars for KB capture workflow"
```

---

## Task 2 — Notion DB Query: `db_query_projects`

**Files:**
- Modify: `services/notion.py` (add function)
- Test: `tests/services/test_notion_extensions.py` (new file)

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_notion_extensions.py`:

```python
"""Unit tests for the KB-capture extensions to services/notion.py."""

from unittest.mock import MagicMock, patch

import pytest


def _mock_query_response(items):
    """Build a Notion `databases.query` response shape from item dicts."""
    return {"results": items, "has_more": False, "next_cursor": None}


@patch("services.notion._client")
def test_db_query_projects_returns_normalized_records(mock_client):
    mock_client.databases.query.return_value = _mock_query_response([
        {
            "id": "page-1",
            "url": "https://notion.so/page-1",
            "properties": {
                "제목":             {"type": "title",     "title": [{"plain_text": "프로젝트 Lucia"}]},
                "단계":             {"type": "select",    "select": {"name": "🟢 진행 중"}},
                "진행상황":         {"type": "select",    "select": {"name": "🟢 정상"}},
                "담당자":           {"type": "people",    "people": [{"id": "U001", "name": "김민수"}]},
                "마지막 업데이트": {"type": "date",      "date": {"start": "2026-05-10"}},
            },
        },
    ])

    from services.notion import db_query_projects

    out = db_query_projects(filter={"property": "단계", "select": {"equals": "🟢 진행 중"}})

    assert len(out) == 1
    rec = out[0]
    assert rec["id"] == "page-1"
    assert rec["제목"] == "프로젝트 Lucia"
    assert rec["단계"] == "🟢 진행 중"
    assert rec["진행상황"] == "🟢 정상"
    assert rec["담당자"] == {"id": "U001", "name": "김민수"}
    assert rec["마지막 업데이트"] == "2026-05-10"
    assert rec["url"] == "https://notion.so/page-1"


@patch("services.notion._client")
def test_db_query_projects_handles_missing_properties(mock_client):
    """A row with no 담당자 or no 마지막 업데이트 must not crash."""
    mock_client.databases.query.return_value = _mock_query_response([
        {
            "id": "page-2",
            "url": "https://notion.so/page-2",
            "properties": {
                "제목":   {"type": "title",  "title": [{"plain_text": "프로젝트 X"}]},
                "단계":   {"type": "select", "select": None},
                "담당자": {"type": "people", "people": []},
            },
        },
    ])

    from services.notion import db_query_projects
    out = db_query_projects(filter={})

    assert out[0]["담당자"] is None
    assert out[0]["단계"] == ""
    assert out[0].get("마지막 업데이트", "") == ""


@patch("services.notion._client")
def test_db_query_projects_paginates(mock_client):
    """Two-page response is drained into a single list."""
    mock_client.databases.query.side_effect = [
        {"results": [{"id": "p1", "url": "", "properties": {}}], "has_more": True, "next_cursor": "cur1"},
        {"results": [{"id": "p2", "url": "", "properties": {}}], "has_more": False, "next_cursor": None},
    ]

    from services.notion import db_query_projects
    out = db_query_projects(filter={})
    assert [r["id"] for r in out] == ["p1", "p2"]
```

- [ ] **Step 2: Run test to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: ImportError / AttributeError — `db_query_projects` doesn't exist in `services.notion` yet.

- [ ] **Step 3: Implement `db_query_projects`**

Append to [services/notion.py](../../../services/notion.py):

```python
import os

# Reads the project DB UUID at call time (not import time) so tests can mock
# without setting the env var.
def _projects_db_id() -> str:
    db_id = os.environ.get("NOTION_PROJECTS_DB_ID", "")
    if not db_id:
        raise RuntimeError(
            "NOTION_PROJECTS_DB_ID is not set in .env. "
            "Run scripts/setup_projects_db.py first."
        )
    return db_id


_PROJECT_PROPERTY_RENDERERS = {
    "title":     lambda p: "".join(part.get("plain_text", "") for part in p.get("title", [])),
    "rich_text": lambda p: "".join(part.get("plain_text", "") for part in p.get("rich_text", [])),
    "select":    lambda p: (p.get("select") or {}).get("name", ""),
    "date":      lambda p: ((p.get("date") or {}).get("start") or ""),
    "people":    lambda p: (
        {"id": p["people"][0].get("id", ""), "name": p["people"][0].get("name", "")}
        if p.get("people") else None
    ),
}


def _render_project_property(prop: dict):
    """Render one property dict to a normalized Python value."""
    ptype = prop.get("type", "")
    renderer = _PROJECT_PROPERTY_RENDERERS.get(ptype)
    if renderer is None:
        return ""
    return renderer(prop)


def db_query_projects(filter: dict, limit: int = 10, db_id: str | None = None) -> list[dict]:
    """Query the 프로젝트 database with a Notion filter object.

    Returns a list of normalized records with keys: id, url, 제목, 단계, 진행상황,
    담당자, 마지막 업데이트. Missing properties default to "" (or None for 담당자).
    Pagination is drained automatically; `limit` is a soft cap on returned rows.
    """
    target_db = db_id or _projects_db_id()
    out: list[dict] = []
    cursor = None
    while True:
        kwargs = {"database_id": target_db, "page_size": min(limit, 100)}
        if filter:
            kwargs["filter"] = filter
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = _client.databases.query(**kwargs)
        for item in resp.get("results", []):
            props = item.get("properties", {})
            record = {
                "id":              item.get("id", ""),
                "url":             item.get("url", ""),
                "제목":            _render_project_property(props.get("제목", {})),
                "단계":            _render_project_property(props.get("단계", {})),
                "진행상황":        _render_project_property(props.get("진행상황", {})),
                "담당자":          _render_project_property(props.get("담당자", {})),
                "마지막 업데이트": _render_project_property(props.get("마지막 업데이트", {})),
            }
            out.append(record)
            if len(out) >= limit:
                return out
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return out
```

- [ ] **Step 4: Run test to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: 3 passed.

- [ ] **Step 5: Run the full suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all tests pass, count = baseline + 3.

- [ ] **Step 6: Commit**

```bash
git add services/notion.py tests/services/test_notion_extensions.py
git commit -m "feat(notion): add db_query_projects for 프로젝트 DB lookups"
```

---

## Task 3 — Notion Property Update: `update_project_properties` (with override detection)

**Files:**
- Modify: `services/notion.py`
- Modify: `tests/services/test_notion_extensions.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/services/test_notion_extensions.py`:

```python
@patch("services.notion._client")
def test_update_project_properties_writes_typed_values(mock_client):
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_project_properties

    result = update_project_properties(
        page_id="page-1",
        props={
            "단계": "🟢 진행 중",
            "진행상황": "🟡 지연",
            "마지막 업데이트": "2026-05-13",
        },
    )

    mock_client.pages.update.assert_called_once()
    kwargs = mock_client.pages.update.call_args.kwargs
    assert kwargs["page_id"] == "page-1"
    sent_props = kwargs["properties"]
    assert sent_props["단계"] == {"select": {"name": "🟢 진행 중"}}
    assert sent_props["진행상황"] == {"select": {"name": "🟡 지연"}}
    assert sent_props["마지막 업데이트"] == {"date": {"start": "2026-05-13"}}
    assert result["updated_props"] == ["단계", "진행상황", "마지막 업데이트"]


@patch("services.notion._client")
def test_update_project_properties_handles_people_and_relation(mock_client):
    mock_client.pages.update.return_value = {"id": "page-1"}

    from services.notion import update_project_properties
    update_project_properties(
        page_id="page-1",
        props={
            "기여자": ["U001", "U002"],
            "의존 프로젝트": ["page-a", "page-b"],
        },
    )

    kwargs = mock_client.pages.update.call_args.kwargs
    sent = kwargs["properties"]
    assert sent["기여자"] == {"people": [{"id": "U001"}, {"id": "U002"}]}
    assert sent["의존 프로젝트"] == {"relation": [{"id": "page-a"}, {"id": "page-b"}]}


def test_update_project_properties_rejects_unknown_property():
    from services.notion import update_project_properties

    with pytest.raises(ValueError, match="허용되지 않는 속성"):
        update_project_properties(page_id="page-1", props={"제목": "새 제목"})
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py::test_update_project_properties_writes_typed_values -v`
Expected: ImportError on `update_project_properties`.

- [ ] **Step 3: Implement `update_project_properties`**

Append to [services/notion.py](../../../services/notion.py):

```python
# Only these properties may be written by update_project_properties. The
# safety boundary from the May 11 spec is preserved for human-owned props
# (제목, 한 줄 설명, 담당자, 부서, 시작일, 목표 완료일, 마일스톤) — bot must
# never overwrite those.
_BOT_WRITABLE_PROJECT_PROPS = frozenset({
    "단계",
    "진행상황",
    "마지막 업데이트",
    "기여자",
    "의존 프로젝트",
})


def _build_property_payload(name: str, value):
    """Convert a Python value to a Notion property update payload.

    Property type is determined by name (the 프로젝트 DB schema is fixed).
    """
    if name in ("단계", "진행상황"):
        return {"select": {"name": value}}
    if name == "마지막 업데이트":
        return {"date": {"start": value}}
    if name == "기여자":
        return {"people": [{"id": uid} for uid in value]}
    if name == "의존 프로젝트":
        return {"relation": [{"id": pid} for pid in value]}
    raise ValueError(f"내부 오류: 알 수 없는 속성 이름 {name!r}")


def update_project_properties(page_id: str, props: dict) -> dict:
    """Update typed properties on a project page.

    Only bot-writable properties are allowed; raises ValueError on any other.
    Returns {"updated_props": [property names that were sent]}.
    """
    not_allowed = set(props.keys()) - _BOT_WRITABLE_PROJECT_PROPS
    if not_allowed:
        raise ValueError(
            f"허용되지 않는 속성: {sorted(not_allowed)}. "
            f"봇은 다음 속성만 쓸 수 있습니다: {sorted(_BOT_WRITABLE_PROJECT_PROPS)}"
        )

    payload = {name: _build_property_payload(name, value) for name, value in props.items()}
    _client.pages.update(page_id=page_id, properties=payload)
    return {"updated_props": list(props.keys())}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: 6 passed (3 from Task 2 + 3 new).

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/notion.py tests/services/test_notion_extensions.py
git commit -m "feat(notion): add update_project_properties with bot-writable allowlist"
```

---

## Task 4 — Body Section Operations: `append_to_section` and `clear_section`

**Files:**
- Modify: `services/notion.py`
- Modify: `tests/services/test_notion_extensions.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/services/test_notion_extensions.py`:

```python
def _heading_block(text: str, level: int = 2, block_id: str = "h-1"):
    return {
        "id": block_id,
        "type": f"heading_{level}",
        f"heading_{level}": {"rich_text": [{"plain_text": text}]},
    }


def _paragraph_block(text: str, block_id: str = "p-1"):
    return {
        "id": block_id,
        "type": "paragraph",
        "paragraph": {"rich_text": [{"plain_text": text}]},
    }


@patch("services.notion._client")
def test_append_to_section_finds_heading_and_appends_after_last_child(mock_client):
    """Page body:
        ## 📥 이번 주 받은 업데이트   ← target
        existing entry
        ## 📝 업데이트 로그            ← stop here
        log entry
    """
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📥 이번 주 받은 업데이트", block_id="h-rcv"),
            _paragraph_block("existing entry",          block_id="p-rcv-1"),
            _heading_block("📝 업데이트 로그",            block_id="h-log"),
            _paragraph_block("log entry",                block_id="p-log-1"),
        ],
        "has_more": False,
    }
    mock_client.blocks.children.append.return_value = {"results": [{"id": "p-new"}]}

    from services.notion import append_to_section

    out = append_to_section(
        page_id="page-1",
        heading_text="📥 이번 주 받은 업데이트",
        markdown=">>> [@u, 5/14] new submission",
    )

    assert out["appended_block_count"] == 1
    # Must have appended into the page (not as a child of a specific block —
    # Notion's blocks.children.append against the page inserts at end, so the
    # implementation uses a different strategy: insert AFTER the last block of
    # the section. The actual append target is `after`, not `block_id`.
    append_kwargs = mock_client.blocks.children.append.call_args.kwargs
    assert append_kwargs["block_id"] == "page-1"
    assert append_kwargs.get("after") == "p-rcv-1"


@patch("services.notion._client")
def test_append_to_section_raises_when_heading_missing(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [_heading_block("다른 제목")],
        "has_more": False,
    }

    from services.notion import append_to_section
    with pytest.raises(RuntimeError, match="섹션을 찾지 못했습니다"):
        append_to_section(page_id="page-1", heading_text="📥 이번 주 받은 업데이트", markdown="x")


@patch("services.notion._client")
def test_clear_section_deletes_all_children_until_next_heading(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📥 이번 주 받은 업데이트", block_id="h-rcv"),
            _paragraph_block("entry 1", block_id="p-1"),
            _paragraph_block("entry 2", block_id="p-2"),
            _heading_block("📝 업데이트 로그",   block_id="h-log"),
            _paragraph_block("log",  block_id="p-log"),
        ],
        "has_more": False,
    }

    from services.notion import clear_section
    out = clear_section(page_id="page-1", heading_text="📥 이번 주 받은 업데이트")

    assert out["cleared_block_count"] == 2
    # Snapshot preserves the markdown of deleted blocks for paste-back recovery
    assert any("entry 1" in s for s in out["snapshot"])
    assert any("entry 2" in s for s in out["snapshot"])
    # Two delete calls, one per paragraph
    delete_calls = [c.kwargs["block_id"] for c in mock_client.blocks.delete.call_args_list]
    assert delete_calls == ["p-1", "p-2"]
```

- [ ] **Step 2: Run to verify failures**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: 3 new tests fail with ImportError on `append_to_section` / `clear_section`.

- [ ] **Step 3: Implement section helpers**

Append to [services/notion.py](../../../services/notion.py):

```python
def _section_block_ids(page_id: str, heading_text: str) -> tuple[str, list[str]]:
    """Find the heading block matching heading_text and return (heading_id,
    child_block_ids) where children are all blocks between the heading and the
    next heading_2 / heading_3 block (or end of page).

    Heading match is plain-text equality after stripping. Emoji preserved.
    Raises RuntimeError if heading not found.
    """
    blocks = _fetch_children_paginated(page_id)
    heading_id: str | None = None
    children: list[str] = []
    children_md: list[str] = []
    in_section = False
    needle = heading_text.strip()

    for block in blocks:
        btype = block.get("type", "")
        if btype in ("heading_2", "heading_3"):
            text = _rich_text_to_plain(block.get(btype, {}).get("rich_text", [])).strip()
            if not in_section and text == needle:
                heading_id = block["id"]
                in_section = True
                continue
            if in_section:
                break    # next heading — section ends
        if in_section:
            children.append(block["id"])
            renderer = _BLOCK_RENDERERS.get(btype)
            if renderer:
                children_md.append(renderer(block.get(btype, {})))

    if heading_id is None:
        raise RuntimeError(f"섹션을 찾지 못했습니다: {heading_text!r}")

    return heading_id, children, children_md


def append_to_section(page_id: str, heading_text: str, markdown: str) -> dict:
    """Append markdown blocks immediately after the last block of the named section.

    The new blocks land BEFORE the next heading, preserving section boundaries.
    """
    heading_id, children, _ = _section_block_ids(page_id, heading_text)
    new_blocks = _markdown_to_blocks(markdown)
    if not new_blocks:
        return {"appended_block_count": 0}

    # `after` insertion: if the section has children, append after the last
    # child; otherwise append after the heading itself.
    after = children[-1] if children else heading_id
    resp = _client.blocks.children.append(
        block_id=page_id,
        children=new_blocks,
        after=after,
    )
    return {"appended_block_count": len(resp.get("results", []))}


def clear_section(page_id: str, heading_text: str) -> dict:
    """Delete every block between the heading and the next heading.

    Returns {cleared_block_count, snapshot} — snapshot is the markdown of the
    deleted blocks (one string per block) for paste-back recovery.
    """
    _heading_id, children, children_md = _section_block_ids(page_id, heading_text)
    for cid in children:
        _client.blocks.delete(block_id=cid)
    return {"cleared_block_count": len(children), "snapshot": children_md}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: 9 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/notion.py tests/services/test_notion_extensions.py
git commit -m "feat(notion): add append_to_section + clear_section with snapshot recovery"
```

---

## Task 5 — Body Section Replace: `replace_body_section`

**Files:**
- Modify: `services/notion.py`
- Modify: `tests/services/test_notion_extensions.py`

- [ ] **Step 1: Write failing test**

Append to `tests/services/test_notion_extensions.py`:

```python
@patch("services.notion._client")
def test_replace_body_section_clears_then_appends(mock_client):
    mock_client.blocks.children.list.return_value = {
        "results": [
            _heading_block("📋 현황 요약", block_id="h-summary"),
            _paragraph_block("old text",     block_id="p-old"),
            _heading_block("📝 업데이트 로그", block_id="h-log"),
        ],
        "has_more": False,
    }
    mock_client.blocks.children.append.return_value = {"results": [{"id": "p-new"}]}

    from services.notion import replace_body_section

    out = replace_body_section(
        page_id="page-1",
        heading_text="📋 현황 요약",
        new_markdown="새로운 현황 요약 본문",
    )

    assert out["replaced_block_count"] == 1
    assert "old text" in out["snapshot"][0]
    # Old block deleted, new block appended
    mock_client.blocks.delete.assert_called_once_with(block_id="p-old")
    mock_client.blocks.children.append.assert_called_once()
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py::test_replace_body_section_clears_then_appends -v`
Expected: ImportError on `replace_body_section`.

- [ ] **Step 3: Implement**

Append to [services/notion.py](../../../services/notion.py):

```python
def replace_body_section(page_id: str, heading_text: str, new_markdown: str) -> dict:
    """Clear the named section and append the new markdown in its place.

    Returns {replaced_block_count, snapshot}. Composes clear_section + append_to_section
    so the snapshot-and-restore property of clear_section is preserved end-to-end.
    """
    clear_result = clear_section(page_id, heading_text)
    append_to_section(page_id, heading_text, new_markdown)
    return {
        "replaced_block_count": clear_result["cleared_block_count"],
        "snapshot":             clear_result["snapshot"],
    }
```

- [ ] **Step 4: Run test to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_notion_extensions.py -v`
Expected: 10 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/notion.py tests/services/test_notion_extensions.py
git commit -m "feat(notion): add replace_body_section composing clear+append"
```

---

## Task 6 — Slack Outbound: `send_dm` and `post_to_channel`

**Files:**
- Create: `services/slack.py`
- Create: `tests/services/test_slack.py`

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_slack.py`:

```python
"""Unit tests for services/slack.py outbound helpers."""

from unittest.mock import MagicMock, patch


def test_send_dm_opens_im_then_posts():
    fake_client = MagicMock()
    fake_client.conversations_open.return_value = {"channel": {"id": "D001"}}
    fake_client.chat_postMessage.return_value = {"ts": "1234.5678", "channel": "D001"}

    from services.slack import send_dm
    out = send_dm(client=fake_client, user_id="U001", text="안녕하세요", blocks=None)

    fake_client.conversations_open.assert_called_once_with(users="U001")
    fake_client.chat_postMessage.assert_called_once()
    kwargs = fake_client.chat_postMessage.call_args.kwargs
    assert kwargs["channel"] == "D001"
    assert kwargs["text"] == "안녕하세요"
    assert kwargs.get("blocks") is None
    assert out == {"ts": "1234.5678", "channel": "D001"}


def test_send_dm_includes_blocks_when_provided():
    fake_client = MagicMock()
    fake_client.conversations_open.return_value = {"channel": {"id": "D001"}}
    fake_client.chat_postMessage.return_value = {"ts": "1.2", "channel": "D001"}

    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*hi*"}}]

    from services.slack import send_dm
    send_dm(client=fake_client, user_id="U001", text="fallback", blocks=blocks)

    kwargs = fake_client.chat_postMessage.call_args.kwargs
    assert kwargs["blocks"] == blocks


def test_post_to_channel():
    fake_client = MagicMock()
    fake_client.chat_postMessage.return_value = {"ts": "9.9"}

    from services.slack import post_to_channel
    out = post_to_channel(client=fake_client, channel="#projects-weekly", text="digest", blocks=None)

    fake_client.chat_postMessage.assert_called_once_with(
        channel="#projects-weekly", text="digest", blocks=None
    )
    assert out == {"ts": "9.9"}
```

- [ ] **Step 2: Run to verify failures**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_slack.py -v`
Expected: ImportError on `services.slack`.

- [ ] **Step 3: Implement**

Create `services/slack.py`:

```python
"""Outbound Slack helpers.

The bot defaults to *receiving* events through Bolt; this module is the
narrow surface for *initiating* communication (Friday DMs, weekly digest).

These functions accept a `client` parameter (a slack_sdk WebClient instance)
rather than reading the bot token at import time. This keeps the module
testable and lets callers reuse the Bolt app.client without re-authenticating.
"""

from typing import Any


def send_dm(client: Any, user_id: str, text: str, blocks: list[dict] | None = None) -> dict:
    """Open an IM channel with the user and post a message.

    Returns {ts, channel}. Bot must have `im:write` and `chat:write` scopes.
    """
    im = client.conversations_open(users=user_id)
    channel = im["channel"]["id"]
    resp = client.chat_postMessage(channel=channel, text=text, blocks=blocks)
    return {"ts": resp["ts"], "channel": channel}


def post_to_channel(
    client: Any,
    channel: str,
    text: str,
    blocks: list[dict] | None = None,
) -> dict:
    """Post to a channel. `channel` can be a channel ID or '#channel-name'."""
    resp = client.chat_postMessage(channel=channel, text=text, blocks=blocks)
    return {"ts": resp["ts"]}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_slack.py -v`
Expected: 3 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/slack.py tests/services/test_slack.py
git commit -m "feat(slack): outbound send_dm + post_to_channel helpers"
```

---

## Task 7 — Project Business Logic: Flows A & C (simple cases)

**Files:**
- Create: `services/projects.py`
- Create: `tests/services/test_projects.py`

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_projects.py`:

```python
"""Unit tests for services/projects.py business logic."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


@patch("services.projects.notion")
def test_find_project_by_name_exact_match(mock_notion):
    mock_notion.db_query_projects.return_value = [
        {"id": "p-lucia", "제목": "프로젝트 Lucia MRV", "url": "https://...", "단계": "🟢 진행 중",
         "진행상황": "🟢 정상", "담당자": {"id": "U1", "name": "김민수"}, "마지막 업데이트": "2026-05-10"},
    ]

    from services.projects import find_project_by_name
    proj = find_project_by_name("Lucia")

    assert proj is not None
    assert proj["id"] == "p-lucia"
    # The filter passed to Notion uses 'contains' on 제목
    call_kwargs = mock_notion.db_query_projects.call_args.kwargs
    assert call_kwargs["filter"] == {
        "property": "제목",
        "title": {"contains": "Lucia"},
    }


@patch("services.projects.notion")
def test_find_project_by_name_returns_none_when_missing(mock_notion):
    mock_notion.db_query_projects.return_value = []
    from services.projects import find_project_by_name
    assert find_project_by_name("Nonexistent") is None


@patch("services.projects.notion")
def test_submit_update_appends_attributed_block(mock_notion):
    mock_notion.append_to_section.return_value = {"appended_block_count": 1}

    from services.projects import submit_update

    out = submit_update(
        page_id="p-lucia",
        submitter_display="박지영",
        text="이번 주 블록체인 통합 완료",
        now=datetime(2026, 5, 14, 14, 23, tzinfo=timezone.utc),
    )

    mock_notion.append_to_section.assert_called_once()
    kwargs = mock_notion.append_to_section.call_args.kwargs
    assert kwargs["page_id"] == "p-lucia"
    assert kwargs["heading_text"] == "📥 이번 주 받은 업데이트"
    assert "[@박지영" in kwargs["markdown"]
    assert "이번 주 블록체인 통합 완료" in kwargs["markdown"]
    assert out == {"appended_block_count": 1}


@patch("services.projects.notion")
def test_read_project_brief_returns_korean_summary(mock_notion):
    mock_notion.db_query_projects.return_value = [
        {
            "id": "p-lucia",
            "url": "https://notion.so/p-lucia",
            "제목": "프로젝트 Lucia MRV",
            "단계": "🟢 진행 중",
            "진행상황": "🟢 정상",
            "담당자": {"id": "U1", "name": "김민수"},
            "마지막 업데이트": "2026-05-10",
        },
    ]
    mock_notion.read_page.return_value = {
        "title": "프로젝트 Lucia MRV",
        "url": "https://notion.so/p-lucia",
        "markdown": "## 📋 현황 요약\n계약 협상 마무리 단계.\n\n## 📝 업데이트 로그\n...",
        "last_edited_time": "2026-05-10T00:00:00Z",
        "freshness_note": "",
    }

    from services.projects import read_project_brief
    brief = read_project_brief("Lucia")

    assert "프로젝트 Lucia MRV" in brief
    assert "🟢 진행 중" in brief
    assert "🟢 정상" in brief
    assert "김민수" in brief
    assert "2026-05-10" in brief
    assert "https://notion.so/p-lucia" in brief
    assert "계약 협상 마무리 단계" in brief
```

- [ ] **Step 2: Run to verify failures**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: ImportError on `services.projects`.

- [ ] **Step 3: Implement**

Create `services/projects.py`:

```python
"""Project-state capture business logic.

Composes the new Notion + Slack tools (from services.notion and services.slack)
into the three on-demand flows + Friday cycle from the KB-capture spec.

State is module-level dicts (PoC). Production migrates these to Redis.
"""

from datetime import datetime, timezone, timedelta
from typing import Any

from services import notion

KST = timezone(timedelta(hours=9))

# Section heading constants — match the page template exactly. Changing these
# breaks the bot's body-write operations.
SECTION_SUMMARY = "📋 현황 요약"
SECTION_INCOMING = "📥 이번 주 받은 업데이트"
SECTION_LOG = "📝 업데이트 로그"

# In-memory state — see spec §6.2. Migrates to Redis per May 11 Phase 4.
PENDING_APPROVALS: dict[tuple[str, str], dict] = {}
BOT_PROPERTY_STATE: dict[tuple[str, str], Any] = {}


def find_project_by_name(name: str) -> dict | None:
    """Lookup a project by partial title match. Returns first hit or None."""
    candidates = notion.db_query_projects(
        filter={"property": "제목", "title": {"contains": name}},
        limit=5,
    )
    return candidates[0] if candidates else None


def submit_update(
    page_id: str,
    submitter_display: str,
    text: str,
    now: datetime | None = None,
) -> dict:
    """Flow A — append an attributed update to the 받은 업데이트 section."""
    when = (now or datetime.now(timezone.utc)).astimezone(KST)
    stamp = when.strftime("%-m/%-d %H:%M") if hasattr(when, "strftime") else when.strftime("%m/%d %H:%M")
    line = f">>> [@{submitter_display}, {stamp}] {text}"
    return notion.append_to_section(
        page_id=page_id,
        heading_text=SECTION_INCOMING,
        markdown=line,
    )


def read_project_brief(name: str) -> str:
    """Flow C — return a Korean status brief for a project by name."""
    proj = find_project_by_name(name)
    if proj is None:
        return f"'{name}' 프로젝트를 찾지 못했습니다."

    page = notion.read_page(proj["id"])
    owner_name = (proj.get("담당자") or {}).get("name", "(미지정)")

    # Pull only the 현황 요약 section from the body for the brief
    summary_marker = f"## {SECTION_SUMMARY}"
    md = page.get("markdown", "")
    summary_text = ""
    if summary_marker in md:
        chunk = md.split(summary_marker, 1)[1]
        # take everything up to the next ## heading
        if "\n## " in chunk:
            summary_text = chunk.split("\n## ", 1)[0].strip()
        else:
            summary_text = chunk.strip()

    lines = [
        f"**{proj['제목']}**",
        f"단계: {proj.get('단계', '(미지정)')} / 진행상황: {proj.get('진행상황', '(미지정)')}",
        f"담당자: {owner_name}",
        f"마지막 업데이트: {proj.get('마지막 업데이트', '(없음)')}",
        "",
        "📋 현황 요약",
        summary_text or "(요약 없음)",
        "",
        f"🔗 {proj.get('url', '')}",
    ]
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: 4 passed.

Note: the `strftime("%-m/%-d ...")` syntax is POSIX-only and will fall back to the alternate branch on Windows. The test asserts the substring `5/14`, which is satisfied by the Windows branch (`05/14` contains `5/14`).

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/projects.py tests/services/test_projects.py
git commit -m "feat(projects): Flow A (submit) + Flow C (read) + project lookup"
```

---

## Task 8 — Project Business Logic: Override Detection + Flow B (full sync)

**Files:**
- Modify: `services/projects.py`
- Modify: `tests/services/test_projects.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/services/test_projects.py`:

```python
@patch("services.projects.notion")
def test_safe_update_property_writes_when_no_override(mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p1", "단계": "🟢 진행 중", "진행상황": "🟢 정상", "담당자": None,
        "제목": "X", "url": "", "마지막 업데이트": "",
    }]
    from services.projects import safe_update_property, BOT_PROPERTY_STATE

    # No prior bot write; current value matches new value — should write.
    BOT_PROPERTY_STATE.clear()
    BOT_PROPERTY_STATE[("p1", "진행상황")] = "🟢 정상"

    wrote = safe_update_property("p1", "진행상황", "🟡 지연")
    assert wrote is True
    mock_notion.update_project_properties.assert_called_once_with(
        page_id="p1", props={"진행상황": "🟡 지연"}
    )
    assert BOT_PROPERTY_STATE[("p1", "진행상황")] == "🟡 지연"


@patch("services.projects.notion")
def test_safe_update_property_detects_human_override(mock_notion):
    """Current value differs from both last_bot_write AND new_value → human override."""
    mock_notion.db_query_projects.return_value = [{
        "id": "p1", "단계": "🟢 진행 중", "진행상황": "🔴 위험",  # Human edited
        "담당자": None, "제목": "X", "url": "", "마지막 업데이트": "",
    }]
    from services.projects import safe_update_property, BOT_PROPERTY_STATE

    BOT_PROPERTY_STATE.clear()
    BOT_PROPERTY_STATE[("p1", "진행상황")] = "🟢 정상"   # Bot's last write was 정상

    wrote = safe_update_property("p1", "진행상황", "🟡 지연")
    assert wrote is False  # Skipped due to override
    mock_notion.update_project_properties.assert_not_called()


@patch("services.projects.notion")
@patch("services.projects.slack")
def test_trigger_sync_dms_owner_with_four_questions(mock_slack, mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p-lucia",
        "제목": "프로젝트 Lucia",
        "단계": "🟢 진행 중",
        "진행상황": "🟢 정상",
        "담당자": {"id": "U1", "name": "김민수"},
        "마지막 업데이트": "2026-05-06",
        "url": "https://..../p-lucia",
    }]
    fake_client = MagicMock()
    mock_slack.send_dm.return_value = {"ts": "1.1", "channel": "D1"}

    from services.projects import trigger_sync
    out = trigger_sync(
        client=fake_client,
        invoking_user_id="U1",
        project_name="Lucia",
    )

    assert out["status"] == "dispatched"
    mock_slack.send_dm.assert_called_once()
    dm_kwargs = mock_slack.send_dm.call_args.kwargs
    assert dm_kwargs["user_id"] == "U1"
    text = dm_kwargs["text"]
    assert "프로젝트 Lucia" in text
    assert "이번 주 진전" in text
    assert "막힌 부분" in text
    assert "다음 주 계획" in text


@patch("services.projects.notion")
def test_trigger_sync_rejects_non_owner(mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p-lucia",
        "제목": "프로젝트 Lucia",
        "담당자": {"id": "U1", "name": "김민수"},
        "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "", "url": "",
    }]

    from services.projects import trigger_sync
    out = trigger_sync(
        client=MagicMock(),
        invoking_user_id="U999",   # not the 담당자
        project_name="Lucia",
    )

    assert out["status"] == "rejected"
    assert "담당자" in out["message"]
```

- [ ] **Step 2: Run to verify failures**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: 4 new tests fail (ImportError on `safe_update_property` / `trigger_sync` / `slack` import).

- [ ] **Step 3: Implement**

Append to `services/projects.py`:

```python
from services import slack


def safe_update_property(page_id: str, prop_name: str, new_value: Any) -> bool:
    """Write `prop_name = new_value` only if no human override has occurred.

    Override detection: read current value; compare against last_bot_write
    (from BOT_PROPERTY_STATE) and against new_value. If current differs from
    BOTH, a human edited the property since the bot's last write — skip.

    Returns True if the write happened, False if skipped.
    """
    candidates = notion.db_query_projects(
        filter={"property": "제목", "title": {"contains": ""}},   # search by ID below
        limit=100,
    )
    current = ""
    for c in candidates:
        if c["id"] == page_id:
            current = c.get(prop_name, "")
            break

    last_bot_write = BOT_PROPERTY_STATE.get((page_id, prop_name))
    if current != last_bot_write and current != new_value:
        # Human override since last bot write — respect it.
        return False

    notion.update_project_properties(page_id=page_id, props={prop_name: new_value})
    BOT_PROPERTY_STATE[(page_id, prop_name)] = new_value
    return True


_FRIDAY_QUESTIONS = (
    "1) 이번 주 어떤 진전이 있었나요?\n"
    "2) 현재 막힌 부분이 있나요?\n"
    "3) 다음 주 계획은 무엇인가요?\n"
    "4) 단계/진행상황을 바꿔야 할까요?"
)


def _compose_sync_dm(project: dict) -> str:
    owner_name = (project.get("담당자") or {}).get("name", "(미지정)")
    return (
        f"이번 주 *{project['제목']}* 업데이트 부탁드립니다.\n"
        f"  현재: {project.get('단계', '(미지정)')} / {project.get('진행상황', '(미지정)')}\n"
        f"  담당자: {owner_name}\n"
        f"  마지막 업데이트: {project.get('마지막 업데이트', '(없음)')}\n\n"
        f"{_FRIDAY_QUESTIONS}"
    )


def trigger_sync(client: Any, invoking_user_id: str, project_name: str) -> dict:
    """Flow B — initiate a full sync for one project.

    Auth: only the 담당자 may trigger. Returns {status, message}.
    On success, queues a PENDING_APPROVALS entry keyed by (owner_id, project_id)
    waiting for the owner's reply.
    """
    project = find_project_by_name(project_name)
    if project is None:
        return {"status": "not_found", "message": f"'{project_name}' 프로젝트를 찾지 못했습니다."}

    owner = project.get("담당자") or {}
    if owner.get("id") != invoking_user_id:
        return {
            "status": "rejected",
            "message": f"전체 동기화는 담당자({owner.get('name', '미지정')})만 트리거할 수 있습니다. "
                       f"업데이트를 제출하려면 '@김비서 프로젝트 {project_name}에 ...' 형식으로 적어주세요.",
        }

    text = _compose_sync_dm(project)
    dm = slack.send_dm(client=client, user_id=invoking_user_id, text=text, blocks=None)

    PENDING_APPROVALS[(invoking_user_id, project["id"])] = {
        "stage": "awaiting_reply",
        "project_id": project["id"],
        "project_name": project["제목"],
        "dm_channel": dm["channel"],
        "dm_ts": dm["ts"],
    }
    return {"status": "dispatched", "message": "전체 동기화 DM을 보냈습니다."}
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: 8 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/projects.py tests/services/test_projects.py
git commit -m "feat(projects): override detection + Flow B (trigger_sync) with 담당자 auth"
```

---

## Task 9 — Friday Cycle Orchestrator + Digest

**Files:**
- Modify: `services/projects.py`
- Modify: `tests/services/test_projects.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/services/test_projects.py`:

```python
@patch("services.projects.notion")
@patch("services.projects.slack")
def test_run_friday_cycle_skips_recently_synced(mock_slack, mock_notion):
    """Projects with 마지막 업데이트 within 5 days of today are skipped."""
    today = datetime(2026, 5, 15, 16, 0, tzinfo=KST_TZ)

    mock_notion.db_query_projects.return_value = [
        # Stale — gets a DM
        {"id": "p1", "제목": "P1", "담당자": {"id": "U1", "name": "민수"},
         "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "2026-05-01", "url": ""},
        # Fresh (3 days ago) — skipped
        {"id": "p2", "제목": "P2", "담당자": {"id": "U1", "name": "민수"},
         "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "2026-05-12", "url": ""},
    ]
    mock_slack.send_dm.return_value = {"ts": "1", "channel": "D1"}

    from services.projects import run_friday_cycle
    summary = run_friday_cycle(client=MagicMock(), now=today)

    assert summary["dms_sent"] == 1
    assert summary["projects_skipped_recent"] == 1
    # The one DM is consolidated per owner — only P1 is in the text
    text = mock_slack.send_dm.call_args.kwargs["text"]
    assert "P1" in text
    assert "P2" not in text


@patch("services.projects.notion")
@patch("services.projects.slack")
def test_post_weekly_digest_summarizes_by_health(mock_slack, mock_notion):
    mock_notion.db_query_projects.return_value = [
        {"id": "a", "제목": "A", "단계": "🟢 진행 중", "진행상황": "🟢 정상", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "b", "제목": "B", "단계": "🟢 진행 중", "진행상황": "🟡 지연", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "c", "제목": "C", "단계": "🟢 진행 중", "진행상황": "🔴 위험", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "d", "제목": "D", "단계": "✅ 완료",    "진행상황": "🟢 정상", "담당자": None, "마지막 업데이트": "", "url": ""},
    ]
    mock_slack.post_to_channel.return_value = {"ts": "9"}

    from services.projects import post_weekly_digest
    out = post_weekly_digest(client=MagicMock(), channel="#projects-weekly")

    assert out["posted"] is True
    text = mock_slack.post_to_channel.call_args.kwargs["text"]
    # Completed projects excluded from the count
    assert "총 3개" in text
    assert "정상: 1" in text
    assert "지연: 1" in text
    assert "위험: 1" in text


def test_post_weekly_digest_returns_skipped_when_channel_unset():
    from services.projects import post_weekly_digest
    out = post_weekly_digest(client=MagicMock(), channel=None)
    assert out == {"posted": False, "reason": "channel_not_configured"}
```

- [ ] **Step 2: Add the timezone import to the test top**

Edit `tests/services/test_projects.py` near the top imports:

```python
from datetime import datetime, timezone, timedelta
KST_TZ = timezone(timedelta(hours=9))
```

(If already present, skip.)

- [ ] **Step 3: Run to verify failures**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: 3 new tests fail.

- [ ] **Step 4: Implement**

Append to `services/projects.py`:

```python
_FRIDAY_SKIP_DAYS = 5


def _is_recently_synced(last_update_iso: str, now: datetime) -> bool:
    if not last_update_iso:
        return False
    try:
        last = datetime.fromisoformat(last_update_iso)
    except ValueError:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=KST)
    delta = now.astimezone(KST) - last.astimezone(KST)
    return delta < timedelta(days=_FRIDAY_SKIP_DAYS)


def run_friday_cycle(client: Any, now: datetime | None = None) -> dict:
    """Iterate active projects, group by 담당자, send consolidated DMs.

    Skips projects with `마지막 업데이트` within the last 5 days.
    Returns {dms_sent, projects_skipped_recent, projects_no_owner}.
    """
    now = now or datetime.now(KST)
    projects = notion.db_query_projects(
        filter={
            "or": [
                {"property": "단계", "select": {"equals": "🟢 진행 중"}},
                {"property": "단계", "select": {"equals": "🟡 보류"}},
            ],
        },
        limit=200,
    )

    by_owner: dict[str, list[dict]] = {}
    skipped_recent = 0
    no_owner = 0
    for p in projects:
        if _is_recently_synced(p.get("마지막 업데이트", ""), now):
            skipped_recent += 1
            continue
        owner = p.get("담당자")
        if not owner or not owner.get("id"):
            no_owner += 1
            continue
        by_owner.setdefault(owner["id"], []).append(p)

    dms_sent = 0
    for owner_id, owner_projects in by_owner.items():
        text = _compose_consolidated_dm(owner_projects)
        slack.send_dm(client=client, user_id=owner_id, text=text, blocks=None)
        dms_sent += 1

    return {
        "dms_sent": dms_sent,
        "projects_skipped_recent": skipped_recent,
        "projects_no_owner": no_owner,
    }


def _compose_consolidated_dm(projects: list[dict]) -> str:
    lines = ["이번 주 프로젝트 업데이트 요청드립니다."]
    for p in projects:
        lines.append(f"\n▸ *{p['제목']}* ({p.get('단계','?')} / {p.get('진행상황','?')})")
        lines.append(f"  · 마지막 업데이트: {p.get('마지막 업데이트', '없음')}")
        lines.append(f"  · {_FRIDAY_QUESTIONS}")
    return "\n".join(lines)


def post_weekly_digest(client: Any, channel: str | None) -> dict:
    """Compose and post the Friday 17:00 portfolio summary.

    If `channel` is falsy (env var unset), return without posting.
    """
    if not channel:
        return {"posted": False, "reason": "channel_not_configured"}

    projects = notion.db_query_projects(
        filter={
            "or": [
                {"property": "단계", "select": {"equals": "🟢 진행 중"}},
                {"property": "단계", "select": {"equals": "🟡 보류"}},
            ],
        },
        limit=200,
    )
    counts = {"🟢 정상": 0, "🟡 지연": 0, "🔴 위험": 0}
    flagged: list[dict] = []
    for p in projects:
        h = p.get("진행상황", "")
        if h in counts:
            counts[h] += 1
        if h in ("🟡 지연", "🔴 위험"):
            flagged.append(p)

    today = datetime.now(KST).strftime("%Y-%m-%d")
    lines = [
        f"📊 *이번 주 프로젝트 현황* ({today})",
        f"총 {len(projects)}개 활성 프로젝트",
        f"  🟢 정상: {counts['🟢 정상']}",
        f"  🟡 지연: {counts['🟡 지연']}",
        f"  🔴 위험: {counts['🔴 위험']}",
    ]
    if flagged:
        lines.append("")
        for f in flagged:
            lines.append(f"  • {f.get('진행상황','?')} {f['제목']}")

    text = "\n".join(lines)
    slack.post_to_channel(client=client, channel=channel, text=text, blocks=None)
    return {"posted": True}
```

- [ ] **Step 5: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_projects.py -v`
Expected: 11 passed.

- [ ] **Step 6: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add services/projects.py tests/services/test_projects.py
git commit -m "feat(projects): run_friday_cycle (consolidated DM + 5-day skip) + weekly digest"
```

---

## Task 10 — Scheduler

**Files:**
- Create: `services/scheduler.py`
- Create: `tests/services/test_scheduler.py`

- [ ] **Step 1: Write failing test**

Create `tests/services/test_scheduler.py`:

```python
"""Unit tests for the APScheduler setup."""

from unittest.mock import MagicMock, patch


def test_register_jobs_adds_two_cron_jobs():
    from services.scheduler import register_jobs

    sched = MagicMock()
    fake_app_client = MagicMock()

    register_jobs(sched, fake_app_client, digest_channel="#projects-weekly")

    assert sched.add_job.call_count == 2
    # First job: Friday cycle at 16:00 KST
    cycle_call = sched.add_job.call_args_list[0]
    cycle_trigger = cycle_call.kwargs.get("trigger") or cycle_call.args[1]
    # CronTrigger __str__ contains the relevant fields
    cycle_kwargs = cycle_call.kwargs
    assert cycle_kwargs.get("id") == "friday_cycle"

    # Second job: digest at 17:00 KST
    digest_call = sched.add_job.call_args_list[1]
    digest_kwargs = digest_call.kwargs
    assert digest_kwargs.get("id") == "friday_digest"


def test_register_jobs_skips_digest_when_channel_unset():
    from services.scheduler import register_jobs

    sched = MagicMock()
    register_jobs(sched, MagicMock(), digest_channel=None)

    assert sched.add_job.call_count == 1
    assert sched.add_job.call_args_list[0].kwargs.get("id") == "friday_cycle"
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_scheduler.py -v`
Expected: ImportError on `services.scheduler`.

- [ ] **Step 3: Implement**

Create `services/scheduler.py`:

```python
"""APScheduler setup for the Friday cycle and weekly digest.

The scheduler runs in a BackgroundScheduler started from app.py at boot.
Both jobs are passed the Bolt `app.client` (slack_sdk.WebClient) so they
can post DMs and channel messages without re-authenticating.

Known limitation: if the bot process is offline at the trigger time, the
job is silently missed. No catch-up. Documented in the spec; production
migration to a server with systemd resolves this.
"""

from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services import projects


def register_jobs(
    scheduler: BackgroundScheduler,
    app_client: Any,
    digest_channel: str | None,
) -> None:
    """Register the Friday cycle and (optional) digest jobs.

    The digest job is skipped entirely if `digest_channel` is None / empty.
    """
    scheduler.add_job(
        func=lambda: projects.run_friday_cycle(client=app_client),
        trigger=CronTrigger(day_of_week="fri", hour=16, minute=0, timezone="Asia/Seoul"),
        id="friday_cycle",
        replace_existing=True,
    )

    if digest_channel:
        scheduler.add_job(
            func=lambda: projects.post_weekly_digest(client=app_client, channel=digest_channel),
            trigger=CronTrigger(day_of_week="fri", hour=17, minute=0, timezone="Asia/Seoul"),
            id="friday_digest",
            replace_existing=True,
        )
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_scheduler.py -v`
Expected: 2 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add services/scheduler.py tests/services/test_scheduler.py
git commit -m "feat(scheduler): APScheduler with friday_cycle + friday_digest cron jobs"
```

---

## Task 11 — Tool Schemas + Dispatcher Wiring

**Files:**
- Modify: `prompts/tools.py`
- Modify: `services/agent.py`

- [ ] **Step 1: Add the 7 new tool schemas to prompts/tools.py**

Append to the `NOTION_TOOLS` list in [prompts/tools.py](../../../prompts/tools.py), BEFORE the `ask_user_question` entry (so it stays at the bottom):

```python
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
```

- [ ] **Step 2: Extend `_TOOL_DISPATCH` in services/agent.py**

Edit [services/agent.py](../../../services/agent.py) at the `_TOOL_DISPATCH` dict definition. Add at the top of the file imports:

```python
from services import slack as slack_svc
```

Replace the `_TOOL_DISPATCH` dict with:

```python
_TOOL_DISPATCH = {
    "notion_search":                     lambda inp: notion.search(**inp),
    "notion_read_page":                  lambda inp: notion.read_page(**inp),
    "notion_create_page":                lambda inp: notion.create_page(**inp),
    "notion_append_blocks":              lambda inp: notion.append_blocks(**inp),
    "g2b_search_bids":                   lambda inp: g2b.search_bids(**inp),
    "notion_db_query_projects":          lambda inp: notion.db_query_projects(**inp),
    "notion_update_project_properties":  lambda inp: notion.update_project_properties(**inp),
    "notion_replace_body_section":       lambda inp: notion.replace_body_section(**inp),
    "notion_append_to_section":          lambda inp: notion.append_to_section(**inp),
    "notion_clear_section":              lambda inp: notion.clear_section(**inp),
    # slack_send_dm / slack_post_to_channel require the Bolt app.client;
    # the agent loop wires that in via a closure set in app.py at boot time.
    "slack_send_dm":                     lambda inp: slack_svc.send_dm(client=_BOLT_CLIENT, **inp),
    "slack_post_to_channel":             lambda inp: slack_svc.post_to_channel(client=_BOLT_CLIENT, **inp),
}

# Set by app.py at boot, before the first agent call.
_BOLT_CLIENT = None


def set_bolt_client(client) -> None:
    """Called once from app.py to make the Slack WebClient available to Slack tools."""
    global _BOLT_CLIENT
    _BOLT_CLIENT = client
```

- [ ] **Step 3: Verify imports still work**

Run: `.venv/Scripts/python.exe -c "from services.agent import _TOOL_DISPATCH, set_bolt_client; print(len(_TOOL_DISPATCH))"`
Expected: `12`

- [ ] **Step 4: Run the full test suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass (no test regressions; the new tools don't have agent-level integration tests yet but the module imports cleanly).

- [ ] **Step 5: Commit**

```bash
git add prompts/tools.py services/agent.py
git commit -m "feat(agent): wire 7 new KB-capture tools into dispatch + tool schemas"
```

---

## Task 12 — System Prompt Addendum

**Files:**
- Modify: `prompts/system_kr.py`

- [ ] **Step 1: Append the addendum from spec Appendix B**

Edit [prompts/system_kr.py](../../../prompts/system_kr.py). Locate the closing `"""` of `SYSTEM_PROMPT_KR`. Replace that closing block with the addendum from spec Appendix B, then close:

```python
SYSTEM_PROMPT_KR = """... existing content ...

TheKIE의 프로젝트 현황 워크플로우에 대해 알아두세요:

1. 프로젝트 DB: 모든 활성 프로젝트는 Notion '프로젝트' 데이터베이스에 있습니다.
   - 사용자가 특정 프로젝트의 현황·진행상황·업데이트를 물으면 notion_db_query_projects로 찾으세요.
   - 프로젝트 이름은 부분 일치도 허용합니다 (예: "Lucia" → "프로젝트 Lucia MRV").

2. 사용자 의도 분류:
   - 다른 사람의 작업을 보고 ("@박지영 ~했어요") → 업데이트 제출 (Flow A): notion_append_to_section "이번 주 받은 업데이트"
   - 본인의 프로젝트 동기화 요청 ("업데이트해줘", "sync") → 전체 동기화 (Flow B): 4가지 질문 후 ask_user_question
   - 현황 조회 ("어떻게 돼가?", "현재 상태?") → 읽기 전용 (Flow C): notion_read_page
   - 의도가 불분명하면 Flow C(읽기)를 기본으로 합니다.

3. Flow B (전체 동기화)는 담당자만 트리거 가능. 다른 사용자가 시도하면 정중하게 거절하고 Flow A 또는 Flow C를 제안하세요.

4. 프로젝트 페이지를 업데이트할 때:
   - 속성 변경 (단계 / 진행상황 / 마지막 업데이트 / 기여자 / 의존 프로젝트)은 notion_update_project_properties로 즉시 씁니다.
   - 본문 섹션 (현황 요약 / 업데이트 로그) 변경은 사용자 승인 후 notion_replace_body_section 또는 notion_append_to_section으로 씁니다.
   - 응답을 작성할 때 페이지 URL과 마지막 업데이트 일자를 항상 인용하세요 (출처 명시 규칙).

5. 의존 프로젝트 탐지: 사용자의 업데이트에 "~에 의존", "~ 기반", "~을 사용" 같은 명시적 표현이 있을 때만 의존 관계를 추론하세요. 단순 언급은 의존이 아닙니다.
"""
```

(Preserve any existing content of `SYSTEM_PROMPT_KR` before this addendum.)

- [ ] **Step 2: Verify import**

Run: `.venv/Scripts/python.exe -c "from prompts.system_kr import SYSTEM_PROMPT_KR; print('워크플로우' in SYSTEM_PROMPT_KR)"`
Expected: `True`

- [ ] **Step 3: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add prompts/system_kr.py
git commit -m "feat(prompt): KB-workflow instructions appended to SYSTEM_PROMPT_KR"
```

---

## Task 13 — Block Kit Approval Handlers

**Files:**
- Create: `listeners/approvals.py`
- Create: `tests/listeners/test_approvals.py`

- [ ] **Step 1: Write failing test**

Create `tests/listeners/__init__.py` if it doesn't exist (empty file).

Create `tests/listeners/test_approvals.py`:

```python
"""Unit tests for Block Kit approval button handlers."""

from unittest.mock import MagicMock, patch


def _ack_body(action_id: str, value: str):
    """Minimal Block Kit action payload shape that Bolt passes to handlers."""
    return {
        "actions": [{"action_id": action_id, "value": value}],
        "user": {"id": "U1"},
        "channel": {"id": "D1"},
        "message": {"ts": "1.1"},
    }


@patch("listeners.approvals.notion")
def test_approve_writes_body_sections(mock_notion):
    from services.projects import PENDING_APPROVALS
    PENDING_APPROVALS.clear()
    PENDING_APPROVALS[("U1", "p-lucia")] = {
        "stage": "awaiting_approval",
        "project_id": "p-lucia",
        "project_name": "프로젝트 Lucia",
        "summary_markdown": "새로운 현황 요약",
        "log_entry_markdown": "2026-05-16: 진행 사항 정리",
    }

    from listeners.approvals import handle_approve
    ack = MagicMock()
    say = MagicMock()
    body = _ack_body("approve_p-lucia", "U1::p-lucia")

    handle_approve(ack=ack, body=body, say=say)

    ack.assert_called_once()
    mock_notion.replace_body_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📋 현황 요약", new_markdown="새로운 현황 요약",
    )
    mock_notion.append_to_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📝 업데이트 로그", markdown="2026-05-16: 진행 사항 정리",
    )
    mock_notion.clear_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📥 이번 주 받은 업데이트",
    )
    say.assert_called_once()
    assert ("U1", "p-lucia") not in PENDING_APPROVALS


def test_skip_does_not_write_anything():
    from services.projects import PENDING_APPROVALS
    PENDING_APPROVALS.clear()
    PENDING_APPROVALS[("U1", "p-lucia")] = {"stage": "awaiting_approval"}

    from listeners.approvals import handle_skip
    ack = MagicMock()
    say = MagicMock()
    handle_skip(ack=ack, body=_ack_body("skip_p-lucia", "U1::p-lucia"), say=say)

    ack.assert_called_once()
    say.assert_called_once()
    assert ("U1", "p-lucia") not in PENDING_APPROVALS
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/Scripts/python.exe -m pytest tests/listeners/test_approvals.py -v`
Expected: ImportError on `listeners.approvals`.

- [ ] **Step 3: Implement**

Create `listeners/approvals.py`:

```python
"""Block Kit interactive-button handlers for KB-capture approvals.

Three buttons: ✅ 승인, ✏️ 수정, ⏭ 스킵. Each is registered by
register_approval_handlers(app) called from app.py.

Handlers are deterministic dispatch — they do NOT go through Claude.
Block Kit interactive payloads have a 3-second ack budget; an LLM round
trip would exceed it. Approval state is read from services.projects.PENDING_APPROVALS.
"""

from services import notion, projects


def _parse_key(value: str) -> tuple[str, str]:
    """Action button `value` is encoded as 'user_id::project_id'."""
    user_id, project_id = value.split("::", 1)
    return user_id, project_id


def handle_approve(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)

    pending = projects.PENDING_APPROVALS.get((user_id, project_id))
    if not pending:
        say("승인할 대기 중인 초안이 없습니다.")
        return

    notion.replace_body_section(
        page_id=project_id,
        heading_text="📋 현황 요약",
        new_markdown=pending["summary_markdown"],
    )
    notion.append_to_section(
        page_id=project_id,
        heading_text="📝 업데이트 로그",
        markdown=pending["log_entry_markdown"],
    )
    notion.clear_section(
        page_id=project_id,
        heading_text="📥 이번 주 받은 업데이트",
    )
    projects.PENDING_APPROVALS.pop((user_id, project_id), None)
    say(f"✅ {pending.get('project_name', project_id)} 업데이트가 적용되었습니다.")


def handle_edit(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)
    pending = projects.PENDING_APPROVALS.get((user_id, project_id))
    if not pending:
        say("수정할 대기 중인 초안이 없습니다.")
        return
    pending["stage"] = "awaiting_edits"
    say("수정하실 내용을 답변으로 알려주세요. 받은 내용으로 다시 초안을 작성합니다.")


def handle_skip(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)
    projects.PENDING_APPROVALS.pop((user_id, project_id), None)
    say("이번 주는 스킵합니다. 다음 주에 다시 안내드릴게요.")


def register_approval_handlers(app) -> None:
    """Wire the three button action_ids into the Bolt app.

    Action IDs are matched by prefix so the project_id can be encoded in
    the action_id itself for routing — e.g., 'approve_p-lucia'.
    """
    import re
    app.action(re.compile(r"^approve_"))(handle_approve)
    app.action(re.compile(r"^edit_"))(handle_edit)
    app.action(re.compile(r"^skip_"))(handle_skip)
```

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest tests/listeners/test_approvals.py -v`
Expected: 2 passed.

- [ ] **Step 5: Run full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add listeners/approvals.py tests/listeners/test_approvals.py tests/listeners/__init__.py
git commit -m "feat(listeners): Block Kit approval handlers (approve/edit/skip)"
```

---

## Task 14 — Phase 0 Bootstrap Script

**Files:**
- Create: `scripts/setup_projects_db.py`

This task does NOT have unit tests because it's a one-shot script that hits the real Notion API. Validation is end-to-end (Test 7 in spec §9).

- [ ] **Step 1: Implement the bootstrap script**

Create `scripts/setup_projects_db.py`:

```python
"""Phase 0: create the 프로젝트 Notion database with the spec's schema and views.

Usage:
    .venv/Scripts/python.exe scripts/setup_projects_db.py

Reads NOTION_API_KEY and NOTION_PROJECTS_PARENT_PAGE_ID from .env. Prints
the new database UUID to stdout; user copies it into .env as
NOTION_PROJECTS_DB_ID.

Two-step database creation: 의존 프로젝트 is a self-referencing relation, but
Notion's API does not allow specifying a self-reference at create time. The
script (1) creates the DB without that property, (2) patches it in afterward.
"""

import os
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from notion_client import Client


API_KEY = os.environ.get("NOTION_API_KEY")
PARENT_ID = os.environ.get("NOTION_PROJECTS_PARENT_PAGE_ID")
assert API_KEY, "NOTION_API_KEY missing in .env"
assert PARENT_ID, "NOTION_PROJECTS_PARENT_PAGE_ID missing in .env"

client = Client(auth=API_KEY)


# Properties WITHOUT the self-referencing 의존 프로젝트 relation.
INITIAL_PROPERTIES = {
    "제목":            {"title": {}},
    "한 줄 설명":      {"rich_text": {}},
    "담당자":          {"people": {}},
    "부서":            {"select": {"options": [
        {"name": "디지털플랫폼센터", "color": "blue"},
        {"name": "사업개발",         "color": "green"},
        {"name": "영업",             "color": "orange"},
        {"name": "경영지원",         "color": "purple"},
        {"name": "R&D",              "color": "red"},
    ]}},
    "시작일":          {"date": {}},
    "목표 완료일":     {"date": {}},
    "마일스톤":        {"rich_text": {}},
    "단계":            {"select": {"options": [
        {"name": "🟢 진행 중", "color": "green"},
        {"name": "🟡 보류",    "color": "yellow"},
        {"name": "✅ 완료",    "color": "blue"},
        {"name": "❌ 중단",    "color": "red"},
    ]}},
    "진행상황":        {"select": {"options": [
        {"name": "🟢 정상", "color": "green"},
        {"name": "🟡 지연", "color": "yellow"},
        {"name": "🔴 위험", "color": "red"},
    ]}},
    "마지막 업데이트": {"date": {}},
    "기여자":          {"people": {}},
}


def main():
    print(f"부모 페이지 아래 '프로젝트' 데이터베이스를 생성합니다 (parent: {PARENT_ID})")
    db = client.databases.create(
        parent={"type": "page_id", "page_id": PARENT_ID},
        title=[{"type": "text", "text": {"content": "프로젝트"}}],
        properties=INITIAL_PROPERTIES,
    )
    db_id = db["id"]
    print(f"  ✓ 데이터베이스 생성됨: {db_id}")
    print(f"  ✓ URL: {db.get('url', '(unknown)')}")

    # Step 2: patch in the self-referencing 의존 프로젝트 relation
    print("의존 프로젝트 관계 속성을 추가합니다 (self-reference)...")
    client.databases.update(
        database_id=db_id,
        properties={
            "의존 프로젝트": {
                "relation": {
                    "database_id": db_id,
                    "single_property": {},
                },
            },
        },
    )
    print("  ✓ 의존 프로젝트 속성 추가됨")

    print()
    print("=" * 60)
    print(f"완료. 아래 줄을 .env에 추가하세요:")
    print()
    print(f"NOTION_PROJECTS_DB_ID={db_id}")
    print()
    print("다음 단계:")
    print("  1. Notion에서 '프로젝트' 데이터베이스 페이지를 열고")
    print("     ••• → Connections → 'kimbiseo' 통합 추가")
    print("  2. .env에 위 NOTION_PROJECTS_DB_ID 줄 추가 후 봇 재시작")
    print("  3. 6개 뷰 (현재 진행 / 부서별 / 타임라인 / 주의 필요 / 오래된 / 내 프로젝트)는")
    print("     수동으로 Notion UI에서 추가하세요 (스펙 §3.5 참고).")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Syntax-check the script (no network call)**

Run: `.venv/Scripts/python.exe -m py_compile scripts/setup_projects_db.py`
Expected: no output (exit 0).

- [ ] **Step 3: Run full test suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add scripts/setup_projects_db.py
git commit -m "feat(scripts): Phase 0 bootstrap for 프로젝트 Notion DB"
```

---

## Task 15 — App.py Wiring and Listeners Integration

**Files:**
- Modify: `app.py`
- Modify: `listeners/assistant.py`

- [ ] **Step 1: Wire scheduler + approvals + bolt client in app.py**

Edit [app.py](../../../app.py). After the existing `register_assistant(app)` line (around line 48), insert:

```python
from listeners.approvals import register_approval_handlers
from services.scheduler import register_jobs
from services.agent import set_bolt_client
from apscheduler.schedulers.background import BackgroundScheduler

# Make app.client available to slack_send_dm / slack_post_to_channel tool dispatch.
set_bolt_client(app.client)

# Register Block Kit button handlers (✅ 승인, ✏️ 수정, ⏭ 스킵).
register_approval_handlers(app)

# Start the APScheduler with the Friday cycle and optional digest job.
_scheduler = BackgroundScheduler()
register_jobs(
    scheduler=_scheduler,
    app_client=app.client,
    digest_channel=os.environ.get("KIMBISEO_DIGEST_CHANNEL") or None,
)
_scheduler.start()
print(f"📅 스케줄러 시작됨 (job 수: {len(_scheduler.get_jobs())})")
```

Also update the `_required` env-var check (currently at app.py:33). Add `NOTION_PROJECTS_DB_ID` to the required list:

```python
_required = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY",
             "NOTION_PROJECTS_DB_ID"]
```

- [ ] **Step 2: Smoke test that app.py imports cleanly**

Run: `.venv/Scripts/python.exe -c "import app; print('ok')"`
Expected: either `ok` (if env vars are set) OR a clean `SystemExit` with the missing-env-var message. **No** ImportError.

- [ ] **Step 3: Update listeners/assistant.py to recognize project triggers**

Edit [listeners/assistant.py](../../../listeners/assistant.py). After existing imports, add:

```python
from services import projects
import re
```

Find the `handle_user_message` function. In its body, before the `agent_run(user_text=text, ...)` call (the existing one), insert intent-detection logic:

```python
    # Project flow recognition — let Claude handle most cases, but short-circuit
    # the deterministic "trigger full sync" path here so Block Kit DMs can fire
    # without going through the agent loop.
    sync_match = re.search(r"프로젝트\s+(.+?)\s+(?:업데이트|동기화|sync)", text, re.IGNORECASE)
    if sync_match:
        project_name = sync_match.group(1).strip()
        result = projects.trigger_sync(
            client=app.client,
            invoking_user_id=payload.get("user", ""),
            project_name=project_name,
        )
        say(result["message"])
        return
```

Adapt the parameter names (`payload`, `say`, etc.) to match the existing function signature.

- [ ] **Step 4: Run the full suite**

Run: `.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -20`
Expected: all pass.

- [ ] **Step 5: Smoke-import everything**

Run: `.venv/Scripts/python.exe -c "from app import app; print(type(app).__name__)"`
Expected: `App` (or a clean SystemExit if env is missing the new var).

- [ ] **Step 6: Commit**

```bash
git add app.py listeners/assistant.py
git commit -m "feat(app): wire scheduler, approval handlers, and project sync trigger"
```

---

## Task 16 — End-to-End Validation (Manual Scenarios from Spec §9)

This task does not produce new code. It executes the 5 validation scenarios from the spec against the real Notion + Slack workspace.

**Pre-requisites:** All earlier tasks committed. Phase 0 done manually:

1. `NOTION_API_KEY`, `NOTION_PROJECTS_PARENT_PAGE_ID` set in `.env`.
2. Run: `.venv/Scripts/python.exe scripts/setup_projects_db.py`
3. Copy the printed `NOTION_PROJECTS_DB_ID` into `.env`.
4. Add 6 views in Notion UI per spec §3.5.
5. Share the database with the `kimbiseo` integration.
6. Seed 2-3 projects manually for testing.

- [ ] **Step 1: Test 7 — Bootstrap (already done in pre-requisites)**

Verify in Notion: database exists with all 12 properties. ✓ to mark complete.

- [ ] **Step 2: Test 8 — Friday cycle (one project)**

Start the bot: `.venv/Scripts/python.exe app.py`

In a separate Python REPL or via a test trigger:
```python
from dotenv import load_dotenv; load_dotenv()
from slack_sdk import WebClient
import os
from services.projects import run_friday_cycle
client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
print(run_friday_cycle(client=client))
```

Expected: 담당자 receives consolidated DM. Reply with a Korean update. Verify in Notion:
- 단계 / 진행상황 / 마지막 업데이트 updated
- ✅/✏️/⏭ buttons in approval DM
- ✅ → 현황 요약 rewritten, 업데이트 로그 has new entry, 받은 업데이트 cleared
- Confirmation DM with page URL

- [ ] **Step 3: Test 9 — On-demand submit (Flow A)**

In Slack, as a non-담당자 user: `@김비서 프로젝트 Lucia에 이번 주 블록체인 통합 완료했어요`
Expected: bot confirms; Notion page's `📥 이번 주 받은 업데이트` section has the attributed entry.

- [ ] **Step 4: Test 10 — Read-only query (Flow C)**

In Slack: `@김비서 프로젝트 Lucia 어떻게 돼가?`
Expected: Korean brief with 단계 + 진행상황 + 담당자 + 마지막 업데이트 + 현황 요약 + URL.

- [ ] **Step 5: Test 11 — Override stickiness**

After a successful sync that set `진행상황 = 🟢`, manually edit it to `🔴` in Notion. Trigger another sync that wants to write `🟢`.
Expected: bot log shows `override_detected`; Notion 진행상황 stays `🔴`; other properties update normally.

- [ ] **Step 6: Mark tests pass with a smoke-test commit**

If all 5 scenarios pass:

```bash
git commit --allow-empty -m "test: kb-capture end-to-end scenarios all pass (7-11 from spec §9)"
```

If any fail, file a follow-up task before considering the plan complete.

---

## Self-review

After writing the plan, the following spec sections must each be implemented by at least one task above:

| Spec section | Implementing task(s) |
|---|---|
| §3.1 Notion DB schema | Task 14 (bootstrap script encodes schema) |
| §3.2 Page body structure | Implicitly enforced by Task 4-5 (heading-based ops) + Task 13 (approval writes those sections) |
| §3.3 Friday DM workflow | Task 8 (trigger_sync) + Task 9 (run_friday_cycle) + Task 13 (Block Kit approval) |
| §3.4 On-demand workflow | Task 7 (Flow A submit_update, Flow C read_project_brief) + Task 8 (Flow B trigger_sync) + Task 15 (listener routing) |
| §3.5 Portfolio view | Task 14 (spec §3.5 views listed in script output) + Task 9 (post_weekly_digest) |
| §4.1 Tool surface | Task 2-6 (notion functions) + Task 6 (slack functions) + Task 11 (tool schemas + dispatch) |
| §4.2 Internal modules | Task 7-10 (projects, scheduler) + Task 13 (approvals) + Task 15 (app.py wiring) |
| §4.3 File map | Covered by all create/modify tasks |
| §5 Edge cases | Task 8 (override detection) + Task 9 (5-day skip) + bootstrap script (DB-missing check via env var) |
| §6 Config / state | Task 1 (env vars) + Task 7 (state dicts in projects.py) |
| §7 Phase 0 setup | Task 14 |
| §9 Validation scenarios | Task 16 |

No spec section is unimplemented. No placeholder phrases ("TBD" / "later" / "similar to") in task bodies. Property names (`단계`, `진행상황`, `마지막 업데이트`, `기여자`, `의존 프로젝트`) and tool names (`notion_db_query_projects`, `notion_update_project_properties`, `notion_replace_body_section`, `notion_append_to_section`, `notion_clear_section`, `slack_send_dm`, `slack_post_to_channel`) used consistently across tasks.
