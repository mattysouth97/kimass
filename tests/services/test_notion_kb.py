"""Tests for services/notion_kb.py — Notion KB write-back after RFP draft delivery.

Scenarios:
1. env var unset → skip with Korean warning, return None
2. happy path → create_page called with correct title/body, returns URL
3. intake uses Korean key '과업명' instead of 'project_name' → title contains project name
4. create_page raises → swallow, log warning, return None
5. create_page raises with secret token in message → logged warning does NOT contain secret
6. compose_hwp_draft appends notion_backup_url to its return dict
"""

import json
import logging
import os
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_intake(project_name: str = "테스트 과업") -> dict:
    return {
        "project_name": project_name,
        "발주처": "테스트 발주처",
        "제출 기한": "2026-06-30",
    }


def _minimal_draft_result(summary: str = "## 요약\n- 항목 A") -> dict:
    return {
        "hwpx_path": "/tmp/proposal.hwpx",
        "summary_md": summary,
        "unsourced_ratio": 0.05,
        "phase_timings_ms": {"parsers_ms": 100, "outline_ms": 200},
    }


# ---------------------------------------------------------------------------
# Test 1: env var unset → skip + warning
# ---------------------------------------------------------------------------

class TestRecordDraftSkipsWhenEnvUnset:
    def test_returns_none_when_env_unset(self, monkeypatch, caplog):
        monkeypatch.delenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", raising=False)

        # Import after env manipulation to ensure clean state
        from services import notion_kb

        with caplog.at_level(logging.WARNING, logger="kimbiseo.notion_kb"):
            result = notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        assert result is None

    def test_logs_korean_skip_warning_when_env_unset(self, monkeypatch, caplog):
        monkeypatch.delenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", raising=False)

        from services import notion_kb

        with caplog.at_level(logging.WARNING, logger="kimbiseo.notion_kb"):
            notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        messages = " ".join(caplog.messages)
        assert "미설정" in messages or "건너뜁니다" in messages


# ---------------------------------------------------------------------------
# Test 2: happy path — create_page called correctly, URL returned
# ---------------------------------------------------------------------------

