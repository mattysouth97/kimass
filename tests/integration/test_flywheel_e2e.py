"""End-to-end test of the research flywheel.

Heavy mocking — this is a unit-level E2E, not a live-services integration.
It asserts the load-bearing invariant: a deep_research run produces a KMS
page that a subsequent kms_query can find. Without that compound behavior,
the flywheel doesn't work.

Real verification (against live Notion / live Anthropic / live web) is the
manual gate documented in spec §7.4 + revised plan §Task 14 Step 5.
"""

from unittest.mock import MagicMock


def test_research_then_followup_finds_kms_page(monkeypatch):
    """Run deep_research; verify a KMS page was written; verify a subsequent kms_query finds it."""
    from services import deep_research, notion_kb, payload_builder  # noqa: F401

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    # --- State the mocks share: simulate KMS as an in-memory list of pages ---
    kms_pages = []

    def fake_record_research_session(**kwargs):
        page = MagicMock(id=f"page-{len(kms_pages) + 1}", url=f"https://notion.so/p{len(kms_pages) + 1}")
        # MagicMock treats 'name' as a special constructor arg — set it as attribute
        page.name = kwargs["name"]
        kms_pages.append(page)
        return page

    def fake_kms_query(filter_text, limit=5):
        return [p for p in kms_pages if filter_text in (p.name or "")][:limit]

    monkeypatch.setattr(notion_kb, "kms_record_research_session", fake_record_research_session)
    monkeypatch.setattr(notion_kb, "kms_query", fake_kms_query)

    # --- Mock the L0–L2 helpers in deep_research ---
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [
        type("H", (), {"url": "https://example.com/a", "title": "Article A", "snippet": "snippet A"})(),
    ])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda q, hits, fetched: "## 핵심\nBEMS 시장 성장세 유지")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])

    progress_calls = []

    # --- Call 1: deep_research creates a KMS page ---
    result1 = deep_research.deep_research(
        query="BEMS 시장 동향",
        ctx={"user_id": "alice_dev"},
        progress_callback=lambda p: progress_calls.append(p),
        tier="normal",
    )

    assert result1.kms_page is not None
    assert "BEMS" in result1.kms_page.name
    assert len(kms_pages) == 1

    # --- Call 2: follow-up kms_query finds it ---
    found = notion_kb.kms_query("BEMS", limit=5)
    assert len(found) == 1
    assert found[0].id == result1.kms_page.id
    # The flywheel compounds: the same query that previously had no hits now returns the dossier we created.


def test_deep_tier_cross_references_existing_kms_pages(monkeypatch):
    """Deep tier (Round 2.5) should query KMS BEFORE writing — proving cross-reference works."""
    from services import deep_research, notion_kb

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    # Pre-existing KMS page (the flywheel has been running for a while)
    existing_page = MagicMock(id="pre-1", url="https://notion.so/pre")
    existing_page.name = "[Research] BEMS Market 2025"

    query_log = []

    def fake_kms_query(filter_text, limit=5):
        query_log.append((filter_text, limit))
        return [existing_page] if "BEMS" in filter_text else []

    monkeypatch.setattr(notion_kb, "kms_query", fake_kms_query)
    monkeypatch.setattr(notion_kb, "kms_record_research_session", lambda **kw: MagicMock(id="new", url=""))
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])

    deep_research.deep_research(
        query="BEMS update",
        ctx={"user_id": "alice_dev"},
        progress_callback=lambda p: None,
        tier="deep",
    )

    # Round 2.5 should have queried KMS at least once
    assert len(query_log) >= 1
    assert any("BEMS update" in q[0] for q in query_log)


def test_phase_c_regression_kms_page_source_field_is_slack(monkeypatch):
    """Phase C regression: after L0–L4 refactor, KMS pages still emit Source='Slack'.

    Per KMS revision §2.1, the bot is the 'raw structured writer' and the
    Source field MUST be 'Slack' so the downstream KMSLinter pipeline can
    identify kimbiseo-written pages. This test asserts the invariant at
    the property-construction layer (deeper than the flywheel-compound
    e2e tests above, which mock kms_record_research_session entirely).
    """
    from services import notion_kb
    from unittest.mock import MagicMock

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "kms-db-id")

    captured_properties = {}
    captured_children = []

    def fake_pages_create(**kwargs):
        captured_properties.update(kwargs.get("properties", {}))
        captured_children.extend(kwargs.get("children", []))
        # Notion API returns a page object with id/url
        return {"id": "new-kms-page", "url": "https://notion.so/new-kms-page"}

    fake_client = MagicMock()
    fake_client.pages.create.side_effect = fake_pages_create

    # _get_client() is the lazy accessor for the module-level _KMS_CLIENT.
    # Monkeypatching _get_client is the cleanest surface: avoids fighting the
    # "if _KMS_CLIENT is None" guard and the NOTION_API_KEY env-var requirement.
    monkeypatch.setattr(notion_kb, "_get_client", lambda: fake_client)

    notion_kb.kms_record_research_session(
        name="[Research] BEMS test",
        query="BEMS market",
        tier="normal",
        inputs=["Web"],
        triggered_by="alice_dev",
        sources=[{"title": "T", "url": "https://example.com", "snippet": "s"}],
        raw_notes_md="## Sources\n- example.com",
        original_link="https://workspace.slack.com/archives/Cxx/p123",
    )

    # The load-bearing invariant — see spec §3.2 / KMS revision §2.1
    assert "Source" in captured_properties, (
        f"Source property missing: {list(captured_properties.keys())}"
    )
    assert captured_properties["Source"]["select"]["name"] == "Slack"


def test_phase1_acceptance_check_essential_modules_importable():
    """Sanity gate: all Phase 1 modules importable without crashing.

    This is the absolute minimum bar for 'Phase 1 ships' — if anything is
    importable now, the integration is at least syntactically valid.
    """
    from services import deep_research as _dr             # noqa: F401
    from services import notion_kb as _nk                 # noqa: F401
    from services import payload_builder as _pb           # noqa: F401
    from services import response_blocks as _rb           # noqa: F401
    from services import agent as _agent                  # noqa: F401
    from prompts import tools as _tools                   # noqa: F401
    from prompts import system_kr as _sk                  # noqa: F401
    from listeners import assistant as _assistant         # noqa: F401

    from config import Config
    from prompts.capabilities import registry

    # The agent tool list is composed by the capability registry.
    tools = registry.build_tools(registry.active_capabilities(Config()))
    assert len(tools) > 0
    # All five new KMS tool names are registered
    names = {t["name"] for t in tools}
    assert "deep_research" in names
    assert "kms_record_slack_thread" in names
    assert "kms_record_research_session" in names
    assert "kms_query" in names
    assert "kms_find_page" in names
    # Old cut tools are absent
    assert "delegate_to_manus" not in names
    assert "delegate_to_claude_code" not in names
    assert "slack_search_history" not in names
    assert "notion_archive_page" not in names
