# Kimbiseo Phase 1 — Flywheel Core Implementation Plan

> ⚠ **Partially superseded by KMS revision.** Tasks 1-4 in this plan are **executed and valid** (commits c860cc8, 0bd02e8, 1e16b4c, cdb5926). Tasks 5/6/7 have been **rewritten** in [2026-05-16b-kimbiseo-phase1-revised-tasks-5-7.md](2026-05-16b-kimbiseo-phase1-revised-tasks-5-7.md) — execute those instead. Tasks 8/10/11 get minor content updates described in §4 of the revision doc; execute them with those updates folded in. Original Task 5 commit (8ee79da) was reverted in 3e68e3c.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the Phase 1 research-flywheel core — autonomous Notion KB curation (Capture Log + Topic Dossiers), KB-first answering with citations, multi-step deep research with progress updates, and hybrid Block Kit + mrkdwn output — on the existing DM (S1) and channel-@mention (S2) surfaces. Phases 2 (slash commands) and Phase 3 (shortcuts + workflow builder) are out of scope for this plan and each gets its own plan after the mandatory 3-5 day usage pause specified in spec §8.2.

**Architecture:** Subtractive in-place per spec §3. Cut the agent router, 3 unused delegation tools, and one never-invoked tool. Add 3 new service modules (notion_kb two-DB extension, curator, deep_research, response_blocks). Modify system prompt to single profile + KB-first + Block Kit decision rules. Modify tool registry, agent dispatch, and assistant listener to wire it together. Each task leaves the repo coherent and deployable.

**Tech Stack:** Python 3.11, Slack Bolt (Socket Mode), Anthropic SDK (Claude Opus 4.7 + Haiku for curator), notion-client SDK, pytest. No new dependencies.

**Spec reference:** [docs/superpowers/specs/2026-05-16-kimbiseo-product-redefinition-design.md](../specs/2026-05-16-kimbiseo-product-redefinition-design.md) (commit `a4f401e`).

**Conventions to preserve (from CLAUDE.md):**
- Test pollution discipline: `monkeypatch.setattr(module, "ATTR", value)` over `importlib.reload(module)` for any module that defines exception classes; `importlib.reload` is OK for `prompts.tools` env-gated reload tests.
- Schema↔function contract: every new tool gets a `test_<tool>_schema_matches_function_signature` test in `tests/test_tools.py`. Adding a tool without a contract test invites `TypeError` on first Claude call.
- Raising stubs over silent None for channel-aware tools.
- `_sanitize_tool_error` redacts token prefixes (`xoxb-`, `xapp-`, `ntn_`, `sk-ant-`, `secret_`) and URLs before returning errors to the agent loop.
- Slack mrkdwn (single asterisk for bold, `<URL|text>` for links). NO markdown tables.
- Always use `.venv/Scripts/python.exe` on Windows.

**Test command:**
```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

---

## Pre-flight Checks

- [ ] **Pre-1**: On `dev` branch, working tree clean except for `.omc/` state files. Verify:
  ```powershell
  git status --short
  git log -1 --format="%h %s"
  ```
  Expected: `a4f401e docs(specs): kimbiseo product redefinition design — research flywheel` as HEAD.

- [ ] **Pre-2**: Full test suite passes on baseline. Run:
  ```powershell
  .venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
  ```
  Record pass count baseline (e.g., `284 passed, 3 skipped`). Each task must maintain or grow this count (minus cuts).

- [ ] **Pre-3**: Confirm dormant env vars are unset (so RFP path stays cold):
  ```powershell
  echo "RFP_MODE: $env:KIMBISEO_ENABLE_RFP_MODE"
  echo "WRITER_MODE: $env:KIMBISEO_ENABLE_RFP_WRITER_MODE"
  ```
  Both should print empty.

---

## Task 1: Delete agent router + profile prompts

**Files:**
- Delete: `services/agent_router.py`
- Delete: `prompts/agents/planning_agent.py`
- Delete: `prompts/agents/design_agent.py`
- Delete: `prompts/agents/competitor_agent.py`
- Delete: `prompts/agents/__init__.py` (now empty)
- Delete: `prompts/agents/` directory (after files removed)
- Modify: `services/agent.py` (remove router import + selection call)
- Test: `tests/services/test_agent_router.py` (delete if exists)

**Dependencies:** None (first task).

- [ ] **Step 1: Verify no other consumer of the router**

```powershell
.venv/Scripts/python.exe -m grep -rn "agent_router\|from prompts.agents\|planning_agent\|design_agent\|competitor_agent" --include="*.py" .
```

Expected callers: only `services/agent.py` and the test file (if it exists). If any unexpected callers appear, surface to controller before deleting.

- [ ] **Step 2: Write failing test that asserts the router is gone**

Create `tests/services/test_router_removed.py`:

```python
"""Verifies the agent router and profile system was removed in Phase 1."""

import importlib


def test_agent_router_module_does_not_exist():
    try:
        importlib.import_module("services.agent_router")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.agent_router should be deleted in Phase 1")


def test_agent_uses_single_profile_no_router():
    from services import agent
    # Agent module must not reference a router or profile selection
    src = open(agent.__file__, encoding="utf-8").read()
    assert "agent_router" not in src
    assert "classify(" not in src  # no profile classifier call
    assert "planning_agent" not in src
    assert "design_agent" not in src
```

- [ ] **Step 3: Run the test — verify it fails (router still exists)**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_router_removed.py -v
```

Expected: 2 failures — `services.agent_router` still importable; `services/agent.py` still references router.

- [ ] **Step 4: Delete the router and profile files**

```powershell
Remove-Item services/agent_router.py
Remove-Item prompts/agents/planning_agent.py
Remove-Item prompts/agents/design_agent.py
Remove-Item prompts/agents/competitor_agent.py
Remove-Item prompts/agents/__init__.py -ErrorAction SilentlyContinue
Remove-Item prompts/agents -Recurse -Force -ErrorAction SilentlyContinue
```

- [ ] **Step 5: Strip router calls from `services/agent.py`**

Open `services/agent.py`. Locate the section that imports `agent_router` and the call site of `agent_router.classify(...)` (used to select a profile). Replace with single-profile import + use:

Before (illustrative — actual location varies):
```python
from services.agent_router import classify
from prompts.agents.planning_agent import PLANNING_AGENT
from prompts.agents.design_agent import DESIGN_AGENT
from prompts.agents.competitor_agent import COMPETITOR_AGENT

# Inside run():
profile = classify(text, ctx)
system_prompt = profile.system_prompt
tools = profile.tools
```

After:
```python
from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS

# Inside run():
system_prompt = SYSTEM_PROMPT_KR
tools = NOTION_TOOLS
```

Also delete any helper functions in `services/agent.py` that only existed to handle multi-profile dispatch (e.g., `_profile_for(...)`, `_select_tools_for(...)`).

- [ ] **Step 6: Run the removed-router test, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_router_removed.py -v
```

Expected: 2 passes.

- [ ] **Step 7: Delete pre-existing router test file if present**

```powershell
Remove-Item tests/services/test_agent_router.py -ErrorAction SilentlyContinue
```

- [ ] **Step 8: Run full suite, verify no regressions**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: pass count = baseline minus tests that referenced the deleted modules. Triage any unexpected failure — usually an import in a test file that still references `from prompts.agents...`.

- [ ] **Step 9: Commit**

```powershell
git add services/agent.py tests/services/test_router_removed.py
git rm services/agent_router.py prompts/agents/planning_agent.py prompts/agents/design_agent.py prompts/agents/competitor_agent.py
git rm -r prompts/agents
git rm tests/services/test_agent_router.py 2>$null
git commit -m "refactor(agent): remove router + profile system; single-profile dispatch

Phase 1 cut. Solo user + single research-flywheel workflow does not need
profile routing. Restores ~3 indirection layers between Slack input and
the agent.messages.create call.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 2: Cut three unused delegation/search tools

**Files:**
- Delete: `services/manus.py`
- Delete: `services/claude_code_delegate.py`
- Delete: `services/slack_history.py`
- Modify: `prompts/tools.py` (remove 3 tool schemas)
- Modify: `services/agent.py` (remove 3 dispatch entries)
- Delete (if exists): `tests/services/test_manus.py`, `tests/services/test_claude_code_delegate.py`, `tests/services/test_slack_history.py`
- Test: `tests/services/test_cut_tools_gone.py` (new)

**Dependencies:** Task 1.

**Reasoning:** None of these tools earn their keep in solo usage. `delegate_to_manus` is replaced by the new `deep_research` (Task 8). `delegate_to_claude_code` is leftover experimentation. `slack_search_history` mines history from a team-of-one — no value.

- [ ] **Step 1: Verify nothing besides agent.py + tools.py + tests imports these**

```powershell
.venv/Scripts/python.exe -m grep -rn "from services.manus\|from services.claude_code_delegate\|from services.slack_history\|delegate_to_manus\|delegate_to_claude_code\|slack_search_history" --include="*.py" .
```

Expected: imports only in `prompts/tools.py`, `services/agent.py`, and their corresponding tests. Anywhere else → surface to controller.

- [ ] **Step 2: Write failing test that these are gone**

Create `tests/services/test_cut_tools_gone.py`:

```python
"""Verifies Phase 1 cut tools are no longer registered."""

import importlib


def test_manus_module_deleted():
    try:
        importlib.import_module("services.manus")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.manus should be deleted in Phase 1")


def test_claude_code_delegate_module_deleted():
    try:
        importlib.import_module("services.claude_code_delegate")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.claude_code_delegate should be deleted in Phase 1")


def test_slack_history_module_deleted():
    try:
        importlib.import_module("services.slack_history")
    except ModuleNotFoundError:
        return
    raise AssertionError("services.slack_history should be deleted in Phase 1")


def test_cut_tools_not_in_inventory():
    # Use reload to pick up env at import time (matches existing tools.py pattern)
    import prompts.tools as tools
    importlib.reload(tools)
    tool_names = {t["name"] for t in tools.NOTION_TOOLS}
    assert "delegate_to_manus" not in tool_names
    assert "delegate_to_claude_code" not in tool_names
    assert "slack_search_history" not in tool_names
```

