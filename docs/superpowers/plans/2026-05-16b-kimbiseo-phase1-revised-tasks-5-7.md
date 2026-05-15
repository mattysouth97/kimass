# Kimbiseo Phase 1 — Revised Tasks 5′ / 6′ / 7′ (KMS integration)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to execute these revised tasks. Tasks 5/6/7 in the parent plan ([2026-05-16-kimbiseo-phase1-flywheel-core.md](2026-05-16-kimbiseo-phase1-flywheel-core.md)) are **SUPERSEDED** by Tasks 5′/6′/7′ in this document. Tasks 1-4 (already completed) are unaffected. Tasks 8-14 in the parent plan get minor inline tweaks described in §4 below.

**Spec reference:** [docs/superpowers/specs/2026-05-16b-kimbiseo-kms-integration-revision.md](../specs/2026-05-16b-kimbiseo-kms-integration-revision.md) (KMS revision) — read this in addition to the parent design spec.

**Trigger:** User-provided `slack_integration_guidelines.md` mid-execution. Kimbiseo's role pivots from "AI curator with two new DBs" to "raw structured writer into existing KMS DB; KMS pipeline handles AI synthesis."

**Current state at start of revised execution:**
- Branch: `dev`
- HEAD: `3e68e3c` (revert of `8ee79da`)
- Test baseline: **393 passed, 241 skipped** (back to post-Task-4 state after the revert)
- `.env` requirement: user must set `KIMBISEO_KMS_DB_ID=<32-char-hex>` before Phase 1 ships (instructions in the revision spec §5)

**Conventions (unchanged):** `monkeypatch.setattr` discipline; schema↔function contract tests; Windows `.venv/Scripts/python.exe`; sanitized errors; Slack mrkdwn.

---

## Task 5′ — KMS access verifier script

Replaces the reverted Task 5 (`scripts/setup_kb_dbs.py`). The KMS DB already exists; we don't create it. We verify access at startup-time-equivalent and provide a CLI script so the user can confirm `.env` is wired correctly.

**Files:**
- Create: `scripts/verify_kms_access.py`
- Create: `tests/scripts/test_verify_kms_access.py`
- (`scripts/__init__.py` and `tests/scripts/__init__.py` already exist; no action)

**Dependencies:** None beyond the existing repo state (post-revert at `3e68e3c`).

### Step 1: Write failing tests

Create `tests/scripts/test_verify_kms_access.py`:

```python
"""Tests for scripts/verify_kms_access.py."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def test_check_fails_when_db_id_missing(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.delenv("KIMBISEO_KMS_DB_ID", raising=False)
    result = verify_kms_access.check(client=MagicMock())

    assert result.ok is False
    assert "KIMBISEO_KMS_DB_ID" in result.reason


def test_check_fails_when_db_unreachable(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    client.databases.retrieve.side_effect = Exception("HTTP 404 - not found")

    result = verify_kms_access.check(client=client)
    assert result.ok is False
    assert "404" in result.reason or "unreachable" in result.reason.lower()


def test_check_warns_on_missing_required_properties(monkeypatch):
    """KMS DB exists but is missing one of the required properties."""
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    # Notion DB retrieval returns the schema:
    client.databases.retrieve.return_value = {
        "id": "dbid-1234",
        "title": [{"plain_text": "Test KMS DB"}],
        "properties": {
            "Name": {"type": "title"},
            "Source": {"type": "select"},
            # Missing Original Link, Participants, Date, AI Summary, Tags
        },
    }

    result = verify_kms_access.check(client=client)
    assert result.ok is False
    missing = result.reason
    assert "Original Link" in missing
    assert "Participants" in missing
    assert "Date" in missing


def test_check_passes_when_all_properties_present(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    client.databases.retrieve.return_value = {
        "id": "dbid-1234",
        "title": [{"plain_text": "TheKIE KMS"}],
        "properties": {
            "Name": {"type": "title"},
            "Source": {"type": "select"},
            "Original Link": {"type": "url"},
            "Participants": {"type": "multi_select"},
            "Date": {"type": "date"},
            "AI Summary": {"type": "rich_text"},
            "Tags": {"type": "multi_select"},
        },
    }

    result = verify_kms_access.check(client=client)
    assert result.ok is True
    assert result.db_title == "TheKIE KMS"
```

