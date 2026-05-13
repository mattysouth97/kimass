"""
Unit tests for services/propose_pipeline.py

All Anthropic calls are mocked via @patch("services.propose_pipeline._get_client").
All subprocess calls are mocked via @patch("subprocess.run").
All hwpx_runner calls are mocked via @patch("services.propose_pipeline.hwpx_runner").
Path.read_text is patched where reference-prompt files don't exist on dev machines.

Tests cover:
- Happy path return shape
- Korean RuntimeError for missing REFERENCES_DIR when RFP mode enabled
- ProposePipelineNeedsInputError for missing company_deck_path
- extract_hwp.py exit 2 → paste fallback
- required_sections < 3 → canonical fallback + error
- Gap field missing → ProposePipelineNeedsInputError
- Citation lint retry path (exit 1 + ratio >= 0.10)
- HWPX compose chain (md_parser → xml_writer → build)
- RunBudget.check called at phase boundaries
- ctx propagation
"""

import importlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

# ---------------------------------------------------------------------------
# Env setup BEFORE importing the module under test
# ---------------------------------------------------------------------------
_FAKE_REFS_DIR = "/fake/propose/references"
os.environ.setdefault("KIMBISEO_PROPOSE_REFERENCES_DIR", _FAKE_REFS_DIR)
# Ensure RFP mode is OFF by default so import-time side-effects don't fire
os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)

import services.propose_pipeline as _mod
from services.propose_pipeline import (
    ProposePipelineNeedsInputError,
    REFERENCES_DIR,
    compose_hwp_draft,
    _get_client,
    _validate_env_or_raise,
    _parsers_parallel,
    _extract_rfp_structure,
    _check_gap_fields,
    _lint_and_retry,
    _compose_hwpx,
    _build_summary,
    _post_progress,
)
from services.run_budget import RunBudget
from services.run_context import RunContext


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_client(sections=None, outline="## 목차\n| 섹션 | 설명 |\n|---|---|"):
    """Return a mock Anthropic client with configurable responses."""
    if sections is None:
        sections = ["사업 개요", "수행 방법론", "추진 일정", "인력 투입 계획"]

    mock_client = MagicMock()

    # We need different responses per call so use side_effect
    rfp_response = MagicMock()
    rfp_block = MagicMock()
    rfp_block.type = "text"
    rfp_block.text = json.dumps({"required_sections": sections})
    rfp_response.content = [rfp_block]

    outline_response = MagicMock()
    outline_block = MagicMock()
    outline_block.type = "text"
    outline_block.text = outline
    outline_response.content = [outline_block]

    draft_response = MagicMock()
    draft_block = MagicMock()
    draft_block.type = "text"
    draft_block.text = "# 제안서 본문\n\n## 사업 개요\n테스트 제안서 본문입니다."
    draft_response.content = [draft_block]

    mock_client.messages.create.side_effect = [
        rfp_response,
        outline_response,
        draft_response,
    ]
    return mock_client


def _ok_proc(stdout: str = "", returncode: int = 0) -> MagicMock:
    m = MagicMock()
    m.returncode = returncode
    m.stdout = stdout
    m.stderr = ""
    return m


def _full_intake() -> dict:
    return {
        "rfp_path": "tender.hwp",
        "company_deck_path": "deck.pptx",
        "pricing": "협의 후 확정",
        "team": "PM 1명, 개발자 3명",
        "differentiators": "고유 기술 보유",
        "win_themes": "가성비, 경험",
    }


def _make_budget(research_s=600, draft_s=900, compose_s=300) -> RunBudget:
    return RunBudget(research_s=research_s, draft_s=draft_s, compose_s=compose_s)


def _make_ctx(tmp_path=None) -> RunContext:
    budget = _make_budget()
    return RunContext(
        thread_ts="T1",
        channel_id=None,
        slack_client=None,
        budget=budget,
    )


# ---------------------------------------------------------------------------
# Test: ProposePipelineNeedsInputError
# ---------------------------------------------------------------------------

