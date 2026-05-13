"""Slack Assistant-class handlers.

This file is intentionally thin: each handler converts a Slack event into a
call to services.agent.run() and writes the result back. All LLM and Notion
logic lives in services/.
"""

import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from slack_bolt import Assistant

from services.agent import run as agent_run

_MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
_ALLOWED_HOSTS = {"files.slack.com"}


# Per-thread file cache: thread_ts -> {path, name, kind, size_kb}
THREAD_FILE_CACHE: dict[str, dict] = {}

# Supported RFP file extensions (extension is the deciding signal, not MIME)
_SUPPORTED_EXTENSIONS = {
    ".hwp": "hwp",
    ".hwpx": "hwpx",
    ".pdf": "pdf",
    ".txt": "raw_text",
}

SUGGESTED_PROMPTS = [
    {"title": "Notion 검색", "message": "Notion에서 ___ 관련 페이지를 찾아줘"},
    {"title": "회의록 작성", "message": "방금 회의 내용을 ___ 페이지 아래에 회의록으로 저장해줘"},
    {"title": "페이지 요약", "message": "이 페이지 URL의 내용을 요약해줘: "},
]


def _accept_file(file: dict) -> str | None:
    """Return the file kind string if accepted, else None.

    Extension is the deciding signal. For .txt we additionally require the
    mimetype to be text/plain (to block binary files renamed to .txt).
    application/octet-stream alone (no recognised extension) is rejected.
    """
    ext = Path(file.get("name", "")).suffix.lower()
    mimetype = file.get("mimetype", "")
    kind = _SUPPORTED_EXTENSIONS.get(ext)
    if kind is None:
        return None
    # .txt requires text/plain mimetype to avoid binary blobs
    if ext == ".txt" and mimetype != "text/plain":
        return None
    return kind


def _download_file(file: dict) -> Path:
    """Download a Slack file to a temp directory and return its path.

    Enforces a 50 MB size cap and restricts downloads to files.slack.com.
    Raises RuntimeError with a Korean message on host or size violations.
    """
    url = file.get("url_private_download") or file.get("url_private", "")
    parsed = urlparse(url)
    if parsed.hostname not in _ALLOWED_HOSTS:
        raise RuntimeError(f"파일 호스트가 허용되지 않습니다: {parsed.hostname}")

    bot_token = os.environ.get("SLACK_BOT_TOKEN", "")
    with requests.get(
        url,
        headers={"Authorization": f"Bearer {bot_token}"},
        stream=True,
        timeout=30,
    ) as resp:
        resp.raise_for_status()
        content_length = int(resp.headers.get("Content-Length", 0))
        if content_length > _MAX_DOWNLOAD_BYTES:
            raise RuntimeError(
                f"파일 크기가 허용된 한도(50MB)를 초과합니다: {content_length} bytes"
            )

        tmp_dir = tempfile.mkdtemp()
        dest = Path(tmp_dir) / file["name"]
        bytes_written = 0
        oversize = False
        with dest.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                bytes_written += len(chunk)
                if bytes_written > _MAX_DOWNLOAD_BYTES:
                    oversize = True
                    break
                f.write(chunk)
        if oversize:
            dest.unlink(missing_ok=True)
            raise RuntimeError(
                "파일 크기가 허용된 한도(50MB)를 초과합니다 (스트리밍 중 감지)"
            )
    return dest


def register_assistant(app):
    assistant = Assistant()

    @assistant.thread_started
    def handle_thread_started(say, set_suggested_prompts, logger):
        try:
            say("안녕하세요, 김비서입니다. 무엇을 도와드릴까요?")
            set_suggested_prompts(prompts=SUGGESTED_PROMPTS, title="어떻게 도와드릴까요?")
        except Exception as e:
            logger.exception(f"thread_started 핸들러 오류: {e}")

    @assistant.user_message
    def handle_user_message(payload, set_status, say, logger, context, client):
        try:
            thread_ts = context.get("thread_ts") or payload.get("thread_ts") or payload.get("ts", "")
            files = payload.get("files") or []

            if files:
                set_status("📎 파일 처리 중…")
                accepted = []
                rejected_names = []

                for file in files:
                    kind = _accept_file(file)
                    if kind is not None:
                        accepted.append((file, kind))
                    else:
                        rejected_names.append(file.get("name", "unknown"))

                for file, kind in accepted:
                    try:
                        dest = _download_file(file)
                        size_kb = round(file.get("size", 0) / 1024, 1)
                        THREAD_FILE_CACHE[thread_ts] = {
                            "path": str(dest),
                            "name": file["name"],
                            "kind": kind,
                            "size_kb": size_kb,
                        }
                        say(
                            f"📎 파일 수신: {file['name']} ({size_kb}KB). "
                            "RFP 분석을 진행하려면 '제안서 초안 작성' 또는 '내용 확인' 등을 말씀해주세요."
                        )
                    except Exception as dl_err:
                        logger.exception(f"파일 다운로드 오류 ({file.get('name')}): {dl_err}")
                        say("죄송합니다, 파일 다운로드 중 오류가 발생했습니다.")

                for name in rejected_names:
                    say("❌ 지원하지 않는 파일 형식입니다. .hwp, .hwpx, .pdf 또는 텍스트만 받습니다.")

                # Do NOT call agent_run for file-upload turns
                return

            set_status("생각 중…")
            user_text = payload.get("text", "")

            answer = agent_run(
                user_text=user_text,
                thread_ts=thread_ts,
                channel_id=payload.get("channel") or context.get("channel_id"),  # payload primary; Bolt's assistant context lacks channel_id on these events
                slack_client=client,
            )
            say(answer or "응답을 생성하지 못했습니다.")
        except Exception as e:
            logger.exception(f"user_message 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다.")

    app.assistant(assistant)