### Step 2: Run, verify failures

```
.venv/Scripts/python.exe -m pytest tests/scripts/test_verify_kms_access.py -v
```

Expected: ImportError on missing module.

### Step 3: Implement `scripts/verify_kms_access.py`

```python
"""Verify that kimbiseo can reach the configured Notion KMS database.

Run as a smoke test after setting KIMBISEO_KMS_DB_ID:
    .venv/Scripts/python.exe scripts/verify_kms_access.py

Exits 0 on success, 1 on failure with a Korean+English message describing what's wrong.

To find your KMS DB ID:
1. Open the KMS database in Notion as a full page.
2. Copy the URL — it looks like:
   https://www.notion.so/your-workspace/abcdef1234567890abcdef1234567890?v=...
3. The 32-character hex string between the workspace slug and ?v= is the DB ID.
4. Paste into .env as: KIMBISEO_KMS_DB_ID=abcdef1234567890abcdef1234567890
5. In Notion: open the DB → ••• → Connections → add 'kimbiseo' with Read+Update+Insert.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Optional


REQUIRED_PROPERTIES = {
    "Name": "title",
    "Source": "select",
    "Original Link": "url",
    "Participants": "multi_select",
    "Date": "date",
    # AI Summary and Tags are populated by KMSLinter — we don't require their type
    # to be specific, just that they exist
    "AI Summary": None,
    "Tags": None,
}


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""
    db_title: Optional[str] = None


def check(*, client) -> CheckResult:
    """Verify KMS DB is configured, reachable, and has expected properties."""
    db_id = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not db_id:
        return CheckResult(
            ok=False,
            reason="KIMBISEO_KMS_DB_ID env var not set. See module docstring for how to find it.",
        )

    try:
        db = client.databases.retrieve(database_id=db_id)
    except Exception as e:
        return CheckResult(
            ok=False,
            reason=f"KMS database unreachable ({type(e).__name__}): {e}",
        )

    props = db.get("properties", {})
    missing = []
    for required_name, expected_type in REQUIRED_PROPERTIES.items():
        if required_name not in props:
            missing.append(required_name)

    if missing:
        return CheckResult(
            ok=False,
            reason=f"KMS database is missing required properties: {', '.join(missing)}",
        )

    title_arr = db.get("title", [])
    title = title_arr[0].get("plain_text", "Untitled") if title_arr else "Untitled"
    return CheckResult(ok=True, db_title=title)


def main() -> int:
    from notion_client import Client
    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.environ.get("NOTION_API_KEY")
    if not api_key:
        print("ERROR: NOTION_API_KEY not set in .env", file=sys.stderr)
        return 1

    client = Client(auth=api_key)
    result = check(client=client)

    if result.ok:
        print(f"✅ KMS access verified. Database: '{result.db_title}'")
        print(f"   Required properties present: {', '.join(REQUIRED_PROPERTIES.keys())}")
        print(f"   AI Summary + Tags will be populated asynchronously by KMSLinter.")
        return 0

    print(f"❌ KMS access check failed: {result.reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

### Step 4: Run, verify pass

```
.venv/Scripts/python.exe -m pytest tests/scripts/test_verify_kms_access.py -v
```

Expected: 4 passes.

### Step 5: Full suite

```
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

Expected: 393 + 4 = 397 passed, 241 skipped.

### Step 6: Commit

```bash
git add scripts/verify_kms_access.py tests/scripts/test_verify_kms_access.py
git commit -m "$(cat <<'EOF'
feat(kms): KMS database access verifier script

scripts/verify_kms_access.py is the post-revert replacement for the
two-DB bootstrap script that was reverted (8ee79da → 3e68e3c). The KMS
DB already exists in user's Notion workspace; this script confirms
KIMBISEO_KMS_DB_ID is set, the integration can reach the DB, and the
schema has the required properties from slack_integration_guidelines.md
(Name, Source, Original Link, Participants, Date, AI Summary, Tags).

AI Summary + Tags are populated by the KMS's own KMSLinter
asynchronously — kimbiseo writes them blank.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 6′ — Single-KMS writer API in `services/notion_kb.py`

Replaces the parent plan's Task 6 (two-DB management). The KMS is a single DB; kimbiseo writes structured raw pages with KMS-mandated metadata and leaves AI Summary + Tags blank.

**Files:**
- Modify: `services/notion_kb.py`
- Create: `tests/services/test_notion_kb_kms.py`

**Dependencies:** Task 5′ committed.

### Step 1: Write failing tests

Create `tests/services/test_notion_kb_kms.py`:

```python
"""Tests for the KMS writer/reader API in notion_kb.py."""

