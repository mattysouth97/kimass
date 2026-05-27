"""Tests for the DR-B deep research multi-step loop (KMS-aligned)."""

from dataclasses import dataclass
from unittest.mock import MagicMock


@dataclass
class _Hit:
    url: str
    title: str
    snippet: str


class _FakeAnthropic:
    """Minimal Anthropic stand-in: messages.create() returns a fixed text block.

    Exercises the JSON-parsing helpers (_decompose_query / _plan_research /
    _detect_gaps) without a network call.
    """

    def __init__(self, text):
        self._text = text
        self.messages = self

    def create(self, **kwargs):
        block = type("Block", (), {"text": self._text})()
        return type("Resp", (), {"content": [block]})()


def test_dr_w7_runs_five_stages_with_progress_callbacks(monkeypatch):
    from services import deep_research

    progress_calls = []

    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis output")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    fake_page = MagicMock(id="kms-page-1", url="https://notion.so/k1", name="t")
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: fake_page)

    result = deep_research.deep_research(
        query="BEMS 시장 동향",
        ctx={"user_id": "alice_dev"},
        progress_callback=lambda p: progress_calls.append(p),
        tier="normal",
    )

    assert len(progress_calls) == 5
    assert progress_calls[0].round_num == 1
    assert progress_calls[0].total == 5
    assert progress_calls[4].round_num == 5
    assert result.synthesis == "synthesis output"
    assert result.kms_page is fake_page


def test_dr_b_deep_tier_queries_kms_for_cross_reference(monkeypatch):
    """Deep tier should call kms_query for cross-reference in L2."""
    from services import deep_research, notion_kb

    kms_query_calls = []
    def fake_kms_query(filter_text, limit=3):
        kms_query_calls.append((filter_text, limit))
        return []

    monkeypatch.setattr(notion_kb, "kms_query", fake_kms_query)
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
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
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())

    deep_research.deep_research(
        query="x",
        ctx={"user_id": "U1"},
        progress_callback=lambda p: None,
        tier="normal",
    )

    assert len(kms_query_calls) == 0


def test_dr_w7_preserves_partial_results_on_synthesis_failure(monkeypatch):
    from services import deep_research

    progress_calls = []
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])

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


def test_dr_w7_respects_wall_clock_cap(monkeypatch):
    from services import deep_research
    import time

    def _slow(q):
        time.sleep(0.05)
        return ["sq1"]
    monkeypatch.setattr(deep_research, "_decompose_query", _slow)
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())
    monkeypatch.setattr(deep_research, "WALL_CLOCK_CAP_SECONDS", 0.01)

    progress_calls = []
    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: progress_calls.append(p),
        tier="normal",
    )
    assert result.partial is True
    assert result.kms_page is not None, "L4 must always run to preserve partial-result KMS write"
    l3_emitted = any(p.round_num == 4 for p in progress_calls)
    assert not l3_emitted, "L3 progress should not fire when synthesis is empty"


def test_dr_w7_passes_tier_inputs_to_kms_write(monkeypatch):
    """Deep tier writes with inputs=['Web', 'Notion KMS']; normal with ['Web']."""
    from services import deep_research, notion_kb

    captured_kwargs = {}
    def fake_record(**kw):
        captured_kwargs.update(kw)
        return MagicMock(id="p1", url="", name="")
    monkeypatch.setattr(notion_kb, "kms_record_research_session", fake_record)
    monkeypatch.setattr(notion_kb, "kms_query", lambda *a, **kw: [])
    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis text")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])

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


def test_decompose_query_returns_subquestion_list(monkeypatch):
    """L0 decomposes a question into a 1–5 element sub-question list."""
    from services import deep_research

    class _FakeResp:
        content = [type("B", (), {"text": '["sub_q_1", "sub_q_2", "sub_q_3"]'})()]

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("BEMS 시장 동향")
    assert isinstance(sub_qs, list)
    assert sub_qs == ["sub_q_1", "sub_q_2", "sub_q_3"]


def test_decompose_query_falls_back_to_single_q_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("nope")

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("BEMS")
    assert sub_qs == ["BEMS"]


def test_decompose_query_caps_at_five_subquestions(monkeypatch):
    """Risk #1 mitigation: cap sub-questions at 5 to prevent latency balloon."""
    from services import deep_research

    payload = '["q1", "q2", "q3", "q4", "q5", "q6", "q7"]'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()

    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())
    sub_qs = deep_research._decompose_query("x")
    assert len(sub_qs) == 5