class TestRecordDraftHappyPath:
    def test_returns_url_on_success(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-abc")

        from services import notion_kb

        with patch("services.notion_kb._notion.create_page") as mock_create:
            mock_create.return_value = {"id": "page-123", "url": "https://notion.so/abc123"}
            result = notion_kb.record_draft(
                _minimal_intake("EMS 플랫폼"),
                _minimal_draft_result("## 요약\n- EMS 내용"),
            )

        assert result == "https://notion.so/abc123"

    def test_create_page_called_with_rfp_title_prefix(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-abc")

        from services import notion_kb

        with patch("services.notion_kb._notion.create_page") as mock_create:
            mock_create.return_value = {"id": "x", "url": "https://notion.so/x"}
            notion_kb.record_draft(
                _minimal_intake("EMS 플랫폼"),
                _minimal_draft_result("## 요약\n- 항목"),
            )

        call_kwargs = mock_create.call_args.kwargs
        assert call_kwargs["title"].startswith("RFP 초안:")
        assert call_kwargs["parent_page_id"] == "parent-abc"

    def test_create_page_body_contains_summary_md(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-abc")

        from services import notion_kb

        summary = "## 제안서 요약\n- 핵심 항목"
        with patch("services.notion_kb._notion.create_page") as mock_create:
            mock_create.return_value = {"id": "x", "url": "https://notion.so/x"}
            notion_kb.record_draft(_minimal_intake(), _minimal_draft_result(summary))

        call_kwargs = mock_create.call_args.kwargs
        assert summary in call_kwargs["markdown_body"]


# ---------------------------------------------------------------------------
# Test 3: intake uses Korean key '과업명' → title contains project name
# ---------------------------------------------------------------------------

class TestRecordDraftHandlesIntakeWithKoreanKey:
    def test_korean_key_appears_in_title(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-xyz")

        from services import notion_kb

        intake_korean = {"과업명": "EMS 플랫폼"}

        with patch("services.notion_kb._notion.create_page") as mock_create:
            mock_create.return_value = {"id": "p", "url": "https://notion.so/p"}
            notion_kb.record_draft(intake_korean, _minimal_draft_result())

        call_kwargs = mock_create.call_args.kwargs
        assert "EMS 플랫폼" in call_kwargs["title"]


# ---------------------------------------------------------------------------
# Test 4: create_page raises → swallow, return None, log warning
# ---------------------------------------------------------------------------

class TestRecordDraftSwallowsNotionErrors:
    def test_returns_none_on_exception(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-err")

        from services import notion_kb

        with patch("services.notion_kb._notion.create_page", side_effect=Exception("notion API error")):
            result = notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        assert result is None

    def test_does_not_reraise(self, monkeypatch):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-err")

        from services import notion_kb

        # Should not raise — best-effort
        with patch("services.notion_kb._notion.create_page", side_effect=RuntimeError("hard failure")):
            try:
                notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())
            except Exception as exc:
                pytest.fail(f"record_draft raised unexpectedly: {exc}")

    def test_logs_warning_on_exception(self, monkeypatch, caplog):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-err")

        from services import notion_kb

        with patch("services.notion_kb._notion.create_page", side_effect=Exception("notion API error")):
            with caplog.at_level(logging.WARNING, logger="kimbiseo.notion_kb"):
                notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        assert any("백업 실패" in m or "Notion" in m for m in caplog.messages)


# ---------------------------------------------------------------------------
# Test 5: secret token in exception message → sanitized from log
# ---------------------------------------------------------------------------

class TestRecordDraftSwallowsApiWithSecretToken:
    def test_secret_not_in_logged_warning(self, monkeypatch, caplog):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-secret")

        from services import notion_kb

        secret_url = "https://api.notion.com/v1/pages?token=secret_abc123"
        with patch(
            "services.notion_kb._notion.create_page",
            side_effect=Exception(secret_url),
        ):
            with caplog.at_level(logging.WARNING, logger="kimbiseo.notion_kb"):
                notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        all_log_text = " ".join(caplog.messages)
        assert "secret_abc123" not in all_log_text

    def test_url_is_redacted_in_logged_warning(self, monkeypatch, caplog):
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-secret")

        from services import notion_kb

        secret_url = "https://api.notion.com/v1/pages?token=secret_abc123"
        with patch(
            "services.notion_kb._notion.create_page",
            side_effect=Exception(secret_url),
        ):
            with caplog.at_level(logging.WARNING, logger="kimbiseo.notion_kb"):
                notion_kb.record_draft(_minimal_intake(), _minimal_draft_result())

        all_log_text = " ".join(caplog.messages)
        assert "[url-redacted]" in all_log_text


# ---------------------------------------------------------------------------
# Test 6: compose_hwp_draft appends notion_backup_url key to return dict
# ---------------------------------------------------------------------------

class TestComposeHwpDraftAppendsNotionBackupUrl:
    def _run_compose(self, monkeypatch, tmp_path, notion_url: str | None):
        """Helper: run compose_hwp_draft with all heavy phases mocked out."""
        import services.propose_pipeline as _mod
        from services.propose_pipeline import compose_hwp_draft
        from services.run_budget import RunBudget

        # Disable RFP mode so env-level validations don't fire
        monkeypatch.delenv("KIMBISEO_ENABLE_RFP_MODE", raising=False)

        intake = {
            "rfp_path": "tender.hwp",
            "company_deck_path": "deck.pptx",
            "pricing": "fixed",
            "team": "team",
            "differentiators": "diff",
            "win_themes": "win",
        }
        from services.run_context import RunContext
        ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=RunBudget())

        # Mock Anthropic client
        mock_client = MagicMock()
        rfp_block = MagicMock()
        rfp_block.type = "text"
        rfp_block.text = json.dumps({"required_sections": ["A", "B", "C", "D"]})
        rfp_resp = MagicMock()
        rfp_resp.content = [rfp_block]

        outline_block = MagicMock()
        outline_block.type = "text"
        outline_block.text = "## 목차"
        outline_resp = MagicMock()
        outline_resp.content = [outline_block]

        draft_block = MagicMock()
        draft_block.type = "text"
        draft_block.text = "# 제안서\n본문"
        draft_resp = MagicMock()
        draft_resp.content = [draft_block]

        mock_client.messages.create.side_effect = [rfp_resp, outline_resp, draft_resp]

        # subprocess: extractor + lint (all ok)
        empty_proc = MagicMock()
        empty_proc.returncode = 0
        empty_proc.stdout = json.dumps({"text": "parsed"})
        empty_proc.stderr = ""

        lint_proc = MagicMock()
        lint_proc.returncode = 0
        lint_proc.stdout = json.dumps({"unsourced_ratio": 0.0})
        lint_proc.stderr = ""

        # hwpx runner
        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        # notion_kb
        if notion_url is not None:
            mock_record = MagicMock(return_value=notion_url)
        else:
            mock_record = MagicMock(return_value=None)

        with patch("services.propose_pipeline._get_client", return_value=mock_client), \
             patch("subprocess.run", side_effect=[empty_proc, empty_proc, lint_proc]), \
             patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
             patch("services.propose_pipeline.hwpx_runner", mock_runner), \
             patch("services.propose_pipeline.notion_kb.record_draft", mock_record):
            result = compose_hwp_draft(intake, ctx=ctx)

        return result

    def test_notion_backup_url_key_present_when_env_unset(self, monkeypatch, tmp_path):
        monkeypatch.delenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", raising=False)
        monkeypatch.delenv("KIMBISEO_ENABLE_NOTION_KB_BACKUP", raising=False)
        result = self._run_compose(monkeypatch, tmp_path, notion_url=None)
        assert "notion_backup_url" in result
        assert result["notion_backup_url"] is None

    def test_notion_backup_url_key_present_when_env_set(self, monkeypatch, tmp_path):
        # Notion KB backup is opt-in — both parent page ID AND the explicit
        # enable flag are required. Mirrors what users will set in production
        # if they actually want a Notion archive page alongside the file.
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-123")
        monkeypatch.setenv("KIMBISEO_ENABLE_NOTION_KB_BACKUP", "1")
        expected_url = "https://notion.so/draft-abc"
        result = self._run_compose(monkeypatch, tmp_path, notion_url=expected_url)
        assert "notion_backup_url" in result
        assert result["notion_backup_url"] == expected_url

    def test_notion_backup_skipped_when_flag_unset_even_with_parent_page(self, monkeypatch, tmp_path):
        """Default behavior: deliverable is the file, no Notion side-effect.

        Even with KIMBISEO_DRAFTS_PARENT_PAGE_ID set (legacy install state),
        backup is skipped unless KIMBISEO_ENABLE_NOTION_KB_BACKUP=1. This is
        the fix for the surprise-Notion-page bug.
        """
        monkeypatch.setenv("KIMBISEO_DRAFTS_PARENT_PAGE_ID", "parent-123")
        monkeypatch.delenv("KIMBISEO_ENABLE_NOTION_KB_BACKUP", raising=False)
        result = self._run_compose(monkeypatch, tmp_path, notion_url="https://notion.so/should-not-be-used")
        assert result["notion_backup_url"] is None