import datetime as dt
from unittest.mock import MagicMock

import pytest


def _mock_client():
    client = MagicMock()
    client.pages.create.return_value = {
        "id": "page-id-abc",
        "url": "https://notion.so/abc",
    }
    client.databases.query.return_value = {"results": []}
    return client


def test_kms_record_slack_thread_writes_with_required_properties(monkeypatch):
    from services import notion_kb

    client = _mock_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    rec = notion_kb.kms_record_slack_thread(
        name="[Slack] Deployment pipeline error discussion",
        original_link="https://acme.slack.com/archives/C123/p1700000000",
        participants=["alice_dev", "bob_ops"],
        date=dt.datetime(2026, 5, 16, 14, 22),
        body_blocks=[
            {"type": "heading_1", "heading_1": {"rich_text": [{"type": "text", "text": {"content": "Context"}}]}},
        ],
        triggered_by="U12345",
    )

    assert rec.id == "page-id-abc"
    create_kwargs = client.pages.create.call_args.kwargs
    assert create_kwargs["parent"] == {"database_id": "kms-db-id"}
    props = create_kwargs["properties"]
    # Required properties present
    assert "Name" in props
    assert "[Slack] Deployment pipeline error discussion" in str(props["Name"])
    assert props["Source"]["select"]["name"] == "Slack"
    assert props["Original Link"]["url"] == "https://acme.slack.com/archives/C123/p1700000000"
    # Participants is multi_select with usernames
    multi = props["Participants"]["multi_select"]
    names = {m["name"] for m in multi}
    assert "alice_dev" in names
    assert "bob_ops" in names
    # Date present
    assert "Date" in props
    # AI Summary and Tags NOT set (must be left blank for KMSLinter)
    assert "AI Summary" not in props
    assert "Tags" not in props


def test_kms_record_research_session_uses_kimbiseo_in_participants(monkeypatch):
    from services import notion_kb

    client = _mock_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    rec = notion_kb.kms_record_research_session(
        name="[Research] BEMS market trends 2026",
        query="BEMS market trends 2026",
        tier="normal",
        inputs=["Slack thread", "Web"],
        triggered_by="alice_dev",
        sources=[],
        raw_notes_md="raw aggregated text",
    )

    assert rec.id == "page-id-abc"
    props = client.pages.create.call_args.kwargs["properties"]
    participants = {m["name"] for m in props["Participants"]["multi_select"]}
    assert "alice_dev" in participants
    assert "김비서" in participants


def test_kms_record_research_session_deep_tier_includes_kms_in_inputs(monkeypatch):
    from services import notion_kb

    client = _mock_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    rec = notion_kb.kms_record_research_session(
        name="[Deep Research] X",
        query="X",
        tier="deep",
        inputs=["Web", "Notion KMS"],
        triggered_by="alice_dev",
        sources=[],
        raw_notes_md="",
    )

    children = client.pages.create.call_args.kwargs.get("children", [])
    body_text = str(children)
    assert "Web" in body_text
    assert "Notion KMS" in body_text
    assert "Deep" in body_text or "deep" in body_text


def test_kms_query_returns_pages_matching_filter(monkeypatch):
    from services import notion_kb

    fake_page = {
        "id": "p1",
        "url": "https://notion.so/p1",
        "properties": {
            "Name": {"title": [{"text": {"content": "[Research] BEMS X"}}]},
            "Source": {"select": {"name": "Slack"}},
        },
    }
    client = _mock_client()
    client.databases.query.return_value = {"results": [fake_page]}
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    results = notion_kb.kms_query(filter_text="BEMS", limit=5)
    assert len(results) == 1
    assert results[0].id == "p1"
    assert "BEMS" in results[0].name