class TestProposePipelineNeedsInputError:
    def test_is_runtime_error(self):
        err = ProposePipelineNeedsInputError(["foo"])
        assert isinstance(err, RuntimeError)

    def test_missing_fields_attribute(self):
        err = ProposePipelineNeedsInputError(["company_deck_path", "team"])
        assert err.missing_fields == ["company_deck_path", "team"]

    def test_message_contains_fields(self):
        err = ProposePipelineNeedsInputError(["pricing"])
        assert "pricing" in str(err)


# ---------------------------------------------------------------------------
# Test: _validate_env_or_raise
# ---------------------------------------------------------------------------

class TestValidateEnvOrRaise:
    def test_no_rfp_mode_does_not_raise(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            _validate_env_or_raise()  # should not raise

    def test_rfp_mode_with_existing_dir_does_not_raise(self, tmp_path):
        with patch.dict(os.environ, {"KIMBISEO_ENABLE_RFP_MODE": "1"}):
            with patch.object(_mod, "REFERENCES_DIR", tmp_path):
                _validate_env_or_raise()  # tmp_path exists, should not raise

    def test_rfp_mode_with_missing_dir_raises_korean_message(self):
        missing = Path("/nonexistent/path/that/does/not/exist/12345")
        with patch.dict(os.environ, {"KIMBISEO_ENABLE_RFP_MODE": "1"}):
            with patch.object(_mod, "REFERENCES_DIR", missing):
                with pytest.raises(RuntimeError) as exc_info:
                    _validate_env_or_raise()
        msg = str(exc_info.value)
        assert "KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다" in msg
        assert ".env 또는 환경 변수를 확인하세요" in msg


# ---------------------------------------------------------------------------
# Test 1: test_missing_references_dir_raises_at_import
#   (triggered at compose_hwp_draft invocation time, not import time)
# ---------------------------------------------------------------------------

class TestMissingReferencesDir:
    def test_missing_references_dir_raises_korean_error(self, tmp_path):
        """RFP mode enabled + missing REFERENCES_DIR → Korean RuntimeError on first call."""
        missing = Path("/nonexistent/12345/refs")
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        with patch.dict(os.environ, {
            "KIMBISEO_ENABLE_RFP_MODE": "1",
            "KIMBISEO_COMPANY_DECK_PATH": "deck.pptx",
        }):
            with patch.object(_mod, "REFERENCES_DIR", missing):
                with pytest.raises(RuntimeError) as exc_info:
                    compose_hwp_draft(intake, ctx=ctx)

        msg = str(exc_info.value)
        assert "KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다" in msg
        assert ".env 또는 환경 변수를 확인하세요" in msg


# ---------------------------------------------------------------------------
# Test 2: test_missing_company_deck_raises_needs_input
# ---------------------------------------------------------------------------

class TestMissingCompanyDeck:
    def test_missing_company_deck_raises_needs_input(self, tmp_path):
        """RFP mode enabled but no deck path → ProposePipelineNeedsInputError."""
        intake = {
            "rfp_path": "tender.hwp",
            # no company_deck_path
            "pricing": "fixed",
            "team": "team",
            "differentiators": "diff",
            "win_themes": "win",
        }
        ctx = _make_ctx(tmp_path)

        with patch.dict(os.environ, {"KIMBISEO_ENABLE_RFP_MODE": "1"}):
            os.environ.pop("KIMBISEO_COMPANY_DECK_PATH", None)
            with patch.object(_mod, "REFERENCES_DIR", tmp_path):
                with pytest.raises(ProposePipelineNeedsInputError) as exc_info:
                    compose_hwp_draft(intake, ctx=ctx)

        assert "company_deck_path" in exc_info.value.missing_fields


# ---------------------------------------------------------------------------
# Test 3: test_extract_hwp_exit_2_triggers_paste_fallback
# ---------------------------------------------------------------------------

class TestExtractHwpExit2:
    def test_exit_2_raises_rfp_paste_fallback(self):
        """extract_hwp.py exit 2 → ProposePipelineNeedsInputError(rfp_paste_fallback)."""
        intake = {"rfp_path": "tender.hwp", "company_deck_path": "deck.pptx"}

        exit2_proc = MagicMock()
        exit2_proc.returncode = 2
        exit2_proc.stdout = ""
        exit2_proc.stderr = "manual paste required"

        with patch("subprocess.run", return_value=exit2_proc):
            with pytest.raises(ProposePipelineNeedsInputError) as exc_info:
                _parsers_parallel(intake)

        assert "rfp_paste_fallback" in exc_info.value.missing_fields


# ---------------------------------------------------------------------------
# Test 4: test_required_sections_under_3_falls_back_to_canonical
# ---------------------------------------------------------------------------

class TestRequiredSectionsUnder3:
    def test_under_3_raises_confirm_canonical(self, tmp_path):
        """Claude returns < 3 required_sections → canonical fallback + error."""
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        mock_client = MagicMock()

        # RFP extractor returns only 2 sections
        rfp_response = MagicMock()
        rfp_block = MagicMock()
        rfp_block.type = "text"
        rfp_block.text = json.dumps({"required_sections": ["섹션A", "섹션B"]})
        rfp_response.content = [rfp_block]
        mock_client.messages.create.return_value = rfp_response

        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", return_value=empty_proc), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""):
                with pytest.raises(ProposePipelineNeedsInputError) as exc_info:
                    compose_hwp_draft(intake, ctx=ctx)

        assert "confirm_canonical_sections" in exc_info.value.missing_fields


# ---------------------------------------------------------------------------
# Test 5: gap field missing → placeholder injection (not raise)
# ---------------------------------------------------------------------------

class TestGapFieldMissing:
    def test_missing_pricing_injects_placeholder(self, tmp_path):
        """Missing 'pricing' in intake → pipeline continues with '[확인 필요]' injected."""
        intake = {
            "rfp_path": "tender.hwp",
            "company_deck_path": "deck.pptx",
            # pricing missing
            "team": "PM 1명",
            "differentiators": "고유 기술",
            "win_themes": "가성비",
        }
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,  # extract_hwp.py
                     empty_proc,  # extract_pptx.py
                     lint_proc,   # citation_lint.py
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        # Pipeline completes successfully
        assert "hwpx_path" in result
        # Placeholder injected into intake
        assert intake["pricing"] == "[확인 필요]"

    def test_all_soft_fields_missing_injects_all_placeholders(self, tmp_path):
        """All soft fields missing → all four injected with '[확인 필요]'."""
        intake = {
            "rfp_path": "tender.hwp",
            "company_deck_path": "deck.pptx",
            # all soft fields missing
        }
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,
                     empty_proc,
                     lint_proc,
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        assert "hwpx_path" in result
        for field in ("pricing", "team", "differentiators", "win_themes"):
            assert intake[field] == "[확인 필요]", f"expected placeholder for {field}"

    def test_check_gap_fields_returns_all_missing(self):
        """_check_gap_fields returns all missing field names."""
        missing = _check_gap_fields({})
        assert set(missing) == {"pricing", "team", "differentiators", "win_themes"}

    def test_check_gap_fields_empty_when_all_present(self):
        """_check_gap_fields returns empty list when all fields present."""
        intake = {
            "pricing": "fixed",
            "team": "team",
            "differentiators": "diff",
            "win_themes": "win",
        }
        assert _check_gap_fields(intake) == []


# ---------------------------------------------------------------------------
# Test 5b: PDF company deck extraction
# ---------------------------------------------------------------------------

class TestPdfCompanyDeck:
    def test_compose_handles_pdf_company_deck(self, tmp_path):
        """PDF company deck → extract_pdf.py called for deck, pipeline completes."""
        intake = {
            "rfp_path": "tender.hwp",
            "company_deck_path": "(주식회사 더키) 2025 회사소개서.pdf",
            "pricing": "협의 후 확정",
            "team": "PM 1명, 개발자 3명",
            "differentiators": "고유 기술 보유",
            "win_themes": "가성비, 경험",
        }
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        hwp_proc = _ok_proc(stdout=json.dumps({"text": "RFP 내용"}))
        deck_proc = _ok_proc(stdout=json.dumps({"slides": [{"title": "회사 소개"}]}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     hwp_proc,   # extract_hwp.py for rfp
                     deck_proc,  # extract_pdf.py for deck
                     lint_proc,  # citation_lint.py
                 ]) as mock_subproc, \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        assert "hwpx_path" in result

        # Verify extract_pdf.py was invoked for the deck path
        all_calls = mock_subproc.call_args_list
        deck_calls = [
            c for c in all_calls
            if "extract_pdf.py" in str(c.args[0]) and
               "(주식회사 더키) 2025 회사소개서.pdf" in str(c.args[0])
        ]
        assert len(deck_calls) == 1, (
            f"Expected extract_pdf.py called once for PDF deck; calls were: {all_calls}"
        )


# ---------------------------------------------------------------------------
# Test 6: test_citation_lint_retry_path
# ---------------------------------------------------------------------------

class TestCitationLintRetry:
    def test_exit_1_high_ratio_triggers_one_retry(self):
        """Citation lint exit 1 + ratio 0.15 → exactly ONE Anthropic retry call."""
        lint_output = json.dumps({"unsourced_ratio": 0.15, "flagged_paragraphs": ["단락1"]})
        lint_proc_fail = _ok_proc(stdout=lint_output, returncode=1)
        lint_proc_fail.returncode = 1

        # After retry, lint passes
        after_retry_output = json.dumps({"unsourced_ratio": 0.05, "flagged_paragraphs": []})
        lint_proc_ok = _ok_proc(stdout=after_retry_output, returncode=0)

        retry_response = MagicMock()
        retry_block = MagicMock()
        retry_block.type = "text"
        retry_block.text = "# 수정된 제안서\n\n## 사업 개요\n출처가 보완된 내용입니다."
        retry_response.content = [retry_block]

        mock_client = MagicMock()
        mock_client.messages.create.return_value = retry_response

        with patch("subprocess.run", side_effect=[lint_proc_fail, lint_proc_ok]), \
             patch("services.propose_pipeline._get_client", return_value=mock_client):
            result_md, ratio = _lint_and_retry("# 원본 제안서\n\n출처 없는 단락.")

        # Exactly one Anthropic retry call
        assert mock_client.messages.create.call_count == 1
        assert ratio == 0.05

    def test_low_ratio_no_retry(self):
        """Citation lint exit 0 → no Anthropic retry call."""
        lint_output = json.dumps({"unsourced_ratio": 0.03})
        lint_proc_ok = _ok_proc(stdout=lint_output, returncode=0)

        mock_client = MagicMock()

        with patch("subprocess.run", return_value=lint_proc_ok), \
             patch("services.propose_pipeline._get_client", return_value=mock_client):
            result_md, ratio = _lint_and_retry("# 좋은 제안서\n\n출처 있음.")

        mock_client.messages.create.assert_not_called()
        assert ratio == 0.03

    def test_exit_1_low_ratio_no_retry(self):
        """Citation lint exit 1 but ratio < 0.10 → no Anthropic retry call."""
        lint_output = json.dumps({"unsourced_ratio": 0.05})
        lint_proc = _ok_proc(stdout=lint_output, returncode=1)
        lint_proc.returncode = 1

        mock_client = MagicMock()

        with patch("subprocess.run", return_value=lint_proc), \
             patch("services.propose_pipeline._get_client", return_value=mock_client):
            _lint_and_retry("# 제안서.")

        mock_client.messages.create.assert_not_called()


# ---------------------------------------------------------------------------
# Test 7: test_hwpx_compose_chains_md_parser_xml_writer_build
# ---------------------------------------------------------------------------

class TestHwpxComposeChain:
    def test_compose_chains_md_parser_xml_writer_build(self, tmp_path):
        """_compose_hwpx chains md_parser → xml_writer → build with correct args."""
        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        ctx = {"budget": _make_budget(), "output_dir": str(tmp_path)}

        with patch("services.propose_pipeline.hwpx_runner", mock_runner):
            result = _compose_hwpx("# 제안서\n내용", ctx)

        # md_parser called with (md_path, parsed_json_path)
        mock_runner.md_parser.assert_called_once()
        md_call_args = mock_runner.md_parser.call_args[0]
        assert str(md_call_args[0]).endswith("proposal.md")
        assert str(md_call_args[1]).endswith("proposal_parsed.json")

        # xml_writer called with (parsed_json_path, section_xml_path)
        mock_runner.xml_writer.assert_called_once()
        xml_call_args = mock_runner.xml_writer.call_args[0]
        assert str(xml_call_args[1]).endswith("proposal_section.xml")

        # build called with template="proposal"
        mock_runner.build.assert_called_once()
        build_kwargs = mock_runner.build.call_args[1]
        assert build_kwargs.get("template") == "proposal" or mock_runner.build.call_args[0][0] == "proposal" or mock_runner.build.call_args.kwargs.get("template") == "proposal"

    def test_compose_writes_proposal_md(self, tmp_path):
        """_compose_hwpx writes proposal.md to output_dir before calling md_parser."""
        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        ctx = {"budget": _make_budget(), "output_dir": str(tmp_path)}
        proposal_content = "# 제안서\n\n이것은 테스트 제안서입니다."

        with patch("services.propose_pipeline.hwpx_runner", mock_runner):
            _compose_hwpx(proposal_content, ctx)

        written = (tmp_path / "proposal.md").read_text(encoding="utf-8")
        assert written == proposal_content


# ---------------------------------------------------------------------------
# Test 8: test_run_budget_check_called_at_phase_boundaries
# ---------------------------------------------------------------------------

class TestRunBudgetPhases:
    def test_budget_check_called_at_research_draft_compose(self, tmp_path):
        """budget.check is called for research, draft, and compose phases."""
        intake = _full_intake()
        ctx_budget = MagicMock()
        ctx_budget.check = MagicMock()
        ctx_budget.start = MagicMock()
        ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=ctx_budget)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,  # extract_hwp.py (rfp)
                     empty_proc,  # extract_pptx.py (deck)
                     lint_proc,   # citation_lint.py
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                compose_hwp_draft(intake, ctx=ctx)

        checked_phases = [c.args[0] for c in ctx_budget.check.call_args_list]
        assert "research" in checked_phases
        assert "draft" in checked_phases
        assert "compose" in checked_phases

    def test_budget_start_called_before_each_check(self, tmp_path):
        """budget.start is called for research, draft, and compose phases."""
        intake = _full_intake()
        ctx_budget = MagicMock()
        ctx = RunContext(thread_ts="T1", channel_id=None, slack_client=None, budget=ctx_budget)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,
                     empty_proc,
                     lint_proc,
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                compose_hwp_draft(intake, ctx=ctx)

        started_phases = [c.args[0] for c in ctx_budget.start.call_args_list]
        assert "research" in started_phases
        assert "draft" in started_phases
        assert "compose" in started_phases


