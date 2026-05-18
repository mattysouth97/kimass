"""Tests for the DR-B deep research multi-step loop (KMS-aligned)."""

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
    fake_page = MagicMock(id="kms-page-1", url="https://notion.so/k1", name="t")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: fake_page)

    result = deep_research.deep_research(
        query="BEMS 시장 동향",
        ctx={"user_id": "alice_dev"},
        progress_callback=lambda p: progress_calls.append(p),
        tier="normal",
    )

    assert len(progress_calls) == 4
    assert progress_calls[0].round_num == 1
    assert progress_calls[0].total == 4
    assert progress_calls[3].round_num == 4
    assert result.synthesis == "synthesis output"
    assert result.kms_page is fake_page


def test_dr_b_deep_tier_queries_kms_for_cross_reference(monkeypatch):
    """Deep tier should call kms_query for cross-reference in Round 2.5."""
    from services import deep_research, notion_kb

    kms_query_calls = []
    def fake_kms_query(filter_text, limit=3):
        kms_query_calls.append((filter_text, limit))
        return []

    monkeypatch.setattr(notion_kb, "kms_query", fake_kms_query)
    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())

    deep_research.deep_research(
        query="BEMS market",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: None,
        tier="deep",
    )

    assert len(kms_query_calls) >= 1
    assert "BEMS market" in kms_query_calls[0][0]


def test_dr_b_normal_tier_does_NOT_query_kms(monkeypatch):
    """Normal tier should skip KMS cross-reference (the KMS is sparse early on)."""
    from services import deep_research, notion_kb

    kms_query_calls = []
    monkeypatch.setattr(notion_kb, "kms_query", lambda *a, **kw: kms_query_calls.append(a) or [])
    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())

    deep_research.deep_research(
        query="x",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: None,
        tier="normal",
    )

    assert len(kms_query_calls) == 0


def test_dr_b_preserves_partial_results_on_round_3_failure(monkeypatch):
    from services import deep_research

    progress_calls = []
    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [{"url": "u1", "text": "x"}])

    def _fail(*a, **kw):
        raise RuntimeError("LLM synthesis failed")
    monkeypatch.setattr(deep_research, "_round_synthesize", _fail)

    captured = MagicMock()
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: captured)

    result = deep_research.deep_research(
        query="x",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: progress_calls.append(p),
        tier="normal",
    )

    assert result.partial is True
    assert result.kms_page is captured  # capture still runs


def test_dr_b_respects_wall_clock_cap(monkeypatch):
    from services import deep_research
    import time

    def _slow(q):
        time.sleep(0.05)
        return [_Hit("u1", "t1", "s1")]
    monkeypatch.setattr(deep_research, "_round_broad_search", _slow)
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())
    monkeypatch.setattr(deep_research, "WALL_CLOCK_CAP_SECONDS", 0.01)

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None,
        tier="normal",
    )
    assert result.partial is True


def test_dr_b_passes_tier_inputs_to_kms_write(monkeypatch):
    """Deep tier writes with inputs=['Web', 'Notion KMS']; normal with ['Web']."""
    from services import deep_research, notion_kb

    captured_kwargs = {}
    def fake_record(**kw):
        captured_kwargs.update(kw)
        return MagicMock(id="p1", url="", name="")
    monkeypatch.setattr(notion_kb, "kms_record_research_session", fake_record)
    monkeypatch.setattr(notion_kb, "kms_query", lambda *a, **kw: [])
    monkeypatch.setattr(deep_research, "_round_broad_search", lambda q: [])
    monkeypatch.setattr(deep_research, "_round_deep_fetch", lambda hits: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis text")

    # Normal tier
    deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert captured_kwargs["tier"] == "normal"
    assert "Web" in captured_kwargs["inputs"]
    assert "Notion KMS" not in captured_kwargs["inputs"]

    captured_kwargs.clear()

    # Deep tier
    deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="deep",
    )
    assert captured_kwargs["tier"] == "deep"
    assert "Web" in captured_kwargs["inputs"]
    assert "Notion KMS" in captured_kwargs["inputs"]


def test_research_result_carries_gates_field():
    """ResearchResult must expose a `gates` field for L3 gate outcomes."""
    from services.deep_research import ResearchResult
    r = ResearchResult(synthesis="x")
    assert hasattr(r, "gates")
    assert r.gates == []  # default empty list