def test_missing_kms_db_id_fails_fast(monkeypatch):
    from services import notion_kb
    monkeypatch.delenv("KIMBISEO_KMS_DB_ID", raising=False)
    monkeypatch.setattr(notion_kb, "_get_client", lambda: _mock_client())

    with pytest.raises(RuntimeError, match="KIMBISEO_KMS_DB_ID"):
        notion_kb.kms_record_research_session(
            name="x", query="x", tier="normal",
            inputs=["Web"], triggered_by="U1", sources=[], raw_notes_md="",
        )


def test_existing_rfp_backup_api_preserved():
    """Existing functions for RFP-backup must remain importable."""
    from services import notion_kb
    assert hasattr(notion_kb, "record_draft") or hasattr(notion_kb, "_sanitize_error")
```

### Step 2: Run, verify failures

```
.venv/Scripts/python.exe -m pytest tests/services/test_notion_kb_kms.py -v
```

Expected: ImportError/AttributeError on `kms_*` symbols.

### Step 3: Read existing notion_kb.py to preserve its structure

```
Read tool on services/notion_kb.py
```

Note existing imports, the `_sanitize_error` pattern if present, and any existing RFP-backup functions. Your additions must not disturb them.

### Step 4: Extend `services/notion_kb.py` with the KMS API

Append (after existing code; do not duplicate imports already present):

```python
# === KMS writer/reader (Phase 1 — slack_integration_guidelines.md compliant) ===

from __future__ import annotations
import datetime as dt
import os
from dataclasses import dataclass
from typing import Optional

try:
    from notion_client import Client
except ImportError:
    Client = None  # type: ignore

_KMS_CLIENT: Optional["Client"] = None


def _get_client():
    """Lazy notion-client; tests monkeypatch this to a mock."""
    global _KMS_CLIENT
    if _KMS_CLIENT is None:
        if Client is None:
            raise RuntimeError("notion_client not installed")
        _KMS_CLIENT = Client(auth=os.environ["NOTION_API_KEY"])
    return _KMS_CLIENT


def _kms_db_id() -> str:
    val = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not val:
        raise RuntimeError(
            "KIMBISEO_KMS_DB_ID not set. Run scripts/verify_kms_access.py for setup help."
        )
    return val


@dataclass
class KmsPage:
    id: str
    url: str
    name: str = ""


def kms_record_slack_thread(
    *,
    name: str,
    original_link: str,
    participants: list,
    date: dt.datetime,
    body_blocks: list,
    triggered_by: str,
) -> KmsPage:
    """Write a Slack-thread capture to KMS. AI Summary + Tags left blank for KMSLinter."""
    client = _get_client()
    db_id = _kms_db_id()

    multi = [{"name": _slug_for_multiselect(p)} for p in participants if p]
    page = client.pages.create(
        parent={"database_id": db_id},
        properties={
            "Name": {"title": [{"type": "text", "text": {"content": name[:200]}}]},
            "Source": {"select": {"name": "Slack"}},
            "Original Link": {"url": original_link} if original_link else {"url": None},
            "Participants": {"multi_select": multi},
            "Date": {"date": {"start": date.isoformat()}},
        },
        children=body_blocks,
    )
    return KmsPage(id=page["id"], url=page.get("url", ""), name=name)