def test_plan_research_returns_queries_per_subquestion(monkeypatch):
    from services import deep_research

    payload = '{"sq1": ["q1a", "q1b"], "sq2": ["q2a"]}'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    plan = deep_research._plan_research(["sq1", "sq2"])
    assert plan == {"sq1": ["q1a", "q1b"], "sq2": ["q2a"]}


def test_plan_research_falls_back_to_identity_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("down")
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    plan = deep_research._plan_research(["sq1", "sq2"])
    assert plan == {"sq1": ["sq1"], "sq2": ["sq2"]}


def test_retrieve_aggregates_hits_across_search_queries(monkeypatch):
    from services import deep_research, web_search

    captured = []
    def fake_search(q, max_results=12, **kw):
        captured.append(q)
        return [{"url": f"u-{q}", "title": q, "snippet": "s"}]
    monkeypatch.setattr(web_search, "web_search", fake_search)

    hits = deep_research._retrieve("sub_q", ["query_a", "query_b"])
    assert len(hits) == 2
    assert captured == ["query_a", "query_b"]


def test_retrieve_skips_failing_subqueries(monkeypatch):
    """One failing query must not crash the whole sub-q retrieval."""
    from services import deep_research, web_search

    def fake_search(q, max_results=12, **kw):
        if q == "bad":
            raise RuntimeError("search api down")
        return [{"url": "u", "title": q, "snippet": "s"}]
    monkeypatch.setattr(web_search, "web_search", fake_search)

    hits = deep_research._retrieve("sq", ["bad", "good"])
    assert len(hits) == 1
    assert hits[0]["title"] == "good"


def test_l2_fan_out_uses_thread_pool_with_max_3_workers(monkeypatch):
    """L2 _l2_fan_out wraps _retrieve in ThreadPoolExecutor(max_workers=3)."""
    from services import deep_research

    calls = []
    def fake_retrieve(sq, qs):
        calls.append(sq)
        return [{"url": f"u-{sq}", "title": sq, "snippet": ""}]
    monkeypatch.setattr(deep_research, "_retrieve", fake_retrieve)

    plan = {"sq1": ["q1"], "sq2": ["q2"], "sq3": ["q3"]}
    all_hits = deep_research._l2_fan_out(plan)
    assert len(all_hits) == 3
    assert set(calls) == {"sq1", "sq2", "sq3"}


def test_detect_gaps_returns_subq_list_with_weak_evidence(monkeypatch):
    from services import deep_research

    payload = '{"gaps": ["sq2"]}'
    class _FakeResp:
        content = [type("B", (), {"text": payload})()]
    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): return _FakeResp()
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    gaps = deep_research._detect_gaps(findings="...", sub_qs=["sq1", "sq2"])
    assert gaps == ["sq2"]


def test_detect_gaps_returns_empty_on_llm_error(monkeypatch):
    from services import deep_research

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**kw): raise RuntimeError("down")
    monkeypatch.setattr(deep_research, "_get_anthropic_client", lambda: _FakeClient())

    gaps = deep_research._detect_gaps(findings="x", sub_qs=["sq1"])
    assert gaps == []


def test_gates_run_after_synthesis_and_result_stores_outcomes(monkeypatch):
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "synthesis output")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    monkeypatch.setattr(deep_research, "_round_capture_to_kms", lambda **kw: MagicMock())

    captured_gates = []
    def fake_cite(*, findings, sources):
        g = dr_gates.GateResult(name="citation", passed=True, failures=[])
        captured_gates.append(g)
        return g
    def fake_contra(*, findings, sources):
        g = dr_gates.GateResult(name="contradiction", passed=True, failures=[])
        captured_gates.append(g)
        return g
    monkeypatch.setattr(dr_gates, "citation_check", fake_cite)
    monkeypatch.setattr(dr_gates, "contradiction_check", fake_contra)

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(result.gates) == 2
    assert result.gates[0].name == "citation"
    assert result.gates[1].name == "contradiction"


def test_evidence_gate_failure_still_writes_kms_advisory(monkeypatch):
    """Advisory contract: a failed gate records a warning INTO the KMS page —
    it never blocks the write.

    Flywheel principle (context.md §0): raw-write to KMS, no bot-side curation.
    A contradiction / unsourced-citation finding is evidence to record, not a
    reason to discard the research session. See deep_research module docstring
    ("L4 ALWAYS runs").
    """
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "stuff (출처: ghost.net)")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])

    kms_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: kms_calls.append(kw) or MagicMock())
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=False,
                                                        failures=["ghost.net"]))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    # Write happened despite the failed gate.
    assert len(kms_calls) == 1
    assert result.kms_page is not None
    # A gate failure is not a pipeline error and not a "partial" run.
    assert result.partial is False
    assert not (result.error and "gate_block" in result.error)
    # The gate finding rode into the capture call as an advisory warning.
    warnings = kms_calls[0]["gate_warnings"]
    assert warnings and any("citation" in w and "ghost.net" in w for w in warnings)