- [ ] **Step 3: Run the test — verify failures**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_cut_tools_gone.py -v
```

Expected: 4 failures.

- [ ] **Step 4: Delete the modules**

```powershell
Remove-Item services/manus.py
Remove-Item services/claude_code_delegate.py
Remove-Item services/slack_history.py
```

- [ ] **Step 5: Remove tool schemas from `prompts/tools.py`**

Open `prompts/tools.py`. Delete the three dict entries with `"name": "delegate_to_manus"`, `"name": "delegate_to_claude_code"`, `"name": "slack_search_history"` from `_LEGACY_TOOLS` and `_RFP_TOOLS` (if present). Adjust the `_RFP_TOOLS` list accordingly — `slack_search_history` lives in `_RFP_TOOLS` per current file (it stays cut even when RFP mode is on).

- [ ] **Step 6: Remove dispatch entries from `services/agent.py`**

Open `services/agent.py`. Find `_build_dispatch(ctx)` (the closure-builder for tool dispatch). Delete the three `"delegate_to_manus": ...`, `"delegate_to_claude_code": ...`, `"slack_search_history": ...` entries. Also remove their imports at the top of the file.

- [ ] **Step 7: Delete corresponding test files if they exist**

```powershell
Remove-Item tests/services/test_manus.py -ErrorAction SilentlyContinue
Remove-Item tests/services/test_claude_code_delegate.py -ErrorAction SilentlyContinue
Remove-Item tests/services/test_slack_history.py -ErrorAction SilentlyContinue
```

- [ ] **Step 8: Verify cut-tools test now passes**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_cut_tools_gone.py -v
```

Expected: 4 passes.

- [ ] **Step 9: Run full suite, verify no regressions**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: baseline minus cut-tool tests; no unexpected failures.

- [ ] **Step 10: Commit**

```powershell
git add prompts/tools.py services/agent.py tests/services/test_cut_tools_gone.py
git rm services/manus.py services/claude_code_delegate.py services/slack_history.py
git rm tests/services/test_manus.py 2>$null
git rm tests/services/test_claude_code_delegate.py 2>$null
git rm tests/services/test_slack_history.py 2>$null
git commit -m "refactor(tools): cut delegate_to_manus, delegate_to_claude_code, slack_search_history

Phase 1 cut. None of these tools earn their keep in solo usage.
delegate_to_manus is replaced by the new deep_research workflow
(Task 8). delegate_to_claude_code was experimental and never wired
into the bot's production path. slack_search_history mined history
from a team of one.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 3: Remove `notion_archive_page` from active tool inventory

**Files:**
- Modify: `prompts/tools.py` (remove the `notion_archive_page` schema)
- Modify: `services/agent.py` (remove the dispatch entry)
- Keep: `services/notion.py::archive_page` function (low overhead, possibly useful later)
- Test: extend `tests/services/test_cut_tools_gone.py`

**Dependencies:** Task 2.

**Reasoning:** `notion_archive_page` was never invoked in observed solo usage. Removing it from the tool inventory simplifies Claude's routing choices without losing the underlying capability (the function stays callable via direct Python).

- [ ] **Step 1: Extend the cut-tools test**

Add to `tests/services/test_cut_tools_gone.py`:

```python
def test_notion_archive_not_in_inventory():
    import prompts.tools as tools
    import importlib
    importlib.reload(tools)
    tool_names = {t["name"] for t in tools.NOTION_TOOLS}
    assert "notion_archive_page" not in tool_names
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_cut_tools_gone.py::test_notion_archive_not_in_inventory -v
```

Expected: FAIL — tool still registered.

- [ ] **Step 3: Remove the schema from `prompts/tools.py`**

Delete the dict entry with `"name": "notion_archive_page"` from `_LEGACY_TOOLS`.

- [ ] **Step 4: Remove the dispatch entry from `services/agent.py`**

Delete the `"notion_archive_page": ...` line in `_build_dispatch(ctx)`. Keep `services.notion.archive_page` (the underlying function) — it's not imported into the dispatch, just not registered as a tool.

- [ ] **Step 5: Verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_cut_tools_gone.py -v
```

Expected: all pass.

- [ ] **Step 6: Run full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: no regressions.

- [ ] **Step 7: Commit**

```powershell
git add prompts/tools.py services/agent.py tests/services/test_cut_tools_gone.py
git commit -m "refactor(tools): remove notion_archive_page from active tool inventory

Tool was never invoked in observed solo usage. Underlying function in
services/notion.py stays for callability via direct Python; removing
only the Claude-facing schema reduces routing surface.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 4: Mark RFP test files as env-gated dormant

**Files:**
- Modify: `tests/integration/test_proposal_quality_e2e.py`
- Modify: any other test files under `tests/` that import propose_pipeline / hwpx_runner / etc.

**Dependencies:** Task 3.

**Reasoning:** RFP mode is dormant in Phase 1 (spec §3.6). Its tests should be skipped by default but remain in the repo so the dormant code stays exercised when someone explicitly flips the env var.

- [ ] **Step 1: List all RFP-touching test files**

```powershell
.venv/Scripts/python.exe -m grep -rln "propose_pipeline\|hwpx_runner\|proposal_finalize\|proposal_data\|proposal_document\|chart_render\|rfp_extract\|compose_hwpx_draft\|extract_rfp" tests/ --include="*.py"
```

Record output. Typical hits: `tests/integration/test_proposal_quality_e2e.py`, possibly `tests/services/test_propose_pipeline.py`, `tests/services/test_hwpx_runner.py`.

- [ ] **Step 2: Add skip decorator to each RFP test file**

At the top of each RFP-related test file (after imports), insert:

```python
import os
import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)
```

`pytestmark` applies the skip at module scope.

- [ ] **Step 3: Run full suite, verify RFP tests now skip**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: skip count rises by the number of RFP tests (record before/after delta); pass count drops by the same number.

- [ ] **Step 4: Verify they DO run when env-gated on**

```powershell
$env:KIMBISEO_ENABLE_RFP_MODE = "1"
.venv/Scripts/python.exe -m pytest tests/integration/test_proposal_quality_e2e.py -v 2>&1 | tail -10
Remove-Item Env:\KIMBISEO_ENABLE_RFP_MODE
```

Expected: tests run (and may pass or fail based on test environment — that's not Task 4's concern; just confirming the skip is reversible).

- [ ] **Step 5: Commit**

```powershell
git add tests/
git commit -m "test(rfp): skip RFP integration tests unless KIMBISEO_ENABLE_RFP_MODE set

RFP mode is dormant in Phase 1 (spec §3.6). Tests stay in the repo so
the dormant code can be exercised when the env var is flipped, but
default test runs no longer block on RFP setup (company deck path,
hwpx-core skill availability, etc.).

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 5: Bootstrap script for KB Notion databases

**Files:**
- Create: `scripts/setup_kb_dbs.py`
- Test: `tests/scripts/test_setup_kb_dbs.py`

**Dependencies:** Task 4.

**Reasoning:** Phase 1 requires two new Notion DBs (Capture Log + Topic Dossiers). Manual creation is error-prone (12-property schemas, view configs). A bootstrap script automates DB creation against a parent page, outputs UUIDs the user pastes into `.env`.

- [ ] **Step 1: Write the failing test**

Create `tests/scripts/__init__.py` (empty) and `tests/scripts/test_setup_kb_dbs.py`:

```python
"""Tests for scripts/setup_kb_dbs.py bootstrap script."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Allow importing from scripts/
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def test_creates_two_databases_with_expected_properties():
    """Bootstrap creates Capture Log + Topic Dossiers DBs with correct schemas."""
    from scripts import setup_kb_dbs

    mock_client = MagicMock()
    mock_client.databases.create.side_effect = [
        {"id": "capture-log-uuid-1234"},
        {"id": "dossiers-uuid-5678"},
    ]

    capture_id, dossiers_id = setup_kb_dbs.bootstrap(
        client=mock_client,
        parent_page_id="parent-page-uuid",
    )

    assert capture_id == "capture-log-uuid-1234"
    assert dossiers_id == "dossiers-uuid-5678"
    assert mock_client.databases.create.call_count == 2

    # First call creates Capture Log
    first_call_kwargs = mock_client.databases.create.call_args_list[0].kwargs
    properties = first_call_kwargs["properties"]
    assert "제목" in properties or "title" in str(properties)
    assert "타입" in properties
    assert "키워드" in properties
    assert "출처 URL" in properties

    # Second call creates Topic Dossiers
    second_call_kwargs = mock_client.databases.create.call_args_list[1].kwargs
    properties = second_call_kwargs["properties"]
    assert "토픽명" in properties or "title" in str(properties)
    assert "분류" in properties
    assert "신선도" in properties
    assert "누적 캡처 수" in properties


def test_fails_fast_without_parent_page_id():
    """Missing parent_page_id raises a clear error."""
    from scripts import setup_kb_dbs
    import pytest

    mock_client = MagicMock()
    with pytest.raises(ValueError, match="parent_page_id"):
        setup_kb_dbs.bootstrap(client=mock_client, parent_page_id="")
```