def kms_record_research_session(
    *,
    name: str,
    query: str,
    tier: str,             # "normal" | "deep"
    inputs: list,          # e.g. ["Slack thread", "Web"] or ["Web", "Notion KMS"]
    triggered_by: str,     # Slack username/handle
    sources: list,         # list of dicts: [{"title": str, "url": str, "snippet": str}]
    raw_notes_md: str,
    original_link: str = "",
) -> KmsPage:
    """Write a research-session page to KMS (raw structured; no bot synthesis)."""
    from services.payload_builder import build_research_session_blocks

    client = _get_client()
    db_id = _kms_db_id()

    body_blocks = build_research_session_blocks(
        query=query, tier=tier, inputs=inputs, triggered_by=triggered_by,
        sources=sources, raw_notes_md=raw_notes_md,
    )

    participants = [_slug_for_multiselect(triggered_by), {"name": "김비서"}]
    # Normalize triggered_by into a multi_select option dict if it isn't already
    if isinstance(participants[0], str):
        participants[0] = {"name": _slug_for_multiselect(participants[0])}

    page = client.pages.create(
        parent={"database_id": db_id},
        properties={
            "Name": {"title": [{"type": "text", "text": {"content": name[:200]}}]},
            "Source": {"select": {"name": "Slack"}},
            "Original Link": {"url": original_link} if original_link else {"url": None},
            "Participants": {"multi_select": participants},
            "Date": {"date": {"start": dt.datetime.now().isoformat()}},
        },
        children=body_blocks,
    )
    return KmsPage(id=page["id"], url=page.get("url", ""), name=name)


def kms_query(filter_text: str, limit: int = 5) -> list:
    """Query KMS for pages matching a name substring."""
    client = _get_client()
    db_id = _kms_db_id()
    resp = client.databases.query(
        database_id=db_id,
        filter={"property": "Name", "title": {"contains": filter_text}},
        page_size=limit,
    )
    out = []
    for r in resp.get("results", []):
        title_arr = r.get("properties", {}).get("Name", {}).get("title", [])
        title = title_arr[0].get("text", {}).get("content", "") if title_arr else ""
        out.append(KmsPage(id=r["id"], url=r.get("url", ""), name=title))
    return out


def kms_find_page(name_query: str) -> Optional[KmsPage]:
    """Best-match single-page lookup."""
    results = kms_query(name_query, limit=1)
    return results[0] if results else None


def _slug_for_multiselect(handle):
    """Normalize a participant value for Notion multi_select option naming."""
    if isinstance(handle, dict):
        return handle
    s = str(handle).strip().lstrip("@")
    return {"name": s[:100]} if not isinstance(s, dict) else s
```

> ⚠ Note: the test `test_kms_record_research_session_uses_kimbiseo_in_participants` asserts the multi_select contains both the triggering user and `"김비서"`. The implementation above builds `participants = [_slug_for_multiselect(triggered_by), {"name": "김비서"}]` — but the first element is a dict from `_slug_for_multiselect`, so the subsequent `isinstance(participants[0], str)` branch is unreachable / dead. Delete that dead branch when implementing; ensure both list elements are `{"name": <str>}` dicts.

### Step 5: Run tests, verify pass

```
.venv/Scripts/python.exe -m pytest tests/services/test_notion_kb_kms.py -v
```

Expected: all 6 tests pass. *Note:* `test_kms_record_research_session_uses_kimbiseo_in_participants` and `test_kms_record_research_session_deep_tier_includes_kms_in_inputs` both call `kms_record_research_session`, which depends on `services.payload_builder.build_research_session_blocks`. The implementer should create a temporary minimal stub of that function *or* implement Task 7′ before running these two tests. **Recommended:** mark the two tests `@pytest.mark.xfail(reason="awaiting Task 7′ payload_builder")` until Task 7′ ships, then remove the xfail decorators.

### Step 6: Full suite

```
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

### Step 7: Commit

```bash
git add services/notion_kb.py tests/services/test_notion_kb_kms.py
git commit -m "$(cat <<'EOF'
feat(kms): single-KMS writer + reader API in notion_kb.py

Adds kms_record_slack_thread / kms_record_research_session / kms_query /
kms_find_page against the existing Notion KMS DB. All writes set the
required properties (Name, Source=Slack, Original Link, Participants,
Date) and leave AI Summary + Tags blank for KMSLinter to populate
asynchronously.

Research sessions include both the triggering user and '김비서' in
Participants for clear attribution. Body blocks come from the
payload_builder (Task 7') — kms_record_research_session has an xfail
guard on two tests pending Task 7' implementation.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## Task 7′ — Deterministic `services/payload_builder.py`

Replaces the parent plan's Task 7 (LLM-driven curator). The KMS pipeline does the AI synthesis; kimbiseo just formats raw inputs into KMS-compliant Notion block payloads. **No LLM call, no decisions.**

**Files:**
- Create: `services/payload_builder.py`
- Create: `tests/services/test_payload_builder.py`

**Dependencies:** Task 6′ committed (so the xfail tests in `test_notion_kb_kms.py` can be re-enabled).

### Step 1: Write failing tests

Create `tests/services/test_payload_builder.py`:

```python
"""Tests for the deterministic KMS payload builder."""


