"""
Slack file upload seam for HWPX output files.

Wraps files_upload_v2 from slack_sdk.WebClient. Validates the .hwpx output
before uploading. On validation failure, does NOT upload; re-raises the
original HwpxValidationError from hwpx_runner.
"""

import logging
import os
from pathlib import Path

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from services import hwpx_runner

_log = logging.getLogger("kimbiseo.slack_upload")
_FIFTY_MB = 50 * 1024 * 1024
_ONE_GB = 1024 * 1024 * 1024

_client = None


def _get_client(token: str | None = None) -> WebClient:
    global _client
    if _client is None:
        _client = WebClient(token=token or os.environ.get("SLACK_BOT_TOKEN"))
    return _client


def upload_hwpx_to_thread(
    channel: str,
    thread_ts: str,
    hwpx_path,
    title: str | None = None,
    *,
    client=None,
) -> dict:
    """Upload an .hwpx file to a Slack thread after validation.

    Args:
        channel: Slack channel ID.
        thread_ts: Thread timestamp to reply into.
        hwpx_path: Path to the .hwpx file.
        title: Display title for the file; defaults to filename stem.
        client: Optional WebClient for test injection.

    Returns:
        dict with keys: ok (bool), file_id (str), permalink (str).

    Raises:
        HwpxValidationError: If the file fails structural validation.
        RuntimeError: If the file exceeds 1 GB or Slack returns an API error.
    """
    path = Path(hwpx_path)

    # Pre-upload validation gate (Pre-Mortem Scenario 3)
    hwpx_runner._validate_hwpx_output(path)
    hwpx_runner.validate(path)

    size = path.stat().st_size
    if size > _ONE_GB:
        raise RuntimeError(
            f"HWPX 파일이 1GB를 초과합니다 ({size / (1024 ** 3):.2f}GB): 업로드 거부"
        )
    if size > _FIFTY_MB:
        _log.warning("HWPX 파일이 50MB 초과 (%.0fMB): %s", size / (1024 ** 2), path)

    active_client = client or _get_client()
    final_title = title or path.stem

    output_ext = os.environ.get("KIMBISEO_OUTPUT_EXTENSION", ".hwp")
    if not output_ext.startswith("."):
        output_ext = "." + output_ext
    upload_filename = path.stem + output_ext

    try:
        result = active_client.files_upload_v2(
            channel=channel,
            thread_ts=thread_ts,
            file=str(path),
            filename=upload_filename,
            title=final_title,
            initial_comment=f"📎 {final_title} 초안이 준비되었습니다.",
        )
    except SlackApiError as e:
        error_code = e.response.get("error", "unknown") if e.response else "unknown"
        raise RuntimeError(f"Slack 업로드 실패: {error_code}") from None

    file_info = result.get("file") or {}
    return {
        "ok": bool(result.get("ok")),
        "file_id": file_info.get("id", ""),
        "permalink": file_info.get("permalink", ""),
    }