# ---------------------------------------------------------------------------
# Test 9: test_ctx_propagates_or_raises
# ---------------------------------------------------------------------------

class TestCtxPropagates:
    def test_missing_budget_in_ctx_raises(self):
        """ctx without 'budget' attribute → AttributeError propagated."""
        from types import SimpleNamespace
        intake = _full_intake()
        ctx_no_budget = SimpleNamespace()  # no .budget attribute

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("subprocess.run", return_value=_ok_proc()), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""):
                with pytest.raises((KeyError, AttributeError)):
                    compose_hwp_draft(intake, ctx=ctx_no_budget)

    def test_ctx_output_dir_used_for_hwpx_path(self, tmp_path):
        """compose_hwp_draft returns a hwpx_path string ending in .hwpx."""
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,
                     empty_proc,
                     lint_proc,
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        assert isinstance(result["hwpx_path"], str)
        assert result["hwpx_path"].endswith(".hwpx")


# ---------------------------------------------------------------------------
# Test 10: test_compose_returns_expected_shape (happy path)
# ---------------------------------------------------------------------------

class TestComposeReturnsExpectedShape:
    def test_happy_path_return_shape(self, tmp_path):
        """Happy path: compose_hwp_draft returns correct dict shape."""
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.02}))

        mock_runner = MagicMock()
        expected_hwpx = tmp_path / "proposal.hwpx"
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = expected_hwpx

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,  # extract_hwp.py
                     empty_proc,  # extract_pptx.py
                     lint_proc,   # citation_lint.py
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        # Verify shape
        assert "hwpx_path" in result
        assert "summary_md" in result
        assert "unsourced_ratio" in result
        assert "phase_timings_ms" in result

        # Verify types
        assert isinstance(result["hwpx_path"], str)
        assert isinstance(result["summary_md"], str)
        assert isinstance(result["unsourced_ratio"], float)
        assert isinstance(result["phase_timings_ms"], dict)

        # Verify unsourced_ratio matches lint output
        assert result["unsourced_ratio"] == 0.02

        # Verify phase_timings_ms has expected keys
        for key in ("parsers_ms", "outline_ms", "draft_ms", "lint_ms", "compose_ms"):
            assert key in result["phase_timings_ms"], f"missing key: {key}"

    def test_summary_md_is_korean(self, tmp_path):
        """summary_md contains Korean text."""
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        mock_client = _make_mock_client()
        empty_proc = _ok_proc(stdout=json.dumps({"text": "parsed"}))
        lint_proc = _ok_proc(stdout=json.dumps({"unsourced_ratio": 0.0}))

        mock_runner = MagicMock()
        mock_runner.md_parser.return_value = tmp_path / "proposal_parsed.json"
        mock_runner.xml_writer.return_value = tmp_path / "proposal_section.xml"
        mock_runner.build.return_value = tmp_path / "proposal.hwpx"

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("KIMBISEO_ENABLE_RFP_MODE", None)
            with patch("services.propose_pipeline._get_client", return_value=mock_client), \
                 patch("subprocess.run", side_effect=[
                     empty_proc,
                     empty_proc,
                     lint_proc,
                 ]), \
                 patch("services.propose_pipeline._read_reference_prompt", return_value=""), \
                 patch("services.propose_pipeline.hwpx_runner", mock_runner):
                result = compose_hwp_draft(intake, ctx=ctx)

        assert "제안서" in result["summary_md"]