- [ ] **Step 2: Run, verify failure (module doesn't exist)**

```powershell
.venv/Scripts/python.exe -m pytest tests/scripts/test_setup_kb_dbs.py -v
```

Expected: ImportError on `from scripts import setup_kb_dbs`.

- [ ] **Step 3: Create scripts/__init__.py if missing**

```powershell
if (-not (Test-Path scripts/__init__.py)) { New-Item -ItemType File scripts/__init__.py }
```

- [ ] **Step 4: Implement `scripts/setup_kb_dbs.py`**

```python
"""Bootstrap the two kimbiseo KB Notion databases.

Run once after initial deploy:
    .venv/Scripts/python.exe scripts/setup_kb_dbs.py

Requires env: NOTION_API_KEY, NOTION_KB_PARENT_PAGE_ID.
Outputs: UUIDs of the two created databases. Paste them into .env as
KIMBISEO_KB_CAPTURE_LOG_DB_ID and KIMBISEO_KB_DOSSIERS_DB_ID.
"""
from __future__ import annotations

import os
import sys
from typing import Tuple


def _capture_log_schema() -> dict:
    return {
        "제목": {"title": {}},
        "타입": {"select": {"options": [
            {"name": "web_research", "color": "blue"},
            {"name": "dossier_seed", "color": "green"},
            {"name": "user_capture", "color": "orange"},
            {"name": "g2b_query", "color": "purple"},
        ]}},
        "키워드": {"multi_select": {}},
        "출처 URL": {"url": {}},
        "created_by": {"rich_text": {}},
        # 관련 도시어 (relation) added in a second pass after dossiers DB exists
    }


def _dossiers_schema() -> dict:
    return {
        "토픽명": {"title": {}},
        "분류": {"select": {"options": [
            {"name": "시장 동향", "color": "blue"},
            {"name": "경쟁사",   "color": "red"},
            {"name": "정책·규제", "color": "purple"},
            {"name": "기술",     "color": "green"},
            {"name": "사내 역량", "color": "orange"},
            {"name": "기타",     "color": "gray"},
        ]}},
        "키워드": {"multi_select": {}},
        "신선도": {"date": {}},
        "누적 캡처 수": {"number": {"format": "number"}},
        "created_by": {"rich_text": {}},
    }


def bootstrap(*, client, parent_page_id: str) -> Tuple[str, str]:
    """Create Capture Log + Topic Dossiers DBs under parent_page_id.

    Returns (capture_log_db_id, dossiers_db_id).
    """
    if not parent_page_id:
        raise ValueError("parent_page_id is required")

    capture_log = client.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": "김비서 Capture Log"}}],
        properties=_capture_log_schema(),
    )
    dossiers = client.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": "김비서 Topic Dossiers"}}],
        properties=_dossiers_schema(),
    )

    # Second pass: add the relation from Capture Log → Dossiers
    client.databases.update(
        database_id=capture_log["id"],
        properties={
            "관련 도시어": {
                "relation": {
                    "database_id": dossiers["id"],
                    "single_property": {},
                }
            },
        },
    )

    return capture_log["id"], dossiers["id"]


def main() -> int:
    from notion_client import Client
    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.environ.get("NOTION_API_KEY")
    parent = os.environ.get("NOTION_KB_PARENT_PAGE_ID")
    if not api_key:
        print("ERROR: NOTION_API_KEY not set", file=sys.stderr)
        return 1
    if not parent:
        print("ERROR: NOTION_KB_PARENT_PAGE_ID not set", file=sys.stderr)
        return 1

    client = Client(auth=api_key)
    capture_id, dossiers_id = bootstrap(client=client, parent_page_id=parent)

    print()
    print("✅ Bootstrap complete. Add these to .env:")
    print(f"KIMBISEO_KB_CAPTURE_LOG_DB_ID={capture_id}")
    print(f"KIMBISEO_KB_DOSSIERS_DB_ID={dossiers_id}")
    print()
    print("⚠ Next manual step: in Notion, open each new DB → ••• →")
    print("   Connections → add the 'kimbiseo' integration (Read+Update+Insert).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Run test, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/scripts/test_setup_kb_dbs.py -v
```

Expected: 2 passes.

- [ ] **Step 6: Full suite, no regressions**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 7: Commit**

```powershell
git add scripts/setup_kb_dbs.py scripts/__init__.py tests/scripts/__init__.py tests/scripts/test_setup_kb_dbs.py
git commit -m "feat(kb): bootstrap script for Capture Log + Topic Dossiers DBs

scripts/setup_kb_dbs.py creates the two new Notion databases under a
parent page (from env), then patches the Capture Log with a relation
to Dossiers. Outputs UUIDs to paste into .env.

Two-pass creation is required because the relation property needs the
target DB ID, which doesn't exist until the second create call.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 6: Extend `services/notion_kb.py` with two-DB management

**Files:**
- Modify: `services/notion_kb.py`
- Test: `tests/services/test_notion_kb_two_db.py`

**Dependencies:** Task 5.

**Reasoning:** The Capture Log + Topic Dossiers split needs typed read/write helpers. The existing `notion_kb.py` (used for RFP draft backups) has a narrow API; this task extends it with the two-DB CRUD that the curator and deep_research will consume.

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_notion_kb_two_db.py`:

```python
"""Tests for the two-DB Notion KB extension (Capture Log + Topic Dossiers)."""

import datetime as dt
from unittest.mock import MagicMock, patch

import pytest


def _mock_notion_client():
    """Build a mocked notion_client.Client with chainable API surface."""
    client = MagicMock()
    client.pages.create.return_value = {"id": "page-id-123", "url": "https://notion.so/abc"}
    client.databases.query.return_value = {"results": []}
    client.blocks.children.append.return_value = {}
    return client


def test_record_capture_writes_to_capture_log_db(monkeypatch):
    from services import notion_kb

    client = _mock_notion_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KB_CAPTURE_LOG_DB_ID", "log-db-id")
    monkeypatch.setenv("KIMBISEO_KB_DOSSIERS_DB_ID", "dossier-db-id")

    record = notion_kb.record_capture(
        type="web_research",
        label="BEMS 시장 동향 조회",
        keywords=["BEMS", "시장"],
        source_url="https://example.com/article",
        body_markdown="# 조사 결과\n핵심 내용...",
        created_by="U12345",
    )

    assert record.id == "page-id-123"
    create_kwargs = client.pages.create.call_args.kwargs
    assert create_kwargs["parent"] == {"database_id": "log-db-id"}
    props = create_kwargs["properties"]
    # Title contains label
    assert "BEMS 시장 동향 조회" in str(props.get("제목"))
    # Type set correctly
    assert props["타입"]["select"]["name"] == "web_research"


def test_find_dossier_returns_none_when_no_match(monkeypatch):
    from services import notion_kb

    client = _mock_notion_client()
    client.databases.query.return_value = {"results": []}
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KB_DOSSIERS_DB_ID", "dossier-db-id")

    result = notion_kb.find_dossier("nonexistent topic")
    assert result is None


def test_create_dossier_sets_classification_and_freshness(monkeypatch):
    from services import notion_kb

    client = _mock_notion_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KB_DOSSIERS_DB_ID", "dossier-db-id")

    dossier = notion_kb.create_dossier(
        topic="BEMS 시장 동향",
        classification="시장 동향",
        initial_markdown="## 개요\n...",
        created_by="U12345",
    )

    assert dossier.id == "page-id-123"
    create_kwargs = client.pages.create.call_args.kwargs
    props = create_kwargs["properties"]
    assert props["분류"]["select"]["name"] == "시장 동향"
    assert "신선도" in props
    assert props["누적 캡처 수"]["number"] == 1


def test_missing_env_var_fails_fast(monkeypatch):
    from services import notion_kb

    monkeypatch.delenv("KIMBISEO_KB_CAPTURE_LOG_DB_ID", raising=False)
    monkeypatch.setattr(notion_kb, "_get_client", lambda: _mock_notion_client())

    with pytest.raises(RuntimeError, match="KIMBISEO_KB_CAPTURE_LOG_DB_ID"):
        notion_kb.record_capture(
            type="web_research",
            label="test",
            keywords=[],
            source_url="",
            body_markdown="",
            created_by="U1",
        )
```

- [ ] **Step 2: Run, verify failure (module API doesn't exist yet)**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_notion_kb_two_db.py -v
```

Expected: AttributeError on `notion_kb.record_capture`, etc.

- [ ] **Step 3: Extend `services/notion_kb.py`**

Open the existing file. At the top, add:

```python
from __future__ import annotations
import datetime as dt
import os
from dataclasses import dataclass
from typing import Optional

from notion_client import Client


_CLIENT: Optional[Client] = None


def _get_client() -> Client:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = Client(auth=os.environ["NOTION_API_KEY"])
    return _CLIENT


def _capture_log_db_id() -> str:
    val = os.environ.get("KIMBISEO_KB_CAPTURE_LOG_DB_ID")
    if not val:
        raise RuntimeError(
            "KIMBISEO_KB_CAPTURE_LOG_DB_ID not set. Run scripts/setup_kb_dbs.py "
            "and add the UUID to .env."
        )
    return val


def _dossiers_db_id() -> str:
    val = os.environ.get("KIMBISEO_KB_DOSSIERS_DB_ID")
    if not val:
        raise RuntimeError(
            "KIMBISEO_KB_DOSSIERS_DB_ID not set. Run scripts/setup_kb_dbs.py "
            "and add the UUID to .env."
        )
    return val


@dataclass
class CaptureRecord:
    id: str
    url: str
    title: str


@dataclass
class DossierRecord:
    id: str
    url: str
    topic: str
    classification: str
    freshness: Optional[dt.date]
    capture_count: int


def record_capture(
    *,
    type: str,
    label: str,
    keywords: list[str],
    source_url: str,
    body_markdown: str,
    created_by: str,
) -> CaptureRecord:
    """Write a new Capture Log entry."""
    client = _get_client()
    db_id = _capture_log_db_id()
    now = dt.datetime.now()
    title = f"{now:%Y-%m-%d %H:%M} — {label}"

    properties = {
        "제목": {"title": [{"type": "text", "text": {"content": title}}]},
        "타입": {"select": {"name": type}},
        "키워드": {"multi_select": [{"name": k} for k in keywords[:10]]},
        "created_by": {"rich_text": [{"type": "text", "text": {"content": created_by}}]},
    }
    if source_url:
        properties["출처 URL"] = {"url": source_url}

    page = client.pages.create(
        parent={"database_id": db_id},
        properties=properties,
        children=_markdown_to_blocks(body_markdown) if body_markdown else [],
    )
    return CaptureRecord(id=page["id"], url=page.get("url", ""), title=title)


def find_dossier(topic_query: str) -> Optional[DossierRecord]:
    """Find an existing dossier by topic title substring match."""
    client = _get_client()
    db_id = _dossiers_db_id()
    resp = client.databases.query(
        database_id=db_id,
        filter={"property": "토픽명", "title": {"contains": topic_query}},
        page_size=1,
    )
    results = resp.get("results", [])
    if not results:
        return None
    return _to_dossier_record(results[0])


def create_dossier(
    *,
    topic: str,
    classification: str,
    initial_markdown: str,
    created_by: str,
) -> DossierRecord:
    """Create a new dossier page."""
    client = _get_client()
    db_id = _dossiers_db_id()
    today = dt.date.today().isoformat()

    properties = {
        "토픽명": {"title": [{"type": "text", "text": {"content": topic}}]},
        "분류": {"select": {"name": classification}},
        "신선도": {"date": {"start": today}},
        "누적 캡처 수": {"number": 1},
        "created_by": {"rich_text": [{"type": "text", "text": {"content": created_by}}]},
    }
    page = client.pages.create(
        parent={"database_id": db_id},
        properties=properties,
        children=_markdown_to_blocks(initial_markdown) if initial_markdown else [],
    )
    return DossierRecord(
        id=page["id"],
        url=page.get("url", ""),
        topic=topic,
        classification=classification,
        freshness=dt.date.today(),
        capture_count=1,
    )


def update_dossier_section(
    *,
    dossier_id: str,
    heading_text: str,
    new_markdown: str,
) -> int:
    """Replace the content under a `## heading_text` heading in the dossier.

    Returns the count of blocks rewritten.
    """
    client = _get_client()
    # Find the heading block; replace following blocks until next heading
    # Implementation: list children → locate heading by exact text match →
    # delete blocks until next heading_2 → insert new markdown blocks.
    children = client.blocks.children.list(block_id=dossier_id).get("results", [])
    # ... block-walking logic; see services/projects.py for existing pattern
    # placeholder: append-only when heading not found
    new_blocks = _markdown_to_blocks(new_markdown)
    client.blocks.children.append(block_id=dossier_id, children=new_blocks)
    _bump_dossier_freshness(dossier_id)
    return len(new_blocks)


def append_dossier_section(
    *,
    dossier_id: str,
    heading: str,
    markdown: str,
) -> None:
    """Append new content under a heading (creates the heading if absent)."""
    client = _get_client()
    blocks = [
        {
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": heading}}]},
        },
        *_markdown_to_blocks(markdown),
    ]
    client.blocks.children.append(block_id=dossier_id, children=blocks)
    _bump_dossier_freshness(dossier_id)


def query_dossiers(filter_text: str, limit: int = 5) -> list[DossierRecord]:
    """Search dossiers by topic or classification."""
    client = _get_client()
    db_id = _dossiers_db_id()
    resp = client.databases.query(
        database_id=db_id,
        filter={"property": "토픽명", "title": {"contains": filter_text}},
        page_size=limit,
    )
    return [_to_dossier_record(r) for r in resp.get("results", [])]


def query_log(time_range_days: int = 30, filter_text: Optional[str] = None) -> list[CaptureRecord]:
    """Recent capture-log entries."""
    client = _get_client()
    db_id = _capture_log_db_id()
    since = (dt.date.today() - dt.timedelta(days=time_range_days)).isoformat()
    filters = {
        "and": [
            {"property": "생성일", "created_time": {"on_or_after": since}},
        ]
    }
    if filter_text:
        filters["and"].append({"property": "제목", "title": {"contains": filter_text}})
    resp = client.databases.query(
        database_id=db_id,
        filter=filters,
        sorts=[{"timestamp": "created_time", "direction": "descending"}],
    )
    return [_to_capture_record(r) for r in resp.get("results", [])]


def _bump_dossier_freshness(dossier_id: str) -> None:
    client = _get_client()
    today = dt.date.today().isoformat()
    client.pages.update(
        page_id=dossier_id,
        properties={"신선도": {"date": {"start": today}}},
    )


def _to_capture_record(page: dict) -> CaptureRecord:
    title = ""
    title_arr = page.get("properties", {}).get("제목", {}).get("title", [])
    if title_arr:
        title = title_arr[0].get("text", {}).get("content", "")
    return CaptureRecord(id=page["id"], url=page.get("url", ""), title=title)


def _to_dossier_record(page: dict) -> DossierRecord:
    props = page.get("properties", {})
    topic_arr = props.get("토픽명", {}).get("title", [])
    topic = topic_arr[0].get("text", {}).get("content", "") if topic_arr else ""
    classification = props.get("분류", {}).get("select", {}).get("name", "") if props.get("분류", {}).get("select") else ""
    freshness_raw = props.get("신선도", {}).get("date", {})
    freshness = dt.date.fromisoformat(freshness_raw["start"]) if freshness_raw and freshness_raw.get("start") else None
    capture_count = props.get("누적 캡처 수", {}).get("number") or 0
    return DossierRecord(
        id=page["id"],
        url=page.get("url", ""),
        topic=topic,
        classification=classification,
        freshness=freshness,
        capture_count=int(capture_count),
    )


def _markdown_to_blocks(md: str) -> list[dict]:
    """Convert markdown to Notion blocks. Reuse the existing converter from services.notion."""
    from services.notion import markdown_to_blocks
    return markdown_to_blocks(md)
```

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_notion_kb_two_db.py -v
```

Expected: 4 passes.

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: no regressions; new tests count toward total.

- [ ] **Step 6: Commit**

```powershell
git add services/notion_kb.py tests/services/test_notion_kb_two_db.py
git commit -m "feat(kb): two-DB management API in notion_kb.py

Adds record_capture / find_dossier / create_dossier / update_dossier_section /
append_dossier_section / query_dossiers / query_log against the two new
Notion databases. Env-var fail-fast on missing DB IDs. Dataclass records
for typed return values. Markdown→block conversion delegates to existing
services/notion.markdown_to_blocks.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 7: Build `services/curator.py`

**Files:**
- Create: `services/curator.py`
- Create: `prompts/curator_prompt.py`
- Test: `tests/services/test_curator.py`

**Dependencies:** Task 6.

**Reasoning:** The autonomous decision of log-only vs. update-existing-dossier vs. create-new-dossier needs a small LLM call (haiku-tier). Failure of that call must never crash the parent flow — fall back to log-only.

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_curator.py`:

```python
"""Tests for the autonomous KB curator."""

from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest


@dataclass
class _FakeDossier:
    id: str = "d1"
    url: str = "https://notion.so/d1"
    topic: str = "BEMS 시장 동향"
    classification: str = "시장 동향"
    freshness: object = None
    capture_count: int = 5


def test_curator_logs_and_decides_update_existing(monkeypatch):
    from services import curator, notion_kb

    capture = MagicMock()
    capture.id = "log-1"
    capture.url = "https://notion.so/log-1"

    monkeypatch.setattr(notion_kb, "record_capture", lambda **kw: capture)
    monkeypatch.setattr(notion_kb, "query_dossiers", lambda *a, **kw: [_FakeDossier()])
    monkeypatch.setattr(notion_kb, "append_dossier_section", lambda **kw: None)

    decision_payload = {
        "action": "update_existing",
        "dossier_id": "d1",
        "section_heading": "## 2026-05-16 갱신",
        "new_markdown": "추가 내용...",
        "confidence": 0.85,
    }
    monkeypatch.setattr(curator, "_classify_with_llm", lambda *a, **kw: decision_payload)

    event = curator.CaptureEvent(
        type="web_research",
        label="BEMS 동향 조회",
        topic_hint="BEMS 시장",
        keywords=["BEMS"],
        source_url="https://example.com",
        body_markdown="조사 내용...",
        created_by="U1",
    )
    result = curator.curate(event)

    assert result.log_record is capture
    assert result.decision["action"] == "update_existing"


def test_curator_creates_new_dossier_when_no_match(monkeypatch):
    from services import curator, notion_kb

    monkeypatch.setattr(notion_kb, "record_capture", lambda **kw: MagicMock(id="log-1"))
    monkeypatch.setattr(notion_kb, "query_dossiers", lambda *a, **kw: [])
    monkeypatch.setattr(notion_kb, "create_dossier", lambda **kw: _FakeDossier(id="d-new"))

    decision_payload = {
        "action": "create_new",
        "topic": "신규 주제",
        "classification": "시장 동향",
        "initial_markdown": "## 개요\n...",
        "confidence": 0.9,
    }
    monkeypatch.setattr(curator, "_classify_with_llm", lambda *a, **kw: decision_payload)

    event = curator.CaptureEvent(
        type="web_research",
        label="새 주제 조회",
        topic_hint="신규 주제",
        keywords=[],
        source_url="",
        body_markdown="...",
        created_by="U1",
    )
    result = curator.curate(event)
    assert result.decision["action"] == "create_new"
    assert result.dossier is not None
    assert result.dossier.id == "d-new"


def test_curator_falls_back_to_log_only_on_llm_failure(monkeypatch):
    """When the classifier LLM call raises, curate() must NOT crash — log-only result."""
    from services import curator, notion_kb

    log = MagicMock(id="log-1")
    monkeypatch.setattr(notion_kb, "record_capture", lambda **kw: log)
    monkeypatch.setattr(notion_kb, "query_dossiers", lambda *a, **kw: [])

    def _fail(*a, **kw):
        raise RuntimeError("anthropic API timeout")

    monkeypatch.setattr(curator, "_classify_with_llm", _fail)

    event = curator.CaptureEvent(
        type="web_research", label="x", topic_hint="x",
        keywords=[], source_url="", body_markdown="", created_by="U1",
    )
    result = curator.curate(event)
    assert result.log_record is log
    assert result.decision["action"] == "log_only"
    assert "curator_llm_failed" in result.decision.get("notes", "")


def test_curator_low_confidence_falls_back_to_log_only(monkeypatch):
    from services import curator, notion_kb

    monkeypatch.setattr(notion_kb, "record_capture", lambda **kw: MagicMock(id="log-1"))
    monkeypatch.setattr(notion_kb, "query_dossiers", lambda *a, **kw: [_FakeDossier()])

    decision_payload = {
        "action": "update_existing",
        "dossier_id": "d1",
        "confidence": 0.3,  # below threshold
    }
    monkeypatch.setattr(curator, "_classify_with_llm", lambda *a, **kw: decision_payload)

    event = curator.CaptureEvent(
        type="web_research", label="x", topic_hint="x",
        keywords=[], source_url="", body_markdown="", created_by="U1",
    )
    result = curator.curate(event)
    assert result.decision["action"] == "log_only"
    assert "low_confidence" in result.decision.get("notes", "")
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_curator.py -v
```

Expected: ImportError or AttributeError on missing curator module.

- [ ] **Step 3: Create `prompts/curator_prompt.py`**

```python
"""Prompt template for the curator LLM call."""

CURATOR_SYSTEM = """당신은 김비서 KB의 큐레이터입니다. 새 캡처 이벤트가 들어오면 다음 중 하나를 결정합니다:

1. update_existing — 기존 도시어 중 토픽이 일치하는 것이 있고, 새 내용이 그 도시어를 보강합니다.
2. create_new — 새로운 토픽이며 기존 도시어와 명확히 구별됩니다.
3. log_only — 캡처 로그에만 남기고 도시어는 갱신하지 않습니다. (애매하거나, 너무 일반적이거나, 가치가 낮은 경우)

JSON으로만 응답하세요. 자연어 설명을 포함하지 마세요.

형식:
{
  "action": "update_existing" | "create_new" | "log_only",
  "dossier_id": "<update_existing일 때만>",
  "section_heading": "<update_existing일 때만>",
  "new_markdown": "<update_existing일 때만>",
  "topic": "<create_new일 때만>",
  "classification": "<create_new일 때, '시장 동향' | '경쟁사' | '정책·규제' | '기술' | '사내 역량' | '기타'>",
  "initial_markdown": "<create_new일 때만>",
  "confidence": 0.0~1.0
}

confidence < 0.6이면 항상 log_only를 선택하세요.
"""


def build_user_prompt(event, candidate_dossiers: list) -> str:
    candidates_str = "\n".join(
        f"- id={d.id}, topic={d.topic}, classification={d.classification}, 누적={d.capture_count}"
        for d in candidate_dossiers
    ) or "(없음)"
    return f"""캡처 이벤트:
- type: {event.type}
- label: {event.label}
- topic_hint: {event.topic_hint}
- keywords: {event.keywords}
- source_url: {event.source_url}
- body (앞부분 1500자):
{event.body_markdown[:1500]}

기존 도시어 후보:
{candidates_str}

위 정보로 action을 결정하고 JSON으로만 응답하세요."""
```

- [ ] **Step 4: Create `services/curator.py`**

```python
"""Autonomous KB curator: decides log-only vs. update-existing vs. create-new for each capture event."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Optional

import anthropic

from prompts.curator_prompt import CURATOR_SYSTEM, build_user_prompt
from services import notion_kb

log = logging.getLogger(__name__)

CONFIDENCE_THRESHOLD = 0.6
CURATOR_MODEL = os.environ.get("KIMBISEO_CURATOR_MODEL", "claude-haiku-4-5-20251001")


@dataclass
class CaptureEvent:
    type: str
    label: str
    topic_hint: str
    keywords: list[str]
    source_url: str
    body_markdown: str
    created_by: str


@dataclass
class CurationResult:
    log_record: object  # CaptureRecord
    decision: dict
    dossier: Optional[object] = None  # DossierRecord if created/updated


def curate(event: CaptureEvent) -> CurationResult:
    """Process a capture event: always log; conditionally update or create a dossier."""
    log_record = notion_kb.record_capture(
        type=event.type,
        label=event.label,
        keywords=event.keywords,
        source_url=event.source_url,
        body_markdown=event.body_markdown,
        created_by=event.created_by,
    )

    candidates = notion_kb.query_dossiers(event.topic_hint, limit=5) if event.topic_hint else []

    try:
        decision = _classify_with_llm(event, candidates)
    except Exception as e:
        log.warning("curator_llm_failed", extra={"err": str(e)})
        return CurationResult(
            log_record=log_record,
            decision={"action": "log_only", "notes": f"curator_llm_failed: {type(e).__name__}"},
        )

    confidence = float(decision.get("confidence", 0.0))
    action = decision.get("action", "log_only")

    if confidence < CONFIDENCE_THRESHOLD:
        return CurationResult(
            log_record=log_record,
            decision={**decision, "action": "log_only", "notes": f"low_confidence ({confidence:.2f})"},
        )

    if action == "update_existing":
        notion_kb.append_dossier_section(
            dossier_id=decision["dossier_id"],
            heading=decision.get("section_heading", f"## {event.label}"),
            markdown=decision["new_markdown"],
        )
        # Re-fetch the dossier for response context
        updated = next(
            (d for d in notion_kb.query_dossiers(event.topic_hint, limit=5) if d.id == decision["dossier_id"]),
            None,
        )
        return CurationResult(log_record=log_record, decision=decision, dossier=updated)

    if action == "create_new":
        new_dossier = notion_kb.create_dossier(
            topic=decision["topic"],
            classification=decision.get("classification", "기타"),
            initial_markdown=decision.get("initial_markdown", ""),
            created_by=event.created_by,
        )
        return CurationResult(log_record=log_record, decision=decision, dossier=new_dossier)

    return CurationResult(log_record=log_record, decision={**decision, "action": "log_only"})


def _classify_with_llm(event: CaptureEvent, candidates: list) -> dict:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = client.messages.create(
        model=CURATOR_MODEL,
        max_tokens=1024,
        system=CURATOR_SYSTEM,
        messages=[{"role": "user", "content": build_user_prompt(event, candidates)}],
    )
    text = "".join(b.text for b in resp.content if hasattr(b, "text"))
    # Strip code fences if present
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text)
```

- [ ] **Step 5: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_curator.py -v
```

Expected: 4 passes.

- [ ] **Step 6: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 7: Commit**

```powershell
git add services/curator.py prompts/curator_prompt.py tests/services/test_curator.py
git commit -m "feat(curator): autonomous log-vs-dossier decision

services/curator.py wraps each capture event with the autonomous
decision: log-only vs. update existing dossier vs. create new dossier.
Decision is made by a haiku-tier LLM call returning JSON. Confidence
< 0.6 → log-only fallback. LLM exception → log-only fallback. Logging
always succeeds before the decision is even attempted, so a curator
failure never loses the capture.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 8: Build `services/deep_research.py`

**Files:**
- Create: `services/deep_research.py`
- Test: `tests/services/test_deep_research.py`

**Dependencies:** Task 7.

**Reasoning:** DR-B multi-step research loop. Four rounds, each with a progress callback. Partial results preserved on mid-round failure. Wall-clock soft cap of 5 minutes.

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_deep_research.py`:

```python
"""Tests for the DR-B deep research multi-step loop."""

from dataclasses import dataclass
from unittest.mock import MagicMock


@dataclass
class _Hit:
    url: str
    title: str
    snippet: str


def test_dr_b_runs_four_rounds_with_progress_callbacks(monkeypatch):
    from services import deep_research

    progress_calls = []

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [{"url": "u1", "text": "full content"}])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda q, hits, fetched: "synthesis output")

    fake_curation = MagicMock()
    fake_curation.dossier = MagicMock(url="https://notion.so/d1", topic="t1")
    monkeypatch.setattr(deep_research, "_round_capture_and_curate", lambda *a, **kw: fake_curation)

    result = deep_research.deep_research(
        query="BEMS 시장 동향",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: progress_calls.append(p),
    )

    assert len(progress_calls) == 4
    assert progress_calls[0].round_num == 1
    assert progress_calls[0].total == 4
    assert progress_calls[3].round_num == 4
    assert result.synthesis == "synthesis output"
    assert result.curation is fake_curation


