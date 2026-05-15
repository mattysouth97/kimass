"""Slack Assistant-class handlers.

This file is intentionally thin: each handler converts a Slack event into a
call to services.agent.run() and writes the result back. All LLM and Notion
logic lives in services/.
"""

import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from slack_bolt import Assistant

from services.agent import run as agent_run, BLOCKS_POSTED_SENTINEL
from services.question_blocks import register_pending_question, build_question_blocks
from services.slack_feedback import run_with_heartbeat
from services.thread_state import STORE

logger = logging.getLogger(__name__)

_MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


def _deliver_response(*, response, say, client, channel, thread_ts):
    """Route the agent's response to Slack based on its shape.

    - list[dict] (non-empty) → Block Kit payload, send via client.chat_postMessage(blocks=...)
    - str        → mrkdwn, send via say(text=...)
    - other      → fallback: coerce to str, send via say
    """
    # Block Kit: non-empty list of dicts
    if isinstance(response, list) and response and isinstance(response[0], dict):
        client.chat_postMessage(channel=channel, thread_ts=thread_ts, blocks=response)
        return
    if isinstance(response, str):
        say(response)
        return
    # Defensive fallback for unexpected types
    say(str(response))
_ALLOWED_HOSTS = {"files.slack.com"}

# Supported RFP file extensions (extension is the deciding signal, not MIME)
_SUPPORTED_EXTENSIONS = {
    ".hwp": "hwp",
    ".hwpx": "hwpx",
    ".pdf": "pdf",
    ".txt": "raw_text",
}

# Magic-byte signatures per accepted file kind. Validated after download so
# that an unexpected content type (e.g. HTML disguised as PDF when the Slack
# token lacks files:read scope) is caught before being handed to a downstream
# extractor whose error message would be confusing ("PDFium: Data format error").
# raw_text has no magic — txt validation already happens via mimetype gate in
# _accept_file.
_MAGIC_BYTES: dict[str, tuple[bytes, ...]] = {
    "pdf":  (b"%PDF-",),
    "hwpx": (b"PK\x03\x04",),               # ZIP container
    "hwp":  (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),  # OLE/CFB
}