def test_research_session_blocks_have_context_and_sources_sections():
    from services.payload_builder import build_research_session_blocks

    blocks = build_research_session_blocks(
        query="BEMS market trends",
        tier="normal",
        inputs=["Slack thread", "Web"],
        triggered_by="alice_dev",
        sources=[
            {"title": "Article A", "url": "https://a.com", "snippet": "snippet A"},
            {"title": "Article B", "url": "https://b.com", "snippet": "snippet B"},
        ],
        raw_notes_md="raw text",
    )

    # First block: # Context heading
    assert blocks[0]["type"] == "heading_1"
    assert "Context" in str(blocks[0])

    # Context bullets include query, triggered_by, tier, inputs
    body_str = str(blocks[:6])
    assert "BEMS market trends" in body_str
    assert "alice_dev" in body_str
    assert "normal" in body_str.lower() or "Normal" in body_str
    assert "Slack thread" in body_str
    assert "Web" in body_str

    # Has a # Sources heading
    has_sources_heading = any(
        b.get("type") == "heading_1" and "Sources" in str(b) for b in blocks
    )
    assert has_sources_heading

    # Each source becomes a ## heading + bullet block
    all_str = str(blocks)
    assert "Article A" in all_str
    assert "https://a.com" in all_str
    assert "snippet A" in all_str
    assert "Article B" in all_str


def test_slack_thread_blocks_have_context_and_transcript():
    from services.payload_builder import build_slack_thread_blocks

    blocks = build_slack_thread_blocks(
        channel_name="engineering-alerts",
        thread_starter="alice_dev",
        captured_by="bob_user",
        messages=[
            {"user": "alice_dev", "time": "10:05 AM", "text": "We are seeing a spike in 500 errors."},
            {"user": "bob_ops",   "time": "10:07 AM", "text": "Looking into it."},
        ],
    )

    assert blocks[0]["type"] == "heading_1"
    assert "Context" in str(blocks[0])

    body_str = str(blocks)
    assert "engineering-alerts" in body_str
    assert "alice_dev" in body_str
    assert "Transcript" in body_str
    assert "@alice_dev" in body_str
    assert "10:05 AM" in body_str
    assert "spike in 500 errors" in body_str
    assert "@bob_ops" in body_str


def test_no_synthesis_in_payload():
    """Payload builder must NEVER produce inferred / synthesized text — only formatted raw inputs."""
    from services.payload_builder import build_research_session_blocks

    blocks = build_research_session_blocks(
        query="test", tier="normal", inputs=["Web"],
        triggered_by="U1", sources=[], raw_notes_md="",
    )
    body_str = str(blocks)
    # Forbidden synthesis markers
    forbidden = ["Executive Summary", "Root Cause", "Resolution", "Key Takeaways"]
    for marker in forbidden:
        assert marker not in body_str


def test_block_payloads_are_json_serializable():
    """Slack/Notion both reject non-serializable payloads."""
    import json
    from services.payload_builder import build_research_session_blocks, build_slack_thread_blocks

    blocks = build_research_session_blocks(
        query="x", tier="deep", inputs=["Web", "Notion KMS"],
        triggered_by="u", sources=[{"title": "t", "url": "https://u.com", "snippet": "s"}],
        raw_notes_md="raw",
    )
    json.dumps(blocks)

    blocks = build_slack_thread_blocks(
        channel_name="c", thread_starter="t", captured_by="b",
        messages=[{"user": "x", "time": "12:00 PM", "text": "hi"}],
    )
    json.dumps(blocks)
