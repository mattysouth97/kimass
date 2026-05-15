"""Tests for upload_docx_to_thread in services/slack_upload.py."""

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import docx as _docx_pkg

from services.docx_writer import build as _build_docx, DocxValidationError
from services.slack_upload import upload_docx_to_thread


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_valid_docx(tmp_path: Path, name: str = "proposal.docx") -> Path:
    """Create a minimal valid .docx file and return its path."""
    path = tmp_path / name
    _build_docx("# 제안서\n내용.\n", path, title="테스트")
    return path


def _make_slack_client(ok: bool = True) -> MagicMock:
    """Return a mock WebClient with a files_upload_v2 that succeeds."""
    client = MagicMock()
    client.files_upload_v2.return_value = {
        "ok": ok,
        "file": {"id": "F123", "permalink": "https://slack.com/files/F123"},
    }
    return client


# ---------------------------------------------------------------------------
# Test 15: happy path calls files_upload_v2
# ---------------------------------------------------------------------------

class TestUploadDocxHappyPath:
    def test_upload_docx_to_thread_calls_files_upload_v2(self, tmp_path):
        docx_path = _make_valid_docx(tmp_path)
        client = _make_slack_client()

        result = upload_docx_to_thread(
            channel="C001",
            thread_ts="1234.5678",
            docx_path=docx_path,
            title="테스트 제안서",
            client=client,
        )

        client.files_upload_v2.assert_called_once()
        call_kwargs = client.files_upload_v2.call_args.kwargs
        assert call_kwargs["channel"] == "C001"
        assert call_kwargs["thread_ts"] == "1234.5678"
        assert call_kwargs["title"] == "테스트 제안서"
        assert result["ok"] is True
        assert result["file_id"] == "F123"

    def test_upload_docx_returns_expected_keys(self, tmp_path):
        docx_path = _make_valid_docx(tmp_path)
        client = _make_slack_client()

        result = upload_docx_to_thread(
            channel="C001",
            thread_ts="1234.5678",
            docx_path=docx_path,
            client=client,
        )

        assert "ok" in result
        assert "file_id" in result
        assert "permalink" in result


# ---------------------------------------------------------------------------
# Test 16: corrupt .docx → DocxValidationError, upload NOT called
# ---------------------------------------------------------------------------

class TestUploadDocxValidation:
    def test_upload_docx_validates_before_upload(self, tmp_path):
        corrupt = tmp_path / "corrupt.docx"
        corrupt.write_bytes(b"this is not a zip")
        client = _make_slack_client()

        with pytest.raises(DocxValidationError):
            upload_docx_to_thread(
                channel="C001",
                thread_ts="1234.5678",
                docx_path=corrupt,
                client=client,
            )

        client.files_upload_v2.assert_not_called()

    def test_missing_file_raises_before_upload(self, tmp_path):
        missing = tmp_path / "nonexistent.docx"
        client = _make_slack_client()

        with pytest.raises(Exception):
            upload_docx_to_thread(
                channel="C001",
                thread_ts="1234.5678",
                docx_path=missing,
                client=client,
            )

        client.files_upload_v2.assert_not_called()


# ---------------------------------------------------------------------------
# Test 17: filename always uses .docx extension
# ---------------------------------------------------------------------------

class TestUploadDocxFilename:
    def test_upload_docx_filename_uses_docx_extension(self, tmp_path):
        docx_path = _make_valid_docx(tmp_path, "my_proposal.docx")
        client = _make_slack_client()

        upload_docx_to_thread(
            channel="C001",
            thread_ts="1234.5678",
            docx_path=docx_path,
            client=client,
        )

        call_kwargs = client.files_upload_v2.call_args.kwargs
        assert call_kwargs["filename"].endswith(".docx"), (
            f"Expected .docx filename, got: {call_kwargs['filename']}"
        )

    def test_upload_docx_filename_stem_matches_file(self, tmp_path):
        docx_path = _make_valid_docx(tmp_path, "rfp_draft_2026.docx")
        client = _make_slack_client()

        upload_docx_to_thread(
            channel="C001",
            thread_ts="1234.5678",
            docx_path=docx_path,
            client=client,
        )

        call_kwargs = client.files_upload_v2.call_args.kwargs
        assert call_kwargs["filename"] == "rfp_draft_2026.docx"


# ---------------------------------------------------------------------------
# Test 18: KIMBISEO_OUTPUT_EXTENSION does NOT affect .docx uploads
# ---------------------------------------------------------------------------

class TestUploadDocxIgnoresOutputExtensionEnv:
    def test_upload_docx_ignores_kimbiseo_output_extension_env(self, tmp_path):
        """KIMBISEO_OUTPUT_EXTENSION=.hwp must NOT rename a .docx upload."""
        docx_path = _make_valid_docx(tmp_path, "proposal.docx")
        client = _make_slack_client()

        with patch.dict(os.environ, {"KIMBISEO_OUTPUT_EXTENSION": ".hwp"}):
            upload_docx_to_thread(
                channel="C001",
                thread_ts="1234.5678",
                docx_path=docx_path,
                client=client,
            )

        call_kwargs = client.files_upload_v2.call_args.kwargs
        # Must still be .docx, NOT .hwp
        assert call_kwargs["filename"].endswith(".docx"), (
            f"KIMBISEO_OUTPUT_EXTENSION should not affect DOCX uploads; "
            f"got filename: {call_kwargs['filename']}"
        )
        assert not call_kwargs["filename"].endswith(".hwp")

    def test_upload_docx_extension_env_empty_still_uses_docx(self, tmp_path):
        """Empty KIMBISEO_OUTPUT_EXTENSION → still .docx."""
        docx_path = _make_valid_docx(tmp_path)
        client = _make_slack_client()

        with patch.dict(os.environ, {"KIMBISEO_OUTPUT_EXTENSION": ""}):
            upload_docx_to_thread(
                channel="C001",
                thread_ts="1234.5678",
                docx_path=docx_path,
                client=client,
            )

        call_kwargs = client.files_upload_v2.call_args.kwargs
        assert call_kwargs["filename"].endswith(".docx")
