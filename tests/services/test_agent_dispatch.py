"""Tests for services.agent._execute_tool — dispatching tool_use blocks
to the right services.notion function."""

import os
from unittest.mock import patch, MagicMock

import pytest

from services.agent import _execute_tool
from config import Config
from prompts.capabilities import registry
from prompts.capabilities.proposal import _intake_cache_path
from services.run_budget import RunBudget
from services.run_context import RunContext


def _tool_use(name: str, input_: dict, id_: str = "tu_1"):
    block = MagicMock()
    block.type = "tool_use"
    block.name = name
    block.input = input_
    block.id = id_
    return block


def _fresh_caps():
    """Build capabilities from the *current* environment (not the frozen import-time snapshot).

    Tests that monkeypatch env vars before calling _build_dispatch need a fresh
    capability set; using the module-level _CAPS would ignore the patched env.

    We construct Config directly from env vars rather than calling Config.load(),
    which validates secrets absent in the test environment and always falls back
    to proposal_mode="off", silently ignoring any mode env vars tests have set.
    """
    _rfp_auto = os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1"
    _rfp_wr = os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1"
    _kms = os.environ.get("KIMBISEO_KMS_PRIMARY") == "1"
    _mode = "autonomous" if _rfp_auto else ("interactive" if _rfp_wr else "off")
    config = Config(proposal_mode=_mode, kms_primary=_kms)
    return registry.active_capabilities(config)


def _make_dispatch(**overrides):
    """Build a minimal dispatch dict for pure-tool tests."""
    ctx = RunContext(
        thread_ts="T1",
        channel_id=None,
        slack_client=None,
        budget=RunBudget(),
    )
    d = registry.build_dispatch(_fresh_caps(), ctx)
    d.update(overrides)
    return d


# Convenience alias so tests that reference _build_dispatch directly still work.
def _build_dispatch(ctx):
    return registry.build_dispatch(_fresh_caps(), ctx)


@patch("prompts.capabilities.notion.notion")
def test_dispatch_search(mock_notion):
    mock_notion.search.return_value = [{"id": "x", "title": "T", "url": "u", "last_edited_time": ""}]
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_search", {"query": "EMS", "page_size": 5}), dispatch)

    mock_notion.search.assert_called_once_with(query="EMS", page_size=5)
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "tu_1"
    assert "T" in result["content"]


@patch("prompts.capabilities.notion.notion")
def test_dispatch_read(mock_notion):
    mock_notion.read_page.return_value = {"title": "T", "url": "u", "markdown": "body"}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_read_page", {"page_id": "p1"}), dispatch)

    mock_notion.read_page.assert_called_once_with(page_id="p1")
    assert "body" in result["content"]


@patch("prompts.capabilities.notion.notion")
def test_dispatch_create(mock_notion):
    mock_notion.create_page.return_value = {"id": "new", "url": "https://..."}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use(
        "notion_create_page",
        {"parent_page_id": "parent", "title": "회의록", "markdown_body": "# Agenda"},
    ), dispatch)

    mock_notion.create_page.assert_called_once_with(
        parent_page_id="parent", title="회의록", markdown_body="# Agenda"
    )
    assert "new" in result["content"]


@patch("prompts.capabilities.notion.notion")
def test_dispatch_append(mock_notion):
    mock_notion.append_blocks.return_value = {"appended_block_count": 3}
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use(
        "notion_append_blocks",
        {"page_id": "p", "markdown_body": "note"},
    ), dispatch)

    mock_notion.append_blocks.assert_called_once_with(page_id="p", markdown_body="note")
    assert "3" in result["content"]


@patch("prompts.capabilities.notion.notion")
def test_dispatch_unknown_tool_returns_error(mock_notion):
    dispatch = _make_dispatch()
    result = _execute_tool(_tool_use("notion_delete_page", {}), dispatch)

    assert result["type"] == "tool_result"
    assert result.get("is_error") is True
    assert "unknown tool" in result["content"].lower()


@patch("prompts.capabilities.notion.notion")
def test_dispatch_tool_exception_returns_error_result(mock_notion):
    mock_notion.search.side_effect = RuntimeError("API down")
    dispatch = _make_dispatch()

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}), dispatch)

    assert result.get("is_error") is True
    assert "API down" in result["content"]


# ---------------------------------------------------------------------------
# _sanitize_tool_error (Blocker F)
# ---------------------------------------------------------------------------