# Slack assistant thread starter shows roughly four chips on initial render;
# keep this list at four so all entries surface without horizontal overflow.
# Ordered by frequency of use, not alphabetically.
SUGGESTED_PROMPTS = [
    {"title": "오늘의 입찰공고", "message": "오늘 등록된 EMS 관련 입찰공고를 알려줘"},
    {"title": "Notion 검색", "message": "Notion에서 ___ 관련 페이지를 찾아줘"},
    {"title": "경쟁사 조사", "message": "___ 회사를 조사해줘"},
    {"title": "회의록 작성", "message": "방금 회의 내용을 ___ 페이지 아래에 회의록으로 저장해줘"},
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


def _format_uploaded_file_note(cached: dict) -> str:
    """Build a Korean system note announcing an uploaded file to the agent.

    Called from handle_user_message when THREAD_FILE_CACHE has an entry for
    the current thread. The returned string is prepended to user_text so
    Claude sees the file path + format and can call extract_rfp /
    compose_hwpx_draft directly instead of asking the user where the file is.
    """
    kind = cached.get("kind", "")
    path = cached.get("path", "")
    name = cached.get("name", "")

    if kind == "hwpx":
        hint = (
            f"`extract_rfp(source_kind='hwpx_path', source_value='{path}')`를 호출해 "
            "파일을 분석하세요."
        )
    elif kind == "hwp":
        hint = (
            f"`extract_rfp(source_kind='hwp_path', source_value='{path}')`를 호출해 "
            "파일을 분석하세요."
        )
    elif kind == "pdf":
        hint = (
            f"`extract_rfp(source_kind='pdf_path', source_value='{path}')`를 호출해 "
            "파일을 분석하세요. PDF 텍스트가 추출되어 요약·발주처/예산/마감 자동 인식이 가능합니다."
        )
    elif kind == "raw_text":
        hint = (
            f"파일은 텍스트 형식입니다 (경로: {path}). "
            "텍스트 내용이 필요하면 사용자에게 본문을 붙여넣어 달라고 요청한 뒤 "
            "`extract_rfp(source_kind='raw_text', source_value=<내용>)`을 호출하세요."
        )
    else:
        hint = f"파일 형식: {kind} (경로: {path})."

    return (
        "[시스템 안내] 이 대화 스레드에 사용자가 업로드한 파일이 있습니다:\n"
        f"- 파일명: {name}\n"
        f"- 경로: {path}\n"
        f"- 형식: {kind}\n"
        f"{hint}\n"
        "사용자에게 파일 경로를 다시 묻지 마세요. 위 정보로 바로 도구를 호출하세요.\n\n"
    )


def _download_file(file: dict, kind: str | None = None) -> Path:
    """Download a Slack file to a temp directory and return its path.

    Enforces a 50 MB size cap, restricts downloads to files.slack.com, and
    validates magic bytes against the expected file kind. Raises RuntimeError
    with a Korean message on host, size, content-type, or magic-byte violations.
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

        # Slack returns 200 + a generic HTML landing page when the bot
        # token lacks the `files:read` scope (instead of a 401). Detecting
        # this here saves the downstream RFP extractor from a confusing
        # "PDFium: Data format error" — the symptom that initially looked
        # like a corrupt PDF was actually an unauthenticated download.
        content_type = resp.headers.get("Content-Type", "").lower()
        if content_type.startswith("text/html"):
            raise RuntimeError(
                "Slack 파일 다운로드에 실패했습니다 (HTML 응답 수신). "
                "Slack 앱의 OAuth & Permissions에 `files:read` 봇 토큰 스코프가 "
                "추가되어 있는지 확인하고, 추가 후 워크스페이스에 재설치해 주세요."
            )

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

    # Magic-byte validation — defense in depth beyond Content-Type. Catches
    # cases where Slack returns a valid binary that still isn't the file we
    # asked for (corrupted CDN response, scope downgrade, etc).
    expected_magics = _MAGIC_BYTES.get(kind) if kind else None
    if expected_magics:
        with dest.open("rb") as f:
            head = f.read(16)
        if not any(head.startswith(m) for m in expected_magics):
            dest.unlink(missing_ok=True)
            raise RuntimeError(
                f"다운로드된 파일이 {kind.upper()} 형식이 아닙니다. "
                "Slack 앱의 `files:read` 스코프와 파일 무결성을 확인해 주세요."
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

            user_text = payload.get("text", "") or ""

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

                downloaded = []
                for file, kind in accepted:
                    try:
                        dest = _download_file(file, kind=kind)
                        size_kb = round(file.get("size", 0) / 1024, 1)
                        STORE.set_cached_file(thread_ts, {
                            "path": str(dest),
                            "name": file["name"],
                            "kind": kind,
                            "size_kb": size_kb,
                        })
                        downloaded.append((file, size_kb))
                    except Exception as dl_err:
                        logger.exception(f"파일 다운로드 오류 ({file.get('name')}): {dl_err}")
                        say("죄송합니다, 파일 다운로드 중 오류가 발생했습니다.")

                for name in rejected_names:
                    say("❌ 지원하지 않는 파일 형식입니다. .hwp, .hwpx, .pdf 또는 텍스트만 받습니다.")

                # If the user sent ONLY a file (no accompanying caption), park
                # the file in the cache and prompt for the follow-up command.
                # If they sent BOTH a file AND text in the same message, ack
                # briefly and fall through to agent_run with the cached path
                # injected via _format_uploaded_file_note — otherwise the
                # user's text gets silently dropped (the bug that made
                # "upload + 제안서 초안 작성" loop forever).
                if not user_text.strip():
                    # Multi-file uploads are rare but supported. Only the LAST
                    # file actually survives in STORE.set_cached_file (single
                    # slot per thread, overwrites on each call). So we post
                    # ONE consolidated Block Kit message that lists every
                    # received file, and the agent will operate on the most
                    # recently cached one — matching the historical behavior
                    # without spamming a separate button row per file.
                    channel_id = payload.get("channel") or context.get("channel_id")
                    if downloaded:
                        if len(downloaded) == 1:
                            file, size_kb = downloaded[0]
                            question_text = (
                                f"📎 파일 수신: {file['name']} ({size_kb}KB).\n"
                                "어떻게 진행할까요?"
                            )
                        else:
                            file_lines = "\n".join(
                                f"- {f['name']} ({sz}KB)" for f, sz in downloaded
                            )
                            question_text = (
                                f"📎 {len(downloaded)}개 파일 수신:\n{file_lines}\n"
                                "어떻게 진행할까요? (분석은 가장 최근 파일을 대상으로 합니다.)"
                            )
                        options = ["📄 제안서 초안 작성", "📋 내용 요약"]
                        posted = False
                        if channel_id:
                            qid = register_pending_question(
                                thread_ts=thread_ts,
                                channel_id=channel_id,
                                question=question_text,
                                options=options,
                            )
                            blocks = build_question_blocks(qid, question_text, options)
                            try:
                                client.chat_postMessage(
                                    channel=channel_id,
                                    thread_ts=thread_ts,
                                    text=question_text,
                                    blocks=blocks,
                                )
                                posted = True
                            except Exception as exc:
                                logger.warning("file-ack Block Kit post failed: %s", exc)
                        if not posted:
                            say(
                                f"{question_text}\n"
                                "'제안서 초안 작성' 또는 '내용 요약' 등을 말씀해주세요."
                            )
                    return
                for file, size_kb in downloaded:
                    say(f"📎 파일 수신: {file['name']} ({size_kb}KB). 분석을 시작합니다…")
                # Fall through to agent_run below.

            set_status("생각 중…")

            # If a file was uploaded earlier in this thread, surface it to the
            # agent as a system note. Without this, Claude can't know the file
            # exists (the file_intake handler caches the path but agent.run()
            # is a separate code path) and asks the user for the file path
            # again — creating the upload→ack→draft→ask-for-path loop.
            cached_file = STORE.get_cached_file(thread_ts)
            if cached_file:
                user_text = _format_uploaded_file_note(cached_file) + user_text

            # run_with_heartbeat posts a liveness ping if agent_run blocks past
            # ~25s — so a slow multi-tool turn or Claude Code delegation reads
            # as "still working", not "crashed". agent_run itself never returns
            # an empty string anymore (it explains iteration-cap / empty-response
            # cases), so the `or` fallback is belt-and-suspenders only.
            channel_id = payload.get("channel") or context.get("channel_id")
            user_id = payload.get("user", "")
            answer = run_with_heartbeat(
                say,
                lambda: agent_run(
                    user_text=user_text,
                    thread_ts=thread_ts,
                    channel_id=channel_id,  # payload primary; Bolt's assistant context lacks channel_id on these events
                    slack_client=client,
                    user_id=user_id,
                ),
            )
            if answer == BLOCKS_POSTED_SENTINEL:
                return  # blocks already posted to the thread
            _deliver_response(
                response=answer or "응답을 생성하지 못했습니다.",
                say=say,
                client=client,
                channel=channel_id,
                thread_ts=thread_ts,
            )
        except Exception as e:
            logger.exception(f"user_message 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.")

    app.assistant(assistant)
