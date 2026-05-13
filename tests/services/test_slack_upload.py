"""
Unit tests for services/slack_upload.py

Tests verify:
- Happy path: valid HWPX uploads and returns ok/file_id/permalink
- Corrupt HWPX rejected before upload (size, magic bytes, mimetype branches)
- Oversized file (> 1 GB) raises RuntimeError with Korean message
- SlackApiError is re-raised as sanitized RuntimeError (no token)
- Default title derived from filename stem
- validate() is called as part of the pre-upload gate
"""

import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_valid_hwpx(path: Path) -> None:
    """Create a valid HWPX fixture: ZIP with mimetype as first entry (stored), size > 4096."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        # Padding to push size beyond 4096 bytes
        zf.writestr("padding", "x" * 4096)
    path.write_bytes(buf.getvalue())


def _make_corrupt_hwpx(path: Path) -> None:
    """Create a corrupt HWPX: too small and wrong magic bytes."""
    path.write_bytes(b"\x00" * 256)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

class TestUploadHwpxToThread:
    def test_uploads_valid_hwpx(self, tmp_path):
        hwpx_path = tmp_path / "report.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F123", "permalink": "https://slack.com/files/F123"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            result = upload_hwpx_to_thread(
                channel="C123",
                thread_ts="1234.5678",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        assert result == {
            "ok": True,
            "file_id": "F123",
            "permalink": "https://slack.com/files/F123",
        }
        mock_client.files_upload_v2.assert_called_once()

    def test_default_title_is_stem(self, tmp_path):
        hwpx_path = tmp_path / "my_proposal.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F999", "permalink": "https://slack.com/files/F999"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        call_kwargs = mock_client.files_upload_v2.call_args[1]
        assert call_kwargs["title"] == "my_proposal"

    def test_explicit_title_used(self, tmp_path):
        hwpx_path = tmp_path / "draft.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F1", "permalink": "https://slack.com/files/F1"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                title="Custom Title",
                client=mock_client,
            )

        call_kwargs = mock_client.files_upload_v2.call_args[1]
        assert call_kwargs["title"] == "Custom Title"

    def test_validate_called_before_upload(self, tmp_path):
        hwpx_path = tmp_path / "doc.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F1", "permalink": ""},
        }

        with patch("services.slack_upload.hwpx_runner.validate") as mock_val:
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        mock_val.assert_called_once_with(hwpx_path)


# ---------------------------------------------------------------------------
# Validation gate: corrupt / invalid files are rejected before upload
# ---------------------------------------------------------------------------

class TestValidationGate:
    def test_rejects_corrupt_hwpx_too_small(self, tmp_path):
        hwpx_path = tmp_path / "corrupt.hwpx"
        _make_corrupt_hwpx(hwpx_path)

        mock_client = MagicMock()
        from services.slack_upload import upload_hwpx_to_thread
        from services.hwpx_runner import HwpxValidationError

        with pytest.raises(HwpxValidationError):
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        mock_client.files_upload_v2.assert_not_called()

    def test_rejects_wrong_magic_bytes(self, tmp_path):
        hwpx_path = tmp_path / "wrongmagic.hwpx"
        # Large enough (> 4096) but wrong magic
        hwpx_path.write_bytes(b"XXXX" + b"\x00" * 5000)

        mock_client = MagicMock()
        from services.slack_upload import upload_hwpx_to_thread
        from services.hwpx_runner import HwpxValidationError

        with pytest.raises(HwpxValidationError) as exc_info:
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        assert exc_info.value.stage == "zip_magic"
        mock_client.files_upload_v2.assert_not_called()

    def test_rejects_mimetype_not_first(self, tmp_path):
        hwpx_path = tmp_path / "bad_mime_order.hwpx"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("content.xml", "<root/>")
            zf.writestr("mimetype", "application/hwp+zip")
            zf.writestr("padding", "x" * 4096)
        hwpx_path.write_bytes(buf.getvalue())

        mock_client = MagicMock()
        from services.slack_upload import upload_hwpx_to_thread
        from services.hwpx_runner import HwpxValidationError

        with pytest.raises(HwpxValidationError) as exc_info:
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        assert exc_info.value.stage == "mimetype_first"
        mock_client.files_upload_v2.assert_not_called()

    def test_rejects_wrong_mimetype_content(self, tmp_path):
        hwpx_path = tmp_path / "wrong_mime_content.hwpx"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
            zf.writestr("padding", "x" * 4096)
        hwpx_path.write_bytes(buf.getvalue())

        mock_client = MagicMock()
        from services.slack_upload import upload_hwpx_to_thread
        from services.hwpx_runner import HwpxValidationError

        with pytest.raises(HwpxValidationError) as exc_info:
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        assert exc_info.value.stage == "mimetype_content"
        mock_client.files_upload_v2.assert_not_called()


# ---------------------------------------------------------------------------
# Size limits
# ---------------------------------------------------------------------------

class TestSizeLimits:
    def test_oversized_file_raises_korean_runtime_error(self, tmp_path):
        hwpx_path = tmp_path / "huge.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        with patch("services.slack_upload.hwpx_runner.validate"), \
             patch.object(Path, "stat") as mock_stat:
            mock_stat.return_value = MagicMock(st_size=2 * 1024 ** 3)  # 2 GB
            from services.slack_upload import upload_hwpx_to_thread
            with pytest.raises(RuntimeError, match="1GB를 초과"):
                upload_hwpx_to_thread(
                    channel="C1",
                    thread_ts="1.1",
                    hwpx_path=hwpx_path,
                    client=mock_client,
                )

        mock_client.files_upload_v2.assert_not_called()

    def test_fifty_mb_warning_logged(self, tmp_path, caplog):
        import logging
        hwpx_path = tmp_path / "large.hwpx"
        _make_valid_hwpx(hwpx_path)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F2", "permalink": "https://slack.com/files/F2"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"), \
             patch.object(Path, "stat") as mock_stat, \
             caplog.at_level(logging.WARNING, logger="kimbiseo.slack_upload"):
            mock_stat.return_value = MagicMock(st_size=60 * 1024 * 1024)  # 60 MB
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        assert any("50MB" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# SlackApiError handling
# ---------------------------------------------------------------------------

class TestSlackApiError:
    def test_slack_api_error_sanitized(self, tmp_path):
        hwpx_path = tmp_path / "ok.hwpx"
        _make_valid_hwpx(hwpx_path)

        from slack_sdk.errors import SlackApiError

        mock_response = MagicMock()
        mock_response.get = lambda k, d=None: {"error": "channel_not_found"}.get(k, d)

        mock_client = MagicMock()
        mock_client.files_upload_v2.side_effect = SlackApiError(
            message="failed", response=mock_response
        )

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            with pytest.raises(RuntimeError, match="channel_not_found"):
                upload_hwpx_to_thread(
                    channel="C1",
                    thread_ts="1.1",
                    hwpx_path=hwpx_path,
                    client=mock_client,
                )

    def test_slack_api_error_no_response(self, tmp_path):
        hwpx_path = tmp_path / "ok.hwpx"
        _make_valid_hwpx(hwpx_path)

        from slack_sdk.errors import SlackApiError

        mock_client = MagicMock()
        mock_client.files_upload_v2.side_effect = SlackApiError(
            message="failed", response=None
        )

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            with pytest.raises(RuntimeError, match="Slack 업로드 실패: unknown"):
                upload_hwpx_to_thread(
                    channel="C1",
                    thread_ts="1.1",
                    hwpx_path=hwpx_path,
                    client=mock_client,
                )

    def test_slack_api_error_message_excludes_token(self, tmp_path):
        """Error message must not contain a SLACK_BOT_TOKEN value."""
        hwpx_path = tmp_path / "ok.hwpx"
        _make_valid_hwpx(hwpx_path)

        from slack_sdk.errors import SlackApiError

        mock_response = MagicMock()
        mock_response.get = lambda k, d=None: {"error": "invalid_auth"}.get(k, d)

        mock_client = MagicMock()
        mock_client.files_upload_v2.side_effect = SlackApiError(
            message="xoxb-secret-token", response=mock_response
        )

        with patch("services.slack_upload.hwpx_runner.validate"), \
             patch.dict("os.environ", {"SLACK_BOT_TOKEN": "xoxb-secret-token"}):
            from services.slack_upload import upload_hwpx_to_thread
            with pytest.raises(RuntimeError) as exc_info:
                upload_hwpx_to_thread(
                    channel="C1",
                    thread_ts="1.1",
                    hwpx_path=hwpx_path,
                    client=mock_client,
                )

        assert "xoxb-secret-token" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Output extension tests (Change C)
# ---------------------------------------------------------------------------

class TestOutputExtension:
    def test_upload_default_extension_is_hwp(self, tmp_path, monkeypatch):
        """Without KIMBISEO_OUTPUT_EXTENSION set, upload filename ends in .hwp."""
        hwpx_path = tmp_path / "proposal.hwpx"
        _make_valid_hwpx(hwpx_path)

        monkeypatch.delenv("KIMBISEO_OUTPUT_EXTENSION", raising=False)

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F1", "permalink": "https://slack.com/files/F1"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        call_kwargs = mock_client.files_upload_v2.call_args[1]
        assert call_kwargs["filename"].endswith(".hwp"), (
            f"Expected .hwp extension, got: {call_kwargs['filename']}"
        )

    def test_upload_extension_env_override(self, tmp_path, monkeypatch):
        """With KIMBISEO_OUTPUT_EXTENSION=.hwpx, upload filename ends in .hwpx."""
        hwpx_path = tmp_path / "proposal.hwpx"
        _make_valid_hwpx(hwpx_path)

        monkeypatch.setenv("KIMBISEO_OUTPUT_EXTENSION", ".hwpx")

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F2", "permalink": "https://slack.com/files/F2"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        call_kwargs = mock_client.files_upload_v2.call_args[1]
        assert call_kwargs["filename"].endswith(".hwpx"), (
            f"Expected .hwpx extension, got: {call_kwargs['filename']}"
        )

    def test_upload_extension_normalizes_missing_dot(self, tmp_path, monkeypatch):
        """With KIMBISEO_OUTPUT_EXTENSION=hwp (no leading dot), still works."""
        hwpx_path = tmp_path / "proposal.hwpx"
        _make_valid_hwpx(hwpx_path)

        monkeypatch.setenv("KIMBISEO_OUTPUT_EXTENSION", "hwp")

        mock_client = MagicMock()
        mock_client.files_upload_v2.return_value = {
            "ok": True,
            "file": {"id": "F3", "permalink": "https://slack.com/files/F3"},
        }

        with patch("services.slack_upload.hwpx_runner.validate"):
            from services.slack_upload import upload_hwpx_to_thread
            upload_hwpx_to_thread(
                channel="C1",
                thread_ts="1.1",
                hwpx_path=hwpx_path,
                client=mock_client,
            )

        call_kwargs = mock_client.files_upload_v2.call_args[1]
        assert call_kwargs["filename"].endswith(".hwp"), (
            f"Expected .hwp extension after dot normalization, got: {call_kwargs['filename']}"
        )