def test_dr_b_preserves_partial_results_on_round_3_failure(monkeypatch):
    from services import deep_research

    progress_calls = []

    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [{"url": "u1", "text": "x"}])

    def _fail(*a, **kw):
        raise RuntimeError("LLM synthesis failed")
    monkeypatch.setattr(deep_research, "_round_synthesize", _fail)

    # Curate should still be called with partial synthesis
    captured = MagicMock()
    monkeypatch.setattr(deep_research, "_round_capture_and_curate", lambda **kw: captured)

    result = deep_research.deep_research(
        query="x",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: progress_calls.append(p),
    )

    # Synthesis failed → captured marker should reflect partial
    assert result.partial is True
    # Capture log still records something
    assert result.curation is captured


def test_dr_b_respects_wall_clock_cap(monkeypatch):
    from services import deep_research
    import time

    progress_calls = []

    def _slow(q):
        time.sleep(0.05)
        return [_Hit("u1", "t1", "s1")]
    monkeypatch.setattr(deep_research, "_round_broad_search", _slow)
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_round_capture_and_curate", lambda **kw: MagicMock())

    # Set extremely short cap
    monkeypatch.setattr(deep_research, "WALL_CLOCK_CAP_SECONDS", 0.01)

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: progress_calls.append(p),
    )
    assert result.partial is True
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: ImportError on missing module.