```

### Step 2: Run, verify failures

```
.venv/Scripts/python.exe -m pytest tests/services/test_payload_builder.py -v
```

Expected: ImportError on missing module.

### Step 3: Implement `services/payload_builder.py`

```python
"""Deterministic KMS page-body block builder.

The KMS pipeline (KMSLinter/PageReviser) handles AI synthesis. This module
formats raw inputs (Slack thread messages, web research sources) into the
prescribed KMS body shape:

  # Context  (bulleted metadata)
  # Transcript  OR  # Sources + # Raw Notes  (raw structured content)

NO LLM calls. NO decisions. Just formatting.
"""
from __future__ import annotations
from typing import Iterable


def _heading_1(text: str) -> dict:
    return {
        "type": "heading_1",
        "heading_1": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _heading_2(text: str) -> dict:
    return {
        "type": "heading_2",
        "heading_2": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _bullet(text: str) -> dict:
    return {
        "type": "bulleted_list_item",
        "bulleted_list_item": {"rich_text": _rt(text)},
    }


def _paragraph(text: str) -> dict:
    return {
        "type": "paragraph",
        "paragraph": {"rich_text": _rt(text)},
    }


def _rt(text: str) -> list:
    """Build a rich_text array from a string, handling bold ** ** markers."""
    if "**" not in text:
        return [{"type": "text", "text": {"content": text[:1900]}}]
    parts = []
    chunks = text.split("**")
    for i, chunk in enumerate(chunks):
        if not chunk:
            continue
        annot = {"bold": i % 2 == 1}
        parts.append({
            "type": "text",
            "text": {"content": chunk[:1900]},
            "annotations": annot,
        })
    return parts


def build_research_session_blocks(
    *,
    query: str,
    tier: str,
    inputs: Iterable,
    triggered_by: str,
    sources: list,
    raw_notes_md: str,
) -> list:
    """Build KMS body blocks for a research session page."""
    blocks: list = [
        _heading_1("Context"),
        _bullet(f"**Query:** {query}"),
        _bullet(f"**Triggered by:** @{triggered_by} via 김비서"),
        _bullet(f"**Research tier:** {tier.capitalize()}"),
        _bullet(f"**Inputs:** {', '.join(inputs)}"),
        _heading_1("Sources"),
    ]
    if not sources:
        blocks.append(_paragraph("_(No sources captured.)_"))
    else:
        for i, src in enumerate(sources, start=1):
            title = src.get("title", "(no title)")
            url = src.get("url", "")
            snippet = src.get("snippet", "")
            blocks.append(_heading_2(f"Source {i} — {title}"))
            if url:
                blocks.append(_bullet(f"**URL:** {url}"))
            if snippet:
                blocks.append(_paragraph(snippet[:1500]))
    if raw_notes_md:
        blocks.append(_heading_1("Raw Notes"))
        # Split raw_notes_md into paragraphs; one block per paragraph (cap at ~20)
        paragraphs = [p.strip() for p in raw_notes_md.split("\n\n") if p.strip()]
        for p in paragraphs[:20]:
            blocks.append(_paragraph(p[:1900]))
    return blocks


def build_slack_thread_blocks(
    *,
    channel_name: str,
    thread_starter: str,
    captured_by: str,
    messages: list,
) -> list:
    """Build KMS body blocks for a Slack thread capture page."""
    blocks: list = [
        _heading_1("Context"),
        _bullet(f"**Channel:** #{channel_name}"),
        _bullet(f"**Thread Starter:** @{thread_starter}"),
        _bullet(f"**Captured by:** @{captured_by} via 김비서"),
        _heading_1("Transcript"),
    ]
    for msg in messages[:200]:
        user = msg.get("user", "unknown")
        time = msg.get("time", "")
        text = msg.get("text", "")
        line = f"**@{user} ({time}):** {text}"
        blocks.append(_paragraph(line))
    return blocks
```

### Step 4: Run tests, verify pass

```
.venv/Scripts/python.exe -m pytest tests/services/test_payload_builder.py -v
```

Expected: 4 passes.

### Step 5: Re-enable xfail tests in test_notion_kb_kms.py

Open `tests/services/test_notion_kb_kms.py`. Remove the `@pytest.mark.xfail` decorators added in Task 6′ Step 5. Run:

```
.venv/Scripts/python.exe -m pytest tests/services/test_notion_kb_kms.py -v
```

Expected: all 6 tests pass.

### Step 6: Full suite

```
.venv/Scripts/python.exe -m pytest -q 2>&1 | tail -5
```

### Step 7: Commit

```bash
git add services/payload_builder.py tests/services/test_payload_builder.py tests/services/test_notion_kb_kms.py
git commit -m "$(cat <<'EOF'
feat(kms): deterministic payload_builder for KMS-compliant block payloads

services/payload_builder.py replaces the originally-planned curator.py.
The KMS pipeline (KMSLinter/PageReviser) handles AI synthesis; kimbiseo
just formats raw inputs into the prescribed block structure:

- build_slack_thread_blocks: # Context + # Transcript
- build_research_session_blocks: # Context + # Sources + # Raw Notes

No LLM calls. No decisions. Pure formatting per
slack_integration_guidelines.md.

Also re-enables the xfail tests in test_notion_kb_kms.py that depend on
this module.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
EOF
)"
```

---

## 4. Adjustments to Tasks 8, 10, 11 (in parent plan)

These tasks stay structurally as written in the parent plan but get small content updates:

### Task 8 (`services/deep_research.py`)

Round 4 logic changes:
- **Old:** invoke `curator.curate(CaptureEvent(...))`
- **New:** call `notion_kb.kms_record_research_session(name=..., query=..., tier="deep", inputs=["Web", "Notion KMS"], triggered_by=ctx["user_id"], sources=sources, raw_notes_md=synthesis, original_link=ctx.get("thread_url", ""))`

For **deep** tier, round 2.5 also runs `notion_kb.kms_query(filter_text=query, limit=3)` and includes the resulting KMS pages as additional sources in round 4's input.

Tests in `tests/services/test_deep_research.py` need updating from `_round_capture_and_curate` mocks to `_round_capture_and_kms_write` mocks. Function name and signature change accordingly.

### Task 10 (`prompts/system_kr.py`)

Replace the KB-first rule block with a web-first rule:

```
KMS 활용 규칙 (현재 단계 — KMS 부족):
- 사용자 질문에 답할 때 우선 web_search 또는 deep_research로 외부 자료를 조사하세요.
- 환경변수 KIMBISEO_KMS_PRIMARY=1이 설정된 경우, 먼저 kms_find_page 또는 kms_query로 KMS를 확인하세요.
- 조사 결과는 raw 형식으로 KMS에 자동 기록됩니다 (KMS의 AI 파이프라인이 비동기로 요약·태그를 추가합니다). 봇 측에서 미리 요약하지 마세요 — KMS의 PageReviser가 처리합니다.

답변 작성 시:
- 외부 자료에서 가져온 사실은 출처 URL과 함께 제시하세요.
- 답변 끝에 KMS 페이지 링크를 인용하지 마세요 (KMS가 아직 충분히 갖춰지지 않았습니다). KIMBISEO_KMS_PRIMARY=1이 되면 KMS 인용을 추가하세요.
```

Plus keep the Block Kit decision rule unchanged.

### Task 11 (`prompts/tools.py`)

Tool schemas renamed:
- `kb_record_capture` → **`kms_record_research_session`** (new name in tool registry)
- `kb_find_dossier` → **`kms_find_page`**
- `kb_update_dossier` → **(removed — no in-place dossier updates)**
- `kb_query_dossiers` → **`kms_query`**
- `kb_query_log` → **(removed — no separate log; KMS is single DB)**
- New: **`kms_record_slack_thread`** (used by Phase 3 message-shortcut listener; can add now or in Phase 3)

`deep_research` schema unchanged (it's an opaque tool from Claude's perspective).

Schema↔function contract tests in `tests/test_tools.py` need to match these names.

### Tasks 9, 12, 13, 14

No structural changes. Where they reference the old curator or two-DB names, swap in the KMS equivalents during implementation. Each implementer prompt will be regenerated with the up-to-date names when those tasks are dispatched.

---

## Changelog

- **2026-05-16 (later)**: Initial revision after parent plan's Task 4 completion. Triggered by user-provided `slack_integration_guidelines.md`. Auto-approved per session-level authorization.