# ---------------------------------------------------------------------------
# Test 11: test_missing_references_dir_raises_runtime_error
# ---------------------------------------------------------------------------

class TestMissingReferencesDirRaisesRuntimeError:
    def test_missing_references_dir_raises_runtime_error(self, tmp_path):
        """KIMBISEO_ENABLE_RFP_MODE=1 + non-existent KIMBISEO_PROPOSE_REFERENCES_DIR
        → RuntimeError with Korean message on first compose_hwp_draft invocation."""
        missing = Path("/nonexistent/path/references/12345_task11")
        intake = _full_intake()
        ctx = _make_ctx(tmp_path)

        with patch.dict(os.environ, {
            "KIMBISEO_ENABLE_RFP_MODE": "1",
            "KIMBISEO_COMPANY_DECK_PATH": "deck.pptx",
        }):
            with patch.object(_mod, "REFERENCES_DIR", missing):
                with pytest.raises(RuntimeError) as exc_info:
                    compose_hwp_draft(intake, ctx=ctx)

        msg = str(exc_info.value)
        assert "KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다" in msg
        assert ".env 또는 환경 변수를 확인하세요" in msg
        # Must NOT be a ProposePipelineNeedsInputError (that's user-recoverable)
        assert not isinstance(exc_info.value, ProposePipelineNeedsInputError)