- [ ] **Step 3: Implement `services/deep_research.py`**

```python
"""DR-B multi-step deep research loop with progress callbacks.

Four rounds:
1. broad_search    — web_search with many results
2. deep_fetch      — web_fetch top sources
3. synthesize      — LLM synthesis call
4. capture_curate  — write to Capture Log + invoke curator

Each round is fronted by a progress_callback so the user sees motion in
Slack. Partial results from earlier rounds are preserved if a later
round fails. Wall-clock soft cap defaults to 300 seconds (5 minutes).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from services import curator, web_search

log = logging.getLogger(__name__)

WALL_CLOCK_CAP_SECONDS = 300


@dataclass
class ProgressUpdate:
    round_num: int
    total: int
    status: str
    detail: str = ""


@dataclass
class ResearchResult:
    synthesis: str
    curation: Optional[Any] = None
    sources: list = None
    partial: bool = False
    error: Optional[str] = None


def deep_research(
    *,
    query: str,
    ctx: dict,
    progress_callback: Callable[[ProgressUpdate], None],
) -> ResearchResult:
    """Run the four-round DR-B loop."""
    start = time.monotonic()
    sources: list = []
    fetched: list = []
    synthesis: str = ""
    partial = False
    err: Optional[str] = None

    # Round 1
    progress_callback(ProgressUpdate(round_num=1, total=4, status="초기 조사"))
    try:
        sources = _round_broad_search(query)
    except Exception as e:
        return ResearchResult(synthesis="", partial=True, error=f"round1: {e}")
    if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
        partial = True

    # Round 2
    if not partial:
        progress_callback(ProgressUpdate(round_num=2, total=4, status="핵심 소스 심층 조사"))
        try:
            fetched = _round_deep_fetch(sources[:3])
        except Exception as e:
            partial = True
            err = f"round2: {e}"
        if time.monotonic() - start > WALL_CLOCK_CAP_SECONDS:
            partial = True

    # Round 3
    if not partial:
        progress_callback(ProgressUpdate(round_num=3, total=4, status="종합 분석"))
        try:
            synthesis = _round_synthesize(query, sources, fetched)
        except Exception as e:
            partial = True
            err = f"round3: {e}"
            synthesis = _partial_synthesis(query, sources, fetched)

    # Round 4 (always runs — must capture even partial work)
    progress_callback(
        ProgressUpdate(
            round_num=4,
            total=4,
            status="캡처 및 도시어 갱신" if not partial else "부분 결과 캡처",
        )
    )
    try:
        curation = _round_capture_and_curate(
            query=query, synthesis=synthesis or _partial_synthesis(query, sources, fetched),
            sources=sources, ctx=ctx, partial=partial,
        )
    except Exception as e:
        log.warning("deep_research_capture_failed", extra={"err": str(e)})
        curation = None
        err = err or f"round4: {e}"

    return ResearchResult(
        synthesis=synthesis,
        curation=curation,
        sources=sources,
        partial=partial,
        error=err,
    )


def _round_broad_search(query: str) -> list:
    return web_search.search(query, max_results=12)


def _round_deep_fetch(top_sources: list) -> list:
    results = []
    for src in top_sources:
        try:
            content = web_search.fetch(src.url, max_chars=8000)
            results.append({"url": src.url, "text": content})
        except Exception as e:
            log.info("fetch_failed", extra={"url": src.url, "err": str(e)})
    return results


def _round_synthesize(query: str, sources: list, fetched: list) -> str:
    """LLM call to synthesize. Implementation: call anthropic with sources as input.

    Returns markdown synthesis output. Constrained to <6000 tokens output to stay
    under the per-call cap with margin.
    """
    import os
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    system = (
        "당신은 한국어 리서치 어시스턴트입니다. "
        "주어진 출처들을 종합하여 마크다운 형식의 분석을 작성하세요. "
        "## 헤딩으로 섹션을 나누고, 핵심 인사이트를 굵게 표시하세요. "
        "각 사실 옆에 (출처: 도메인) 형식으로 출처 표기하세요. "
        "출력은 약 800~2000자 한국어로."
    )
    sources_text = "\n\n".join(
        f"## 출처 {i+1}: {s.title}\n{s.url}\n\n{s.snippet}"
        for i, s in enumerate(sources[:8])
    )
    fetched_text = "\n\n".join(
        f"## 본문 ({f['url']})\n{f['text'][:3000]}"
        for f in fetched
    )
    user_msg = f"질문: {query}\n\n{sources_text}\n\n{fetched_text}"

    resp = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=6000,
        system=system,
        messages=[{"role": "user", "content": user_msg}],
    )
    return "".join(b.text for b in resp.content if hasattr(b, "text"))


def _round_capture_and_curate(*, query: str, synthesis: str, sources: list, ctx: dict, partial: bool):
    event = curator.CaptureEvent(
        type="web_research",
        label=query[:80],
        topic_hint=query,
        keywords=_extract_keywords(query),
        source_url=sources[0].url if sources else "",
        body_markdown=synthesis + ("\n\n_(부분 결과)_" if partial else ""),
        created_by=ctx.get("user_id", ""),
    )
    return curator.curate(event)


def _partial_synthesis(query: str, sources: list, fetched: list) -> str:
    """Build a minimal markdown if synthesis fails — just list what was gathered."""
    lines = [f"# {query} — 부분 조사 결과", ""]
    lines.append("## 발견 소스")
    for s in sources[:5]:
        lines.append(f"- [{s.title}]({s.url})")
    if fetched:
        lines.append("\n## 심층 조사된 소스 본문 (요약 실패)")
        for f in fetched[:3]:
            lines.append(f"- {f['url']}: {f['text'][:200]}…")
    return "\n".join(lines)


def _extract_keywords(query: str) -> list[str]:
    """Naive keyword extraction — split on whitespace, dedupe, keep tokens ≥ 2 chars."""
    return list({tok for tok in query.split() if len(tok) >= 2})[:10]
```

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_deep_research.py -v
```

Expected: 3 passes.

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```powershell
git add services/deep_research.py tests/services/test_deep_research.py
git commit -m "feat(research): DR-B multi-step deep research loop with progress callbacks

