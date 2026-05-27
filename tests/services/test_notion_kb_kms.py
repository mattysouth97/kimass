"""Tests for the KMS writer/reader API in notion_kb.py."""

import datetime as dt
import json
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _reset_kms_caches(monkeypatch):
    """Reset module-level lazy caches between tests.

    notion_kb caches the resolved data_source_id and the notion client after
    first call. Without a reset, a stale cache from a prior test leaks across
    test boundaries — specifically breaks test_missing_kms_db_id_fails_fast
    which expects the resolve path to re-run.
    """
    from services import notion_kb
    monkeypatch.setattr(notion_kb, "_KMS_DS_ID", None)
    monkeypatch.setattr(notion_kb, "_KMS_CLIENT", None)


def _mock_client():
    """Build a Notion client mock with the 2024+ data_sources API.

    data_sources.retrieve returns a truthy MagicMock by default, so the
    notion_kb._kms_data_source_id() resolver treats the env-var value as
    already a data_source_id (which is the common case in current Notion
    workspaces).
    """
    client = MagicMock()
    client.pages.create.return_value = {
        "id": "page-id-abc",
        "url": "https://notion.so/abc",
    }
    client.data_sources.query.return_value = {"results": []}
    # databases.query left as a default MagicMock — tests for kms_query
    # should set data_sources.query explicitly.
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
    # Notion 2024+ data_sources API — env-var value treated as data_source_id
    # because the mock's data_sources.retrieve doesn't raise.
    assert create_kwargs["parent"] == {"data_source_id": "kms-db-id"}
    props = create_kwargs["properties"]
    # Required properties
    assert "Name" in props
    assert "[Slack] Deployment pipeline error discussion" in str(props["Name"])
    assert props["Source"]["select"]["name"] == "Slack"
    assert props["Original Link"]["url"] == "https://acme.slack.com/archives/C123/p1700000000"
    multi = props["Participants"]["multi_select"]
    names = {m["name"] for m in multi}
    assert "alice_dev" in names
    assert "bob_ops" in names
    assert "Date" in props
    # AI Summary and Tags NOT set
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
    assert "deep" in body_text.lower() or "Deep" in body_text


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
    client.data_sources.query.return_value = {"results": [fake_page]}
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
        # Use kms_record_slack_thread (doesn't need payload_builder)
        import datetime as dt2
        notion_kb.kms_record_slack_thread(
            name="x", original_link="", participants=[],
            date=dt2.datetime.now(), body_blocks=[], triggered_by="U1",
        )


def test_existing_notion_kb_api_preserved():
    """Existing functions (RFP-backup record_draft or similar) must remain."""
    from services import notion_kb
    # At least one of the existing public symbols should still be present
    existing_symbols = [
        "record_draft", "_sanitize_error", "record_draft_async",
    ]
    found_any = any(hasattr(notion_kb, sym) for sym in existing_symbols)
    assert found_any, "Existing notion_kb API symbols missing — regression"


def test_kms_record_research_session_accepts_gate_warnings_kwarg():
    """Advisory contract: gate findings ride into the KMS page via the
    gate_warnings kwarg (renamed from the obsolete blocking-era gate_override)."""
    import inspect
    from services.notion_kb import kms_record_research_session
    sig = inspect.signature(kms_record_research_session)
    assert "gate_warnings" in sig.parameters
    assert "gate_override" not in sig.parameters


def test_kms_record_research_session_renders_gate_warnings_into_body(monkeypatch):
    """A gate finding passed via gate_warnings is rendered into the KMS page
    body as a verification-warning section — preserved as evidence."""
    from services import notion_kb

    client = _mock_client()
    monkeypatch.setattr(notion_kb, "_get_client", lambda: client)
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    notion_kb.kms_record_research_session(
        name="[Deep Research] BEMS 시장규모",
        query="BEMS 시장규모",
        tier="deep",
        inputs=["Web"],
        triggered_by="U1",
        sources=[{"title": "t", "url": "https://x.com", "snippet": "s"}],
        raw_notes_md="본문",
        gate_warnings=["contradiction: 출처 간 2026 전망치 상이 ($10.22B vs $7.3B)"],
    )

    children = client.pages.create.call_args.kwargs["children"]
    serialized = json.dumps(children, ensure_ascii=False)
    assert "검증 경고" in serialized
    assert "$10.22B" in serialized