# ---------------------------------------------------------------------------
# Test 12: progress signals
# ---------------------------------------------------------------------------

class TestProgressSignals:
    def test_post_progress_calls_slack_when_client_present(self):
        mock_client = MagicMock()
        ctx = RunContext(
            thread_ts="T1",
            channel_id="C1",
            slack_client=mock_client,
            budget=RunBudget(),
        )
        _post_progress(ctx, step=3, total=9, label="외부 자료 수집")
        mock_client.chat_postMessage.assert_called_once()
        call_kwargs = mock_client.chat_postMessage.call_args.kwargs
        assert call_kwargs["channel"] == "C1"
        assert call_kwargs["thread_ts"] == "T1"
        assert "단계 3/9" in call_kwargs["text"]
        assert "외부 자료 수집" in call_kwargs["text"]

    def test_post_progress_silent_when_slack_client_none(self):
        ctx = RunContext(
            thread_ts="T1",
            channel_id="C1",
            slack_client=None,
            budget=RunBudget(),
        )
        # Must not raise even though slack_client is None
        _post_progress(ctx, step=1, total=9, label="시작")

    def test_post_progress_includes_eta_when_provided(self):
        mock_client = MagicMock()
        ctx = RunContext(
            thread_ts="T1",
            channel_id="C1",
            slack_client=mock_client,
            budget=RunBudget(),
        )
        _post_progress(ctx, step=1, total=9, label="시작", eta_seconds=25 * 60)
        text = mock_client.chat_postMessage.call_args.kwargs["text"]
        assert "25분" in text