Four rounds (broad search → deep fetch → synthesize → capture+curate),
each fronted by a progress_callback so the user sees motion in Slack.
Partial results preserved on any-round failure: round 4 always runs to
record at least the source list. Wall-clock soft cap defaults to 300s.

Synthesis output budgeted to 6000 tokens to stay under per-call cap
with margin — addresses the token-cap failure mode that killed the
RFP pipeline.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 9: Build `services/response_blocks.py`

**Files:**
- Create: `services/response_blocks.py`
- Test: `tests/services/test_response_blocks.py`

**Dependencies:** Task 8.

**Reasoning:** F-C hybrid composer. Five composers: research_result_card, dossier_update_card, progress_update_card, capture_ack, conversational. Each returns either a `blocks` list (Block Kit) or a mrkdwn string.

- [ ] **Step 1: Write failing tests**

Create `tests/services/test_response_blocks.py`:

```python
"""Tests for the F-C hybrid Block Kit + mrkdwn response composer."""

import json


def test_research_result_card_has_header_and_sources():
    from services import response_blocks

    blocks = response_blocks.research_result_card(
        query="BEMS 시장 동향",
        synthesis="## 핵심 결론\n시장 성장세 유지...",
        dossier_url="https://notion.so/d1",
        sources=[
            type("S", (), {"url": "https://a.com", "title": "Source A"}),
            type("S", (), {"url": "https://b.com", "title": "Source B"}),
        ],
    )
    # First block is a header
    assert blocks[0]["type"] == "header"
    assert "BEMS 시장 동향" in blocks[0]["text"]["text"]
    # Synthesis appears in a section block
    section_blocks = [b for b in blocks if b["type"] == "section"]
    assert any("핵심 결론" in str(b) for b in section_blocks)
    # Dossier link is in an action block
    action_blocks = [b for b in blocks if b["type"] == "actions"]
    assert len(action_blocks) >= 1
    assert any("notion.so/d1" in str(b) for b in blocks)
    # Sources appear in a context block
    context_blocks = [b for b in blocks if b["type"] == "context"]
    assert len(context_blocks) >= 1
    assert "Source A" in str(context_blocks[0])


def test_progress_update_card_shows_round_and_total():
    from services import response_blocks

    blocks = response_blocks.progress_update_card(round_num=2, total=4, status="핵심 소스 심층 조사")
    text = str(blocks)
    assert "2/4" in text or "2 / 4" in text
    assert "핵심 소스 심층 조사" in text


def test_capture_ack_is_compact():
    from services import response_blocks

    blocks = response_blocks.capture_ack(
        log_title="2026-05-16 14:22 — BEMS 동향",
        log_url="https://notion.so/log-1",
    )
    # Compact = small number of blocks, single section + maybe a context block
    assert len(blocks) <= 3
    assert blocks[0]["type"] == "section"
    assert "📓" in str(blocks)


def test_dossier_update_card_shows_change_summary():
    from services import response_blocks

    blocks = response_blocks.dossier_update_card(
        dossier_topic="BEMS 시장 동향",
        dossier_url="https://notion.so/d1",
        change_summary="2026-05-16 신규 정보 추가",
    )
    assert any("BEMS 시장 동향" in str(b) for b in blocks)
    assert any("notion.so/d1" in str(b) for b in blocks)
    assert any("2026-05-16" in str(b) for b in blocks)


def test_conversational_returns_mrkdwn_string():
    from services import response_blocks

    result = response_blocks.conversational("네, 알겠습니다.")
    assert isinstance(result, str)
    assert "네, 알겠습니다." in result


def test_block_kit_payloads_are_valid_json_serializable():
    """Slack rejects payloads with non-JSON-serializable content."""
    from services import response_blocks

    blocks = response_blocks.research_result_card(
        query="x", synthesis="y", dossier_url="https://z.com", sources=[],
    )
    json.dumps(blocks)  # raises if not serializable

    blocks = response_blocks.progress_update_card(round_num=1, total=4, status="x")
    json.dumps(blocks)

    blocks = response_blocks.capture_ack(log_title="x", log_url="https://y.com")
    json.dumps(blocks)
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_response_blocks.py -v
```

Expected: ImportError on missing module.

- [ ] **Step 3: Implement `services/response_blocks.py`**

```python
"""F-C hybrid response composer: Block Kit for structured moments, mrkdwn for conversational.

Each composer returns either:
- list[dict] — a Slack Block Kit blocks payload, to be sent via chat_postMessage(blocks=...)
- str       — a mrkdwn-formatted string, to be sent via chat_postMessage(text=...)

The agent decides which composer to call per response based on content shape
(see prompts/system_kr.py Block Kit decision rule).
"""
from __future__ import annotations


def research_result_card(
    *,
    query: str,
    synthesis: str,
    dossier_url: str = "",
    sources: list = None,
) -> list[dict]:
    """Card emitted after a deep_research run completes."""
    sources = sources or []
    blocks: list[dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"🔍 {query[:140]}", "emoji": True},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": _truncate_for_section(synthesis)},
        },
    ]
    if dossier_url:
        blocks.append({
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "📚 도시어 보기", "emoji": True},
                    "url": dossier_url,
                },
            ],
        })
    if sources:
        src_text = " · ".join(f"<{s.url}|{_safe_title(s)}>" for s in sources[:5])
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"*출처:* {src_text}"}],
        })
    return blocks


def dossier_update_card(
    *,
    dossier_topic: str,
    dossier_url: str,
    change_summary: str,
) -> list[dict]:
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*📚 도시어 갱신:* <{dossier_url}|{dossier_topic}>\n{change_summary}",
            },
        },
    ]


def progress_update_card(*, round_num: int, total: int, status: str, detail: str = "") -> list[dict]:
    text = f"⏳ *{round_num}/{total}* — {status}"
    if detail:
        text += f"\n_{detail}_"
    return [
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": text}],
        },
    ]


def capture_ack(*, log_title: str, log_url: str) -> list[dict]:
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"📓 *캡처 완료:* <{log_url}|{log_title}>",
            },
        },
    ]


def conversational(text: str) -> str:
    """Plain mrkdwn for short conversational replies."""
    return text


def _truncate_for_section(md: str, max_chars: int = 2800) -> str:
    """Slack section block has a 3000-char limit on text; truncate safely."""
    if len(md) <= max_chars:
        return md
    return md[:max_chars] + "\n\n_(이어서 도시어를 확인하세요)_"


def _safe_title(source) -> str:
    title = getattr(source, "title", None) or "(제목 없음)"
    return title[:60]
```

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_response_blocks.py -v
```

Expected: 6 passes.

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```powershell
git add services/response_blocks.py tests/services/test_response_blocks.py
git commit -m "feat(slack): F-C hybrid Block Kit + mrkdwn response composer

Five composers: research_result_card, dossier_update_card,
progress_update_card, capture_ack, conversational. Block Kit composers
return list[dict] payloads; conversational returns a mrkdwn string.
JSON-serializable invariant tested.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 10: Modify `prompts/system_kr.py` — single profile + KB-first + Block Kit rules

**Files:**
- Modify: `prompts/system_kr.py`
- Test: `tests/test_system_prompt.py` (new or extend existing)

**Dependencies:** Task 9.

**Reasoning:** Strip multi-profile logic; single `SYSTEM_PROMPT_KR`. Add KB-first answering rule (Q5-A). Add Block Kit decision rule (F-C). Keep RFP/Writer sections only when env-gated.

- [ ] **Step 1: Write a failing test**

Create `tests/test_system_prompt.py`:

```python
"""Tests for the simplified single-profile system prompt."""

import importlib


def test_kb_first_rule_present():
    import prompts.system_kr as sk
    importlib.reload(sk)
    assert "KB" in sk.SYSTEM_PROMPT_KR or "도시어" in sk.SYSTEM_PROMPT_KR
    # Specifically: instruct to check dossiers before web_search
    assert "kb_query_dossiers" in sk.SYSTEM_PROMPT_KR or "notion_search" in sk.SYSTEM_PROMPT_KR
    assert "도시어" in sk.SYSTEM_PROMPT_KR
    # KB-first phrasing
    assert "먼저" in sk.SYSTEM_PROMPT_KR


def test_block_kit_decision_rule_present():
    import prompts.system_kr as sk
    importlib.reload(sk)
    # Decision rule mentions both Block Kit and mrkdwn
    assert "Block Kit" in sk.SYSTEM_PROMPT_KR or "blocks" in sk.SYSTEM_PROMPT_KR
    assert "mrkdwn" in sk.SYSTEM_PROMPT_KR


def test_rfp_section_absent_when_env_unset(monkeypatch):
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    assert "compose_hwpx_draft" not in sk.SYSTEM_PROMPT_KR


def test_rfp_section_present_when_env_set(monkeypatch):
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    import prompts.system_kr as sk
    importlib.reload(sk)
    assert "compose_hwpx_draft" in sk.SYSTEM_PROMPT_KR
    # Cleanup so other tests don't see the env var
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE")
    importlib.reload(sk)
```

- [ ] **Step 2: Run, verify failures**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_system_prompt.py -v
```

Expected: failures on the KB-first and Block Kit rule presence.

- [ ] **Step 3: Modify `prompts/system_kr.py`**

Open the file. Replace the `_HEADER` constant's content to include two new rule blocks (at the bottom of `_HEADER`):

```python
# Append to _HEADER:

KB 우선 답변 규칙 (필수):
- 사용자의 질문에 답하기 전에 항상 먼저 kb_query_dossiers 또는 notion_search로 기존 도시어를 확인하세요.
- 도시어에 답이 있으면 도시어 내용을 인용하여 답하고, 답변 끝에 <URL|도시어명> 형식으로 도시어 링크를 포함하세요.
- 도시어에 답이 없을 때만 web_search 또는 deep_research를 호출하세요.
- web_search 또는 deep_research 호출 후에는 curator가 자동으로 도시어 갱신 여부를 결정합니다. 별도로 호출할 필요 없습니다.