def test_gate_infra_error_does_NOT_block_kms_write(monkeypatch):
    """Advisory contract — gate-LLM error is non-blocking."""
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "x")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    kms_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: kms_calls.append(kw) or MagicMock())
    # Gate returns passed=False BUT with error set → treat as advisory pass
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=False,
                                                        failures=[], error="LLM down"))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    result = deep_research.deep_research(
        query="x", ctx={"user_id": "U1"},
        progress_callback=lambda p: None, tier="normal",
    )
    assert len(kms_calls) == 1  # KMS write happened despite gate "failure"
    assert result.kms_page is not None


def test_decompose_query_tolerates_markdown_fenced_json(monkeypatch):
    """Sonnet wraps JSON in ```json fences despite the 'strict JSON only'
    instruction; _decompose_query must still parse it instead of silently
    falling back to the un-decomposed query."""
    from services import deep_research

    fenced = '```json\n["sub one", "sub two"]\n```'
    monkeypatch.setattr(deep_research, "_get_anthropic_client",
                        lambda: _FakeAnthropic(fenced))
    assert deep_research._decompose_query("원본 질문") == ["sub one", "sub two"]


def test_plan_research_tolerates_markdown_fenced_json(monkeypatch):
    """_plan_research must parse fenced JSON instead of falling back to the
    degraded one-query-per-sub-question plan."""
    from services import deep_research

    fenced = '```json\n{"sq1": ["q1", "q2"]}\n```'
    monkeypatch.setattr(deep_research, "_get_anthropic_client",
                        lambda: _FakeAnthropic(fenced))
    assert deep_research._plan_research(["sq1"]) == {"sq1": ["q1", "q2"]}


def test_detect_gaps_tolerates_markdown_fenced_json(monkeypatch):
    """_detect_gaps must parse fenced JSON instead of silently reporting no gaps."""
    from services import deep_research

    fenced = '```json\n{"gaps": ["sq1"]}\n```'
    monkeypatch.setattr(deep_research, "_get_anthropic_client",
                        lambda: _FakeAnthropic(fenced))
    assert deep_research._detect_gaps(findings="f", sub_qs=["sq1"]) == ["sq1"]


def test_empty_synthesis_logs_warning_and_falls_back(monkeypatch, caplog):
    """When _round_synthesize returns an empty/whitespace string (no exception
    — typically thin or empty L2 sources), deep_research must log a diagnosable
    warning and still write a KMS page built from the partial-synthesis
    fallback rather than capturing an empty body."""
    import logging
    from services import deep_research, dr_gates

    monkeypatch.setattr(deep_research, "_decompose_query", lambda q: ["sq1"])
    monkeypatch.setattr(deep_research, "_plan_research", lambda sub_qs: {"sq1": ["q1"]})
    monkeypatch.setattr(deep_research, "_l2_fan_out", lambda plan: [_Hit("u1", "t1", "s1")])
    monkeypatch.setattr(deep_research, "_round_synthesize", lambda *a: "   ")
    monkeypatch.setattr(deep_research, "_detect_gaps", lambda **kw: [])
    kms_calls = []
    monkeypatch.setattr(deep_research, "_round_capture_to_kms",
                        lambda **kw: kms_calls.append(kw) or MagicMock())
    monkeypatch.setattr(dr_gates, "citation_check",
                        lambda **kw: dr_gates.GateResult(name="citation", passed=True))
    monkeypatch.setattr(dr_gates, "contradiction_check",
                        lambda **kw: dr_gates.GateResult(name="contradiction", passed=True))

    with caplog.at_level(logging.WARNING, logger="services.deep_research"):
        result = deep_research.deep_research(
            query="x", ctx={"user_id": "U1"},
            progress_callback=lambda p: None, tier="normal",
        )
    # KMS page still written despite the empty synthesis.
    assert len(kms_calls) == 1
    assert result.kms_page is not None
    # The occurrence is diagnosable in the logs.
    assert "synthesis_empty" in caplog.text
    # Capture received the non-empty partial-synthesis fallback, not "   ".
    assert kms_calls[0]["synthesis"].strip()