def test_sanitize_tool_error_redacts_url():
    """URLs in exception messages must be replaced with [url-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("request failed: https://api.notion.com/v1/pages?token=abc123")
    result = _sanitize_tool_error("notion_search", exc)

    assert "[url-redacted]" in result
    assert "https://" not in result
    assert result.startswith("Tool notion_search failed:")


def test_sanitize_tool_error_redacts_slack_token():
    """Slack bot tokens must be replaced with [token-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("auth error with xoxb-123456-abcdef-GHIJKL")
    result = _sanitize_tool_error("slack_search_history", exc)

    assert "[token-redacted]" in result
    assert "xoxb-" not in result


def test_sanitize_tool_error_redacts_anthropic_token():
    """Anthropic sk-ant- tokens must be replaced with [token-redacted]."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("invalid key sk-ant-api03-XXXXX")
    result = _sanitize_tool_error("compose_hwpx_draft", exc)

    assert "[token-redacted]" in result
    assert "sk-ant-" not in result


def test_sanitize_tool_error_preserves_plain_message():
    """Messages without URLs or tokens are returned unchanged (minus prefix)."""
    from services.agent import _sanitize_tool_error

    exc = RuntimeError("파이프라인 예산 초과")
    result = _sanitize_tool_error("compose_hwpx_draft", exc)

    assert result == "Tool compose_hwpx_draft failed: 파이프라인 예산 초과"


def test_dispatch_tool_error_sanitized_in_response():
    """_execute_tool must use _sanitize_tool_error, not bare str(e)."""
    from services.agent import _execute_tool
    from services.run_budget import RunBudget

    ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())
    dispatch = _build_dispatch(ctx)
    # Inject a handler that raises with a token in the message
    dispatch["notion_search"] = lambda inp: (_ for _ in ()).throw(
        RuntimeError("failed: xoxb-secret-token-abc GET https://api.notion.com/pages")
    )

    result = _execute_tool(_tool_use("notion_search", {"query": "x"}), dispatch)

    assert result.get("is_error") is True
    assert "xoxb-" not in result["content"]
    assert "https://" not in result["content"]
    assert "[token-redacted]" in result["content"] or "[url-redacted]" in result["content"]


def test_run_context_is_frozen():
    """RunContext must be immutable — mutation raises FrozenInstanceError."""
    import dataclasses
    ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.channel_id = "C2"  # type: ignore[misc]


def test_select_model_defaults_to_sonnet():
    """proposal_mode='off' returns the Sonnet default."""
    from config import Config
    from services.agent import _select_model, MODEL
    assert _select_model(Config(proposal_mode="off")) == MODEL == "claude-sonnet-4-5"


def test_select_model_uses_opus_in_writer_mode():
    """proposal_mode='interactive' returns Opus 4.7."""
    from config import Config
    from services.agent import _select_model, MODEL_RFP_WRITER
    assert _select_model(Config(proposal_mode="interactive")) == MODEL_RFP_WRITER == "claude-opus-4-7"


def test_select_model_autonomous_rfp_mode_still_sonnet():
    """proposal_mode='autonomous' keeps Sonnet — only interactive mode upgrades to Opus."""
    from config import Config
    from services.agent import _select_model, MODEL
    assert _select_model(Config(proposal_mode="autonomous")) == MODEL == "claude-sonnet-4-5"


def test_run_uses_planning_profile_for_planning_intent(monkeypatch):
    """run() with a planning-intent message should select the planning profile."""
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
        agent_mod.run(user_text="EMS 제안서 작성해줘", thread_ts="T1")

    assert len(captured["tools"]) >= 8
    tool_names = {t["name"] for t in captured["tools"]}
    assert "notion_search" in tool_names
    assert "g2b_search_bids" in tool_names


def test_run_passes_tools_to_anthropic(monkeypatch):
    """run() passes the single-profile tool list to messages.create."""
    from unittest.mock import MagicMock, patch
    from services import agent as agent_mod

    monkeypatch.delenv("FIGMA_MCP_TOKEN", raising=False)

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

    tool_names = {t["name"] for t in captured["tools"]}
    assert "ask_user_question" in tool_names
    assert "notion_search" in tool_names


@patch("prompts.capabilities.research.web_fetch")
def test_dispatch_web_fetch(mock_web_fetch):
    mock_web_fetch.fetch.return_value = {
        "url": "https://example.com",
        "status": 200,
        "content_type": "text/html",
        "title": "Example",
        "text": "Hello world",
        "truncated": False,
    }
    dispatch = _make_dispatch()

    result = _execute_tool(
        _tool_use("web_fetch", {"url": "https://example.com"}),
        dispatch,
    )

    mock_web_fetch.fetch.assert_called_once_with(url="https://example.com")
    assert result["type"] == "tool_result"
    assert "Hello world" in result["content"]


def test_figma_get_file_is_in_dispatch():
    """All 5 Figma tool keys must be present in the dispatch dict."""
    ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())
    dispatch = _build_dispatch(ctx)
    expected = {
        "figma_get_file",
        "figma_get_nodes",
        "figma_get_image_urls",
        "figma_get_team_components",
        "figma_post_comment",
    }
    missing = expected - set(dispatch.keys())
    assert not missing, f"Missing Figma dispatch keys: {missing}"


# ---------------------------------------------------------------------------
# Fix C — RFP intake cache: extract_rfp caches the full body to a temp file
# and returns only a compact preview; compose_hwpx_draft reads the cache.
# Stops the ~200K-token RFP body from round-tripping through Claude's context.
# ---------------------------------------------------------------------------

class TestRfpIntakeCacheDispatch:
    def _ctx(self):
        return RunContext(
            thread_ts="T_cache_test", channel_id=None, slack_client=None, budget=RunBudget(),
        )

    def test_extract_rfp_caches_full_result_and_returns_compact_view(self, monkeypatch, tmp_path):
        monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

        huge_body = "가" * 50000  # simulate a large RFP body
        full_result = {
            "full_text": huge_body,
            "sections": [{"title": "사업개요", "content": "..."}],
            "detected_fields": {"agency": "한국해양교통안전공단"},
        }
        with patch("services.rfp_extract.extract_rfp", return_value=full_result):
            dispatch = _build_dispatch(self._ctx())
            result = dispatch["extract_rfp"]({"source_kind": "raw_text", "source_value": "x"})

        # Agent-visible result is COMPACT — the 200K body is NOT in it.
        assert "full_text" not in result
        assert result["full_text_chars"] == 50000
        assert len(result["full_text_preview"]) < 2000
        assert result["sections"] == full_result["sections"]
        assert result["detected_fields"] == full_result["detected_fields"]

        # Full result IS cached to the temp file for compose_hwpx_draft.
        import json as _json
        cache = _intake_cache_path("T_cache_test")
        assert cache.exists()
        assert _json.loads(cache.read_text(encoding="utf-8"))["full_text"] == huge_body

    def test_compose_reads_cached_intake_not_agent_echo(self, monkeypatch, tmp_path):
        monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

        import json as _json
        full_intake = {"full_text": "전체 RFP 본문", "sections": [1, 2, 3], "detected_fields": {}}
        _intake_cache_path("T_cache_test").write_text(
            _json.dumps(full_intake, ensure_ascii=False), encoding="utf-8"
        )

        captured = {}

        def _fake_compose(*, intake, ctx, format):
            captured["intake"] = intake
            captured["format"] = format
            return {"output_path": "/tmp/x.hwpx", "summary_md": "s"}

        # Phase D: dispatch routes through propose_orchestrator.propose_and_render
        # (not the legacy compose_hwp_draft anymore — the legacy function lives
        # on for direct callers but the capability dispatch is migrated).
        with patch("services.propose_orchestrator.propose_and_render", side_effect=_fake_compose):
            dispatch = _build_dispatch(self._ctx())
            # Agent echoes back only a truncated preview — must be IGNORED.
            dispatch["compose_hwpx_draft"]({"intake": {"full_text": "잘린 미리보기"}, "format": "pdf"})

        assert captured["intake"] == full_intake  # cached full intake, not the echo
        assert captured["format"] == "pdf"

    def test_compose_falls_back_to_agent_intake_when_no_cache(self, monkeypatch, tmp_path):
        monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

        captured = {}

        def _fake_compose(*, intake, ctx, format):
            captured["intake"] = intake
            return {"output_path": "/tmp/x.hwpx", "summary_md": "s"}

        # Phase D: dispatch routes through propose_orchestrator.propose_and_render.
        with patch("services.propose_orchestrator.propose_and_render", side_effect=_fake_compose):
            dispatch = _build_dispatch(self._ctx())  # no cache file written
            agent_intake = {"full_text": "직접 제공된 intake", "sections": []}
            dispatch["compose_hwpx_draft"]({"intake": agent_intake})

        assert captured["intake"] == agent_intake


# ---------------------------------------------------------------------------
# Task 12 — deep_research + KMS tool dispatch entries
# ---------------------------------------------------------------------------

def _make_ctx(user_id="U1", channel_id="C1", thread_ts="1.0", slack_client=None):
    from unittest.mock import MagicMock
    return RunContext(
        thread_ts=thread_ts,
        channel_id=channel_id,
        slack_client=slack_client or MagicMock(),
        budget=RunBudget(),
        user_id=user_id,
    )


def test_dispatch_includes_deep_research_and_kms_tools(monkeypatch):
    from services import agent
    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "doc-db")

    ctx = _make_ctx()
    dispatch = _build_dispatch(ctx)

    assert "deep_research" in dispatch
    assert "kms_record_slack_thread" in dispatch
    assert "kms_record_research_session" in dispatch
    assert "kms_query" in dispatch
    assert "kms_find_page" in dispatch


def test_deep_research_dispatch_auto_injects_ctx_and_progress(monkeypatch):
    """Dispatch closure must auto-inject ctx + a progress callback into deep_research."""
    from services import agent, deep_research as dr_module
    from unittest.mock import MagicMock

    captured = {}

    def fake_deep_research(*, query, ctx, progress_callback, tier="deep"):
        captured["query"] = query
        captured["ctx"] = ctx
        captured["tier"] = tier
        captured["progress_callback"] = progress_callback
        # Trigger the callback to verify Slack posting plumbing
        progress_callback(dr_module.ProgressUpdate(round_num=1, total=4, status="x"))
        return dr_module.ResearchResult(synthesis="result")

    monkeypatch.setattr(dr_module, "deep_research", fake_deep_research)

    slack_client = MagicMock()
    ctx = _make_ctx(slack_client=slack_client)
    dispatch = _build_dispatch(ctx)
    result = dispatch["deep_research"]({"query": "x"})

    # Claude only sees the result; ctx and progress_callback are injected by the dispatch
    assert captured["query"] == "x"
    assert callable(captured["progress_callback"])
    # The progress callback should have posted a Block Kit card to Slack
    assert slack_client.chat_postMessage.call_count >= 1
    post_kwargs = slack_client.chat_postMessage.call_args.kwargs
    assert post_kwargs.get("channel") == "C1"
    assert post_kwargs.get("thread_ts") == "1.0"
    assert "blocks" in post_kwargs


def test_deep_research_dispatch_defaults_tier_to_deep(monkeypatch):
    """If Claude omits tier, default to 'deep'."""
    from services import agent, deep_research as dr_module
    from unittest.mock import MagicMock

    captured = {}
    monkeypatch.setattr(
        dr_module, "deep_research",
        lambda **kw: (captured.update(kw) or dr_module.ResearchResult(synthesis="x")),
    )

    ctx = _make_ctx()
    dispatch = _build_dispatch(ctx)
    dispatch["deep_research"]({"query": "x"})
    assert captured["tier"] == "deep"


def test_kms_query_dispatch_passes_filter_text(monkeypatch):
    from services import agent, notion_kb
    from unittest.mock import MagicMock

    monkeypatch.setattr(notion_kb, "kms_query", lambda *a, **kw: ["q-result"])
    ctx = _make_ctx()
    dispatch = _build_dispatch(ctx)
    result = dispatch["kms_query"]({"filter_text": "BEMS", "limit": 3})
    assert result == ["q-result"]


def test_kms_record_slack_thread_dispatch_auto_injects_triggered_by(monkeypatch):
    """Dispatch must inject triggered_by from ctx.user_id — Claude only supplies name + original_link."""
    from services import agent, notion_kb
    from unittest.mock import MagicMock

    captured = {}
    def fake_record(**kw):
        captured.update(kw)
        return MagicMock(id="p1")
    monkeypatch.setattr(notion_kb, "kms_record_slack_thread", fake_record)

    ctx = _make_ctx(user_id="U-triggered-by")
    dispatch = _build_dispatch(ctx)
    dispatch["kms_record_slack_thread"]({
        "name": "[Slack] Test",
        "original_link": "https://slack.com/x",
    })
    assert captured["triggered_by"] == "U-triggered-by"
    assert captured["name"] == "[Slack] Test"