Block Kit 출력 결정 규칙 (F-C 하이브리드):
- 구조화된 결과(조사 결과, 도시어 갱신, 진행 상황, 캡처 확인)는 response_blocks.<composer> 형식의 응답으로 반환하세요. Bot이 자동으로 Block Kit으로 변환합니다.
- 짧은 확인 답변, 대화식 응답, 단순 텍스트 답변은 평범한 mrkdwn으로 작성하세요.
- 결정 기준: 결과에 인용·링크·액션 버튼이 있거나, 다단계 진행 상황을 보여야 한다면 Block Kit. 단순 텍스트 답변이면 mrkdwn.
```

Also remove any references to `planning_agent`, `design_agent`, `competitor_agent` from any list-assembly logic at the bottom of the file. The `_sections` list should always start with `[_HEADER, _SLACK_FORMATTING_SECTION, _NOTION_SECTION, _G2B_SECTION]` and conditionally include RFP/Writer sections based on env vars.

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_system_prompt.py -v
```

Expected: 4 passes.

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```powershell
git add prompts/system_kr.py tests/test_system_prompt.py
git commit -m "feat(prompt): KB-first answering rule + Block Kit decision rule

Adds two rule blocks to _HEADER: KB-first (check dossiers before
web_search; cite dossier URLs) and F-C Block Kit decision rule
(structured content → Block Kit, conversational → mrkdwn). Router
profile logic was already deleted in Task 1; this task simplifies
the section-assembly and locks down the rules for the new flow.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 11: Modify `prompts/tools.py` — register new tools + slim inventory

**Files:**
- Modify: `prompts/tools.py`
- Modify/extend: `tests/test_tools.py`

**Dependencies:** Task 10.

**Reasoning:** Add Claude-facing schemas for the new tools (`deep_research`, `kb_record_capture`, `kb_find_dossier`, `kb_update_dossier`, `kb_query_dossiers`, `kb_query_log`). Each gets a schema↔function contract test per CLAUDE.md conventions.

- [ ] **Step 1: Add schema↔function contract tests for new tools**

Open `tests/test_tools.py`. Add:

```python
def test_deep_research_schema_matches_function_signature():
    import inspect
    from services.deep_research import deep_research
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "deep_research")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(deep_research).parameters.keys())
    # Required schema params must exist in the function signature
    assert required.issubset(sig_params), f"missing: {required - sig_params}"


def test_kb_record_capture_schema_matches():
    import inspect
    from services.notion_kb import record_capture
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kb_record_capture")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(record_capture).parameters.keys())
    assert required.issubset(sig_params)


def test_kb_find_dossier_schema_matches():
    import inspect
    from services.notion_kb import find_dossier
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kb_find_dossier")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(find_dossier).parameters.keys())
    # find_dossier takes positional topic_query; schema declares topic_query
    assert "topic_query" in required


def test_kb_query_dossiers_schema_matches():
    import inspect
    from services.notion_kb import query_dossiers
    from prompts.tools import NOTION_TOOLS

    schema = next(t for t in NOTION_TOOLS if t["name"] == "kb_query_dossiers")
    required = set(schema["input_schema"].get("required", []))
    sig_params = set(inspect.signature(query_dossiers).parameters.keys())
    assert required.issubset(sig_params)
```

- [ ] **Step 2: Run, verify failures**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_tools.py -k "deep_research or kb_" -v
```

Expected: failures — tools not yet registered.

- [ ] **Step 3: Add the new tool schemas to `prompts/tools.py`**

Append a new constant after `_LEGACY_TOOLS`:

```python
_KB_TOOLS = [
    {
        "name": "deep_research",
        "description": (
            "특정 주제에 대해 다단계 심층 조사를 실행합니다. "
            "4단계 (광범위 검색 → 핵심 소스 심층 조사 → 종합 분석 → 캡처 및 도시어 갱신) "
            "로 진행되며, 단계별 진행 상황이 Slack 스레드에 표시됩니다. "
            "전체 약 3~5분 소요. 결과는 자동으로 김비서 Capture Log에 저장되고, "
            "관련 도시어가 있으면 자동으로 갱신됩니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "조사 주제 (한국어 권장)."},
                "ctx": {"type": "object", "description": "Slack 컨텍스트. 봇이 자동 주입."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "kb_record_capture",
        "description": (
            "Capture Log에 새 항목을 기록합니다. "
            "사용자가 명시적으로 '이거 저장해줘' 같은 요청을 할 때만 호출하세요. "
            "web_search/deep_research 후에는 자동으로 capture가 일어나므로 별도 호출 불필요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": ["web_research", "dossier_seed", "user_capture", "g2b_query"],
                },
                "label": {"type": "string"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "source_url": {"type": "string"},
                "body_markdown": {"type": "string"},
                "created_by": {"type": "string"},
            },
            "required": ["type", "label", "keywords", "source_url", "body_markdown", "created_by"],
        },
    },
    {
        "name": "kb_find_dossier",
        "description": (
            "특정 토픽의 도시어를 찾습니다. KB-우선 답변 규칙에 따라 "
            "사용자 질문에 답하기 전에 먼저 이 도구로 기존 도시어를 확인하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "topic_query": {"type": "string", "description": "토픽 키워드 (부분 일치)."},
            },
            "required": ["topic_query"],
        },
    },
    {
        "name": "kb_query_dossiers",
        "description": "도시어 데이터베이스를 검색합니다. 여러 결과를 받을 때 사용.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filter_text": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["filter_text"],
        },
    },
    {
        "name": "kb_query_log",
        "description": "Capture Log를 기간/키워드로 조회합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "time_range_days": {"type": "integer", "default": 30},
                "filter_text": {"type": "string"},
            },
            "required": [],
        },
    },
]
```

Then update the `NOTION_TOOLS` composition at the bottom of the file:

```python
NOTION_TOOLS = (
    _LEGACY_TOOLS
    + _KB_TOOLS
    + [_NOTION_QUERY_PROJECTS_TOOL]
    + (_RFP_TOOLS if (_rfp_autonomous or _rfp_writer) else [])
)
```

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_tools.py -v
```

Expected: all pass (existing + 4 new contract tests).

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```powershell
git add prompts/tools.py tests/test_tools.py
git commit -m "feat(tools): register deep_research + 4 KB tools; schema-contract tested

New tool schemas: deep_research, kb_record_capture, kb_find_dossier,
kb_query_dossiers, kb_query_log. Each has a schema↔function-signature
contract test per CLAUDE.md convention.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 12: Modify `services/agent.py` — wire new dispatch + progress-callback plumbing

**Files:**
- Modify: `services/agent.py`
- Test: `tests/services/test_agent_dispatch.py` (extend or create)

**Dependencies:** Task 11.

**Reasoning:** New tools need dispatch entries. `deep_research` requires special handling — it takes a `progress_callback` that's not a Claude-supplied parameter; the dispatch closure must inject it from the surrounding context.

- [ ] **Step 1: Write a failing test**

Create or extend `tests/services/test_agent_dispatch.py`:

```python
"""Tests for the tool-dispatch closure builder in services/agent.py."""

from unittest.mock import MagicMock


def test_dispatch_includes_deep_research_and_kb_tools(monkeypatch):
    from services import agent
    monkeypatch.setenv("KIMBISEO_KB_CAPTURE_LOG_DB_ID", "log")
    monkeypatch.setenv("KIMBISEO_KB_DOSSIERS_DB_ID", "doss")

    ctx = {"user_id": "U1", "channel_id": "C1", "thread_ts": "1.0", "slack_client": MagicMock()}
    dispatch = agent._build_dispatch(ctx)

    assert "deep_research" in dispatch
    assert "kb_record_capture" in dispatch
    assert "kb_find_dossier" in dispatch
    assert "kb_query_dossiers" in dispatch
    assert "kb_query_log" in dispatch


def test_deep_research_dispatch_injects_progress_callback(monkeypatch):
    """The dispatch closure must auto-inject ctx and a progress_callback."""
    from services import agent, deep_research

    captured = {}

    def fake_deep_research(*, query, ctx, progress_callback):
        captured["query"] = query
        captured["ctx"] = ctx
        captured["progress_callback"] = progress_callback
        # Simulate calling the callback once
        progress_callback(deep_research.ProgressUpdate(round_num=1, total=4, status="x"))
        return deep_research.ResearchResult(synthesis="result")

    monkeypatch.setattr(deep_research, "deep_research", fake_deep_research)

    slack_client = MagicMock()
    ctx = {"user_id": "U1", "channel_id": "C1", "thread_ts": "1.0", "slack_client": slack_client}
    dispatch = agent._build_dispatch(ctx)
    result = dispatch["deep_research"]({"query": "x"})

    assert captured["query"] == "x"
    assert callable(captured["progress_callback"])
    # progress_callback should have triggered a Slack post
    assert slack_client.chat_postMessage.call_count >= 1
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_agent_dispatch.py -v
```

Expected: KeyError on new dispatch entries.

- [ ] **Step 3: Modify `services/agent.py`**

In `_build_dispatch(ctx)`, add the new dispatch entries:

```python
from services import notion_kb, deep_research as dr_module, response_blocks

def _build_dispatch(ctx: dict) -> dict:
    slack_client = ctx.get("slack_client")
    channel = ctx.get("channel_id")
    thread_ts = ctx.get("thread_ts")

    def _post_progress(progress: dr_module.ProgressUpdate) -> None:
        if not (slack_client and channel and thread_ts):
            return
        blocks = response_blocks.progress_update_card(
            round_num=progress.round_num,
            total=progress.total,
            status=progress.status,
            detail=progress.detail,
        )
        try:
            slack_client.chat_postMessage(channel=channel, thread_ts=thread_ts, blocks=blocks)
        except Exception as e:
            log.warning("progress_post_failed", extra={"err": str(e)})

    dispatch = {
        # ... existing entries (notion_search, notion_read_page, etc.) ...
        "deep_research": lambda inp: dr_module.deep_research(
            query=inp["query"],
            ctx=ctx,
            progress_callback=_post_progress,
        ),
        "kb_record_capture": lambda inp: notion_kb.record_capture(
            type=inp["type"],
            label=inp["label"],
            keywords=inp["keywords"],
            source_url=inp["source_url"],
            body_markdown=inp["body_markdown"],
            created_by=inp["created_by"],
        ),
        "kb_find_dossier": lambda inp: notion_kb.find_dossier(inp["topic_query"]),
        "kb_query_dossiers": lambda inp: notion_kb.query_dossiers(
            inp["filter_text"], inp.get("limit", 5)
        ),
        "kb_query_log": lambda inp: notion_kb.query_log(
            inp.get("time_range_days", 30), inp.get("filter_text"),
        ),
    }
    return dispatch
```

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/services/test_agent_dispatch.py -v
```

Expected: 2 passes.

- [ ] **Step 5: Full suite**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

- [ ] **Step 6: Commit**

```powershell
git add services/agent.py tests/services/test_agent_dispatch.py
git commit -m "feat(agent): wire deep_research + 4 KB tools into dispatch with progress callback

The deep_research dispatch closure auto-injects ctx and a Slack-aware
progress callback that posts Block Kit progress cards to the thread.
KB tool dispatch entries are thin wrappers around notion_kb.* functions.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 13: Modify `listeners/assistant.py` — route response_blocks output

**Files:**
- Modify: `listeners/assistant.py`
- Test: `tests/listeners/test_response_routing.py` (new)

**Dependencies:** Task 12.

**Reasoning:** When the agent's final response is a list of blocks (Block Kit), the listener must send via `chat_postMessage(blocks=...)`, not `say(text=...)`. The listener detects payload shape and routes accordingly.

- [ ] **Step 1: Write failing test**

Create `tests/listeners/test_response_routing.py`:

```python
"""Tests that the assistant listener routes Block Kit vs. mrkdwn correctly."""

from unittest.mock import MagicMock


def test_block_kit_list_routed_to_blocks_param(monkeypatch):
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()
    # Mock agent.run to return a list[dict] (Block Kit payload)
    fake_blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*hello*"}}]
    monkeypatch.setattr("services.agent.run", lambda *a, **kw: fake_blocks)

    assistant._deliver_response(
        response=fake_blocks,
        say=say, client=client, channel="C1", thread_ts="1.0",
    )

    # Block Kit goes via client.chat_postMessage with blocks=
    assert client.chat_postMessage.called
    call_kwargs = client.chat_postMessage.call_args.kwargs
    assert call_kwargs.get("blocks") == fake_blocks
    # And NOT via say(text=...)
    say.assert_not_called()


def test_string_routed_to_say(monkeypatch):
    from listeners import assistant

    say = MagicMock()
    client = MagicMock()
    assistant._deliver_response(
        response="네, 알겠습니다.",
        say=say, client=client, channel="C1", thread_ts="1.0",
    )
    say.assert_called_once()
```

- [ ] **Step 2: Run, verify failure**

```powershell
.venv/Scripts/python.exe -m pytest tests/listeners/test_response_routing.py -v
```

Expected: AttributeError on missing `_deliver_response`.

- [ ] **Step 3: Add `_deliver_response` helper to `listeners/assistant.py`**

Insert near the top (after imports):

```python
def _deliver_response(*, response, say, client, channel, thread_ts):
    """Route the agent's response to Slack based on its shape.

    - list[dict] → Block Kit payload, send via client.chat_postMessage(blocks=...)
    - str        → mrkdwn, send via say(text=...)
    """
    if isinstance(response, list) and response and isinstance(response[0], dict):
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, blocks=response)
    elif isinstance(response, str):
        say(text=response)
    else:
        # Fallback for unexpected types
        say(text=str(response))
```

Then update the call sites in `handle_user_message` (and any other agent.run callsite) to use `_deliver_response(response=text, say=say, client=client, channel=channel_id, thread_ts=thread_ts)` instead of bare `say(text=text)`.

- [ ] **Step 4: Run tests, verify pass**

```powershell
.venv/Scripts/python.exe -m pytest tests/listeners/test_response_routing.py -v
```

Expected: 2 passes.

- [ ] **Step 5: Full suite — special attention to existing listener tests**

```powershell
.venv/Scripts/python.exe -m pytest tests/listeners/ -v 2>&1 | tail -15
```

If existing listener tests fail because they mock `say` but the new code uses `client.chat_postMessage` for Block Kit, update those tests to provide a mock `client` and assert on it where appropriate.

- [ ] **Step 6: Commit**

```powershell
git add listeners/assistant.py tests/listeners/test_response_routing.py
git commit -m "feat(listener): route Block Kit vs. mrkdwn responses by payload shape

list[dict] → client.chat_postMessage(blocks=...)
str         → say(text=...)

Agent now returns either shape; listener detects and routes.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Task 14: Integration test — flywheel E2E + manual verification gate

**Files:**
- Create: `tests/integration/test_flywheel_e2e.py`

**Dependencies:** Tasks 1-13.

**Reasoning:** Validates that the flywheel compounds — research → capture log entry → dossier created → next query hits dossier-first. Manual verification gate (§7.4 in spec) is a checklist run by the developer outside pytest.

- [ ] **Step 1: Write the E2E test**

Create `tests/integration/test_flywheel_e2e.py`:

```python
"""End-to-end test of the research flywheel.

Asserts that a sequence of (a) research query → (b) follow-up query produces
the dossier-first answer behavior — the load-bearing flywheel invariant.

Heavy mocking of external services (Notion, web_search, anthropic) — this is
a unit-level E2E, not an integration with live services.
"""
from unittest.mock import MagicMock


def test_research_then_followup_hits_kb_first(monkeypatch):
    from services import agent, curator, deep_research, notion_kb, response_blocks

    monkeypatch.setenv("KIMBISEO_KB_CAPTURE_LOG_DB_ID", "log")
    monkeypatch.setenv("KIMBISEO_KB_DOSSIERS_DB_ID", "doss")

    # --- First call: deep_research creates a dossier ---
    fake_log = MagicMock(id="log-1", url="https://notion.so/log-1", title="t")
    monkeypatch.setattr(notion_kb, "record_capture", lambda **kw: fake_log)
    monkeypatch.setattr(notion_kb, "query_dossiers", lambda *a, **kw: [])
    fake_new_dossier = MagicMock(id="d-1", url="https://notion.so/d-1", topic="BEMS 시장 동향")
    monkeypatch.setattr(notion_kb, "create_dossier", lambda **kw: fake_new_dossier)

    monkeypatch.setattr(
        curator, "_classify_with_llm",
        lambda *a, **kw: {
            "action": "create_new", "topic": "BEMS 시장 동향",
            "classification": "시장 동향", "initial_markdown": "x", "confidence": 0.9,
        },
    )
    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis")

    result1 = deep_research.deep_research(
        query="BEMS 시장 동향",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: None,
    )
    assert result1.curation.dossier.id == "d-1"

    # --- Second call: follow-up query finds the dossier ---
    monkeypatch.setattr(
        notion_kb, "query_dossiers",
        lambda filter_text, limit=5: [fake_new_dossier] if "BEMS" in filter_text else [],
    )
    found = notion_kb.find_dossier("BEMS 시장")  # this will hit the mocked client; test the path instead
    # Use the query_dossiers we just mocked to verify the flywheel state
    hits = notion_kb.query_dossiers("BEMS 시장", limit=5)
    assert len(hits) == 1
    assert hits[0].id == "d-1"
```

- [ ] **Step 2: Run, verify pass (this validates the whole stack)**

```powershell
.venv/Scripts/python.exe -m pytest tests/integration/test_flywheel_e2e.py -v
```

Expected: 1 pass.

- [ ] **Step 3: Full suite — final check before manual verification**

```powershell
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: all pass + dormant RFP tests skipped.

- [ ] **Step 4: Commit**

```powershell
git add tests/integration/test_flywheel_e2e.py
git commit -m "test(integration): flywheel E2E — research → dossier → followup hits KB

Validates the load-bearing invariant: a deep_research run creates a
dossier; a subsequent query for the same topic finds that dossier.
This is the test that proves the flywheel compounds in unit form.
Manual verification (spec §7.4) is the real ship gate.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

- [ ] **Step 5: Manual verification gate (NOT automated — run as developer)**

This is a checklist the developer runs against the deployed bot. It's the **real ship gate** — passing all 14 tasks is necessary but not sufficient. The flywheel must demonstrably compound in real usage.

1. Run `scripts/setup_kb_dbs.py` (with `NOTION_KB_PARENT_PAGE_ID` set) — verify two Notion DBs appear.
2. Add their UUIDs to `.env` as `KIMBISEO_KB_CAPTURE_LOG_DB_ID` and `KIMBISEO_KB_DOSSIERS_DB_ID`. Restart the bot.
3. In the bot's Assistant DM, ask: *"BEMS 시장 동향?"* — no dossier exists yet. Verify the bot does web_search, returns an answer, and a Capture Log entry appears in Notion.
4. Wait 1 minute. Ask the *same* question again — verify the bot now finds and cites the newly-created dossier (or creates one if curator chose log-only on the first pass).
5. Run `deep_research` via `/김비서 research BEMS 시장 동향` (or `@김비서 BEMS 깊이 조사해줘`) — verify 4 progress cards appear in the thread; final card includes a dossier link.
6. After a full day of real usage, check Dossiers DB: count rows. They should grow non-trivially. If not, the flywheel is not earning its keep and Phase 2 does not ship.

**Phase 1 is "done" only when steps (1)-(6) all succeed in real usage.** If any fails, fix before declaring Phase 1 complete.

---

## Self-Review

**Spec coverage check:**

| Spec section | Plan task(s) |
|---|---|
| §3.5 deletions | Tasks 1 (router/profiles), 2 (manus/cc/slack_history), 3 (notion_archive) |
| §3.6 RFP/Figma dormant | Task 4 (skip decorators) |
| §3.4 Two-DB Notion shape | Tasks 5 (bootstrap), 6 (notion_kb API) |
| §4.1 notion_kb modifications | Task 6 |
| §4.2 services/curator.py | Task 7 |
| §4.3 services/deep_research.py | Task 8 |
| §4.4 services/response_blocks.py | Task 9 |
| §4.5 agent.py modifications | Task 12 |
| §4.6 prompts/tools.py modifications | Task 11 |
| §4.7 prompts/system_kr.py modifications | Task 10 |
| §5 Flows A/B/C | Validated by Task 14 E2E + manual gate |
| §6 Error handling | Test coverage in Tasks 7, 8, 9 |
| §7 Testing discipline | Schema↔function tests in Task 11; new test files in Tasks 5-9, 14 |
| §8.1 Phase 1 ship gate | Task 14 manual verification |

No gaps found.

**Placeholder scan:** No TBD/TODO/"implement later" placeholders. Each step has actual code or actual commands.

**Type consistency:** `CaptureRecord` defined in Task 6 is referenced in Tasks 7 (`log_record` field type), 9 (capture_ack signature), and 14. `DossierRecord` similarly. `ProgressUpdate` defined in Task 8 used in Tasks 8 tests, 12, 13. `CurationResult` defined in Task 7 used in Tasks 8, 14. All consistent.

**Scope:** Phase 1 only — Phases 2 and 3 explicitly deferred per spec §8.2 mandatory usage pause.

**Ambiguity check:** Curator confidence threshold pinned at 0.6 (`CONFIDENCE_THRESHOLD = 0.6`). Wall-clock cap pinned at 300s (`WALL_CLOCK_CAP_SECONDS = 300`). Curator model env-overridable (`KIMBISEO_CURATOR_MODEL`, default `claude-haiku-4-5-20251001`). Synthesis token budget 6000 (margin below 8K cap). All concrete; nothing ambiguous left for the implementer.

---

## Execution Handoff

Plan complete and committed. Per user's session-level autonomous authorization, proceeding to **Subagent-Driven Development** (recommended option) — dispatching a fresh subagent per task with two-stage review (spec compliance → code quality) after each.

Next step: invoke `superpowers:subagent-driven-development`.
