"""Tests for RFP file-intake logic in listeners.assistant.handle_user_message."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from listeners.assistant import _accept_file, register_assistant
from services.thread_state import STORE, InMemoryThreadStateStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_file(name: str, mimetype: str, size: int = 20480, file_id: str = "F001") -> dict:
    return {
        "id": file_id,
        "name": name,
        "mimetype": mimetype,
        "size": size,
        "url_private_download": f"https://files.slack.com/files/{file_id}/{name}",
    }


def _make_payload(files: list[dict], text: str = "") -> dict:
    return {"text": text, "files": files, "ts": "1234567890.000100"}


def _invoke_handler(payload: dict, *, thread_ts: str = "1234567890.000100"):
    """Drive handle_user_message through register_assistant with mocked Bolt args."""
    say = MagicMock()
    set_status = MagicMock()
    logger = MagicMock()
    client = MagicMock()
    context = {"thread_ts": thread_ts}

    # Capture the handler registered on the assistant object
    captured = {}

    class _FakeAssistant:
        def thread_started(self, fn):
            return fn
        def user_message(self, fn):
            captured["handler"] = fn
            return fn

    class _FakeApp:
        def assistant(self, _):
            pass

    with patch("listeners.assistant.Assistant", return_value=_FakeAssistant()):
        register_assistant(_FakeApp())

    handler = captured["handler"]
    handler(payload=payload, set_status=set_status, say=say, logger=logger, context=context, client=client)
    return say, set_status, logger


@pytest.fixture(autouse=True)
def _reset_store_between_tests():
    """Ensure each test starts with a clean store."""
    if isinstance(STORE, InMemoryThreadStateStore):
        STORE._history.clear()
        STORE._files.clear()
    yield


# ---------------------------------------------------------------------------
# _accept_file unit tests
# ---------------------------------------------------------------------------

def test_accept_hwp():
    assert _accept_file({"name": "proposal.hwp", "mimetype": "application/octet-stream"}) == "hwp"


def test_accept_hwpx():
    assert _accept_file({"name": "doc.hwpx", "mimetype": "application/octet-stream"}) == "hwpx"


def test_accept_pdf():
    assert _accept_file({"name": "rfp.pdf", "mimetype": "application/pdf"}) == "pdf"


def test_accept_txt_with_text_plain():
    assert _accept_file({"name": "brief.txt", "mimetype": "text/plain"}) == "raw_text"


def test_reject_txt_with_octet_stream():
    assert _accept_file({"name": "brief.txt", "mimetype": "application/octet-stream"}) is None


def test_reject_docx():
    assert _accept_file({"name": "draft.docx", "mimetype": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}) is None


def test_reject_octet_stream_no_known_extension():
    assert _accept_file({"name": "binary.bin", "mimetype": "application/octet-stream"}) is None


def test_octet_stream_with_hwp_extension_accepted():
    """Extension wins over mimetype — Slack often sends .hwp as octet-stream."""
    assert _accept_file({"name": "rfp.hwp", "mimetype": "application/octet-stream"}) == "hwp"


# ---------------------------------------------------------------------------
# Integration: handle_user_message with mocked download
# ---------------------------------------------------------------------------

def _mock_download(dest_path: Path):
    """Patch _download_file to write dummy bytes and return dest_path."""
    def fake_download(file_dict):
        dest_path.write_bytes(b"dummy")
        return dest_path
    return fake_download


@patch("listeners.assistant._download_file")
def test_hwp_accepted_cached_ack_no_agent(mock_dl, tmp_path):
    dest = tmp_path / "rfp.hwp"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("rfp.hwp", "application/octet-stream", size=51200)
    say, set_status, _ = _invoke_handler(_make_payload([file]), thread_ts="T-hwp")

    # Cache populated
    assert STORE.get_cached_file("T-hwp") is not None
    assert STORE.get_cached_file("T-hwp")["kind"] == "hwp"
    assert STORE.get_cached_file("T-hwp")["name"] == "rfp.hwp"

    # Korean ack sent
    ack_call = say.call_args_list[0][0][0]
    assert "📎 파일 수신" in ack_call
    assert "rfp.hwp" in ack_call
    assert "50.0KB" in ack_call

    # set_status used the file variant
    set_status.assert_called_with("📎 파일 처리 중…")


@patch("listeners.assistant._download_file")
def test_hwpx_accepted(mock_dl, tmp_path):
    dest = tmp_path / "doc.hwpx"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("doc.hwpx", "application/octet-stream")
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-hwpx")

    assert STORE.get_cached_file("T-hwpx")["kind"] == "hwpx"
    assert "파일 수신" in say.call_args_list[0][0][0]


@patch("listeners.assistant._download_file")
def test_pdf_accepted(mock_dl, tmp_path):
    dest = tmp_path / "rfp.pdf"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("rfp.pdf", "application/pdf")
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-pdf")

    assert STORE.get_cached_file("T-pdf")["kind"] == "pdf"
    assert "파일 수신" in say.call_args_list[0][0][0]


@patch("listeners.assistant._download_file")
def test_txt_small_accepted_as_raw_text(mock_dl, tmp_path):
    dest = tmp_path / "brief.txt"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("brief.txt", "text/plain", size=10240)
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-txt")

    assert STORE.get_cached_file("T-txt")["kind"] == "raw_text"
    assert "파일 수신" in say.call_args_list[0][0][0]


def test_docx_rejected_with_korean_error():
    file = _make_file("draft.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-docx")

    assert STORE.get_cached_file("T-docx") is None
    assert "❌" in say.call_args_list[0][0][0]
    assert "지원하지 않는" in say.call_args_list[0][0][0]


def test_octet_stream_without_known_ext_rejected():
    file = _make_file("binary.bin", "application/octet-stream")
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-bin")

    assert STORE.get_cached_file("T-bin") is None
    assert "❌" in say.call_args_list[0][0][0]


@patch("listeners.assistant._download_file")
def test_octet_stream_with_hwp_ext_accepted(mock_dl, tmp_path):
    dest = tmp_path / "rfp2.hwp"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("rfp2.hwp", "application/octet-stream")
    say, _, _ = _invoke_handler(_make_payload([file]), thread_ts="T-octet-hwp")

    assert STORE.get_cached_file("T-octet-hwp")["kind"] == "hwp"
    assert "파일 수신" in say.call_args_list[0][0][0]


@patch("listeners.assistant._download_file")
def test_multiple_files_valid_and_invalid(mock_dl, tmp_path):
    """Valid files are cached + acked; invalid ones produce rejection messages."""
    dest_hwp = tmp_path / "a.hwp"
    dest_pdf = tmp_path / "b.pdf"

    def fake_dl(file_dict, **kw):
        name = file_dict["name"]
        dest = tmp_path / name
        dest.write_bytes(b"x")
        return dest

    mock_dl.side_effect = fake_dl

    files = [
        _make_file("a.hwp", "application/octet-stream", file_id="F001"),
        _make_file("b.pdf", "application/pdf", file_id="F002"),
        _make_file("c.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", file_id="F003"),
    ]
    say, _, _ = _invoke_handler(_make_payload(files), thread_ts="T-multi")

    # Last accepted file wins in cache (b.pdf overwrites a.hwp)
    assert STORE.get_cached_file("T-multi")["name"] == "b.pdf"

    say_texts = [call[0][0] for call in say.call_args_list]
    acks = [t for t in say_texts if "파일 수신" in t]
    rejects = [t for t in say_texts if "❌" in t]

    # Multi-file uploads now collapse to ONE consolidated ack listing every
    # accepted file (Block Kit when channel_id is present; this test has no
    # channel_id so it falls back to plain say()). One message instead of N
    # keeps the thread quieter and matches the "last cached file wins" reality.
    assert len(acks) == 1                       # one consolidated ack
    assert "a.hwp" in acks[0] and "b.pdf" in acks[0]  # both names mentioned
    assert "2개 파일 수신" in acks[0]          # count surfaced
    assert len(rejects) == 1                    # docx still rejected separately


@patch("listeners.assistant._download_file")
def test_thread_file_cache_isolated_per_thread(mock_dl, tmp_path):
    def fake_dl(file_dict, **kw):
        dest = tmp_path / file_dict["name"]
        dest.write_bytes(b"x")
        return dest

    mock_dl.side_effect = fake_dl

    f1 = _make_file("first.hwp", "application/octet-stream", file_id="FA")
    f2 = _make_file("second.pdf", "application/pdf", file_id="FB")

    _invoke_handler(_make_payload([f1]), thread_ts="T-thread-A")
    _invoke_handler(_make_payload([f2]), thread_ts="T-thread-B")

    assert STORE.get_cached_file("T-thread-A")["kind"] == "hwp"
    assert STORE.get_cached_file("T-thread-B")["kind"] == "pdf"
    assert STORE.get_cached_file("T-thread-A")["name"] != STORE.get_cached_file("T-thread-B")["name"]


@patch("listeners.assistant.agent_run")
def test_no_files_calls_agent_run(mock_run):
    """Regression: when no files, agent_run must still be called."""
    mock_run.return_value = "응답"
    payload = {"text": "안녕", "ts": "1111.0000"}
    say, set_status, _ = _invoke_handler(payload, thread_ts="T-nofile")

    mock_run.assert_called_once()
    say.assert_called_once_with("응답")
    set_status.assert_called_with("생각 중…")


# ---------------------------------------------------------------------------
# _download_file: size cap and host allowlist (Blocker E)
# ---------------------------------------------------------------------------

def test_download_file_rejects_disallowed_host(tmp_path):
    """URLs from non-Slack hosts must raise RuntimeError."""
    from listeners.assistant import _download_file

    file = {
        "name": "evil.hwpx",
        "url_private_download": "https://evil.example.com/steal.hwpx",
    }
    with pytest.raises(RuntimeError, match="파일 호스트가 허용되지 않습니다"):
        _download_file(file)


def test_download_file_rejects_oversized_content_length(tmp_path):
    """A Content-Length header exceeding 50 MB must raise RuntimeError."""
    from listeners.assistant import _download_file

    file = {
        "name": "huge.hwpx",
        "url_private_download": "https://files.slack.com/files/huge.hwpx",
    }
    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": str(60 * 1024 * 1024)}
    mock_resp.raise_for_status = MagicMock()
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    with patch("listeners.assistant.requests.get", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="50MB"):
            _download_file(file)


def test_download_file_rejects_oversized_streaming(tmp_path):
    """Streaming content that exceeds 50 MB mid-transfer must raise RuntimeError."""
    from listeners.assistant import _download_file, _MAX_DOWNLOAD_BYTES

    file = {
        "name": "stream_huge.hwpx",
        "url_private_download": "https://files.slack.com/files/stream_huge.hwpx",
    }
    # Two chunks: first is fine, second pushes over the limit
    chunk_size = _MAX_DOWNLOAD_BYTES // 2 + 1
    chunks = [b"x" * chunk_size, b"x" * chunk_size]

    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": "0"}  # No hint upfront
    mock_resp.raise_for_status = MagicMock()
    mock_resp.iter_content = MagicMock(return_value=iter(chunks))
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    with patch("listeners.assistant.requests.get", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="스트리밍 중 감지"):
            _download_file(file)


def test_download_file_accepts_valid_file(tmp_path):
    """A small file from files.slack.com downloads successfully."""
    from listeners.assistant import _download_file

    file = {
        "name": "rfp.hwpx",
        "url_private_download": "https://files.slack.com/files/rfp.hwpx",
    }
    content = b"valid hwpx content"
    chunks = [content]

    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": str(len(content))}
    mock_resp.raise_for_status = MagicMock()
    mock_resp.iter_content = MagicMock(return_value=iter(chunks))
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)

    with patch("listeners.assistant.requests.get", return_value=mock_resp):
        dest = _download_file(file)

    assert dest.name == "rfp.hwpx"
    assert dest.read_bytes() == content


# ---------------------------------------------------------------------------
# Cached-file-context injection into agent_run (loop-bug fix)
# ---------------------------------------------------------------------------

def test_cached_hwpx_prepends_extract_rfp_hint_to_agent_run():
    """When a thread has a cached .hwpx file and the user sends a text message,
    agent_run must receive a user_text that hints Claude to call extract_rfp
    with the right path — otherwise Claude asks for the file path and loops."""
    from listeners.assistant import _format_uploaded_file_note

    cached = {
        "path": "C:/tmp/test.hwpx",
        "name": "테스트.hwpx",
        "kind": "hwpx",
        "size_kb": 128.6,
    }
    note = _format_uploaded_file_note(cached)

    assert "[시스템 안내]" in note
    assert "C:/tmp/test.hwpx" in note
    assert "테스트.hwpx" in note
    assert "extract_rfp" in note
    assert "hwpx_path" in note
    assert "파일 경로를 다시 묻지 마세요" in note


def test_cached_pdf_routes_to_extract_rfp():
    """PDFs now route through extract_rfp(source_kind='pdf_path') so Claude can
    summarise or parse the file inline without going through the full compose pipeline."""
    from listeners.assistant import _format_uploaded_file_note

    cached = {"path": "C:/tmp/r.pdf", "name": "r.pdf", "kind": "pdf", "size_kb": 1.0}
    note = _format_uploaded_file_note(cached)

    assert "extract_rfp" in note
    assert "pdf_path" in note
    assert "C:/tmp/r.pdf" in note
    assert "compose_hwpx_draft" not in note


def test_cached_hwp_uses_hwp_path_source_kind():
    from listeners.assistant import _format_uploaded_file_note

    cached = {"path": "C:/tmp/r.hwp", "name": "r.hwp", "kind": "hwp", "size_kb": 1.0}
    note = _format_uploaded_file_note(cached)

    assert "hwp_path" in note
    assert "hwpx_path" not in note
    assert "C:/tmp/r.hwp" in note


def test_no_cached_file_means_no_note_injected():
    """Regression guard: when the store has no cached file for this thread,
    agent_run gets the user_text as-is (the existing test_no_files_calls_agent_run
    already covers this path; this is just to make the contract explicit)."""
    STORE.clear_thread("T_no_file")
    assert STORE.get_cached_file("T_no_file") is None


# ---------------------------------------------------------------------------
# File + text in the same message: must call agent_run (was the loop bug)
# ---------------------------------------------------------------------------

@patch("listeners.assistant._download_file")
@patch("listeners.assistant.agent_run")
def test_file_with_text_invokes_agent_run(mock_agent, mock_dl, tmp_path):
    """When the user uploads a file AND types text in the SAME message,
    the handler must cache the file AND call agent_run with the text.
    The previous behavior dropped the text and just acked the file,
    creating an upload+text → ack → no-response loop."""
    dest = tmp_path / "rfp.hwpx"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)
    mock_agent.return_value = "응답 메시지"

    file = _make_file("rfp.hwpx", "application/octet-stream", size=51200)
    say, _, _ = _invoke_handler(
        _make_payload([file], text="제안서 초안 작성"),
        thread_ts="T-file-text",
    )

    # File cached
    assert STORE.get_cached_file("T-file-text") is not None
    assert STORE.get_cached_file("T-file-text")["kind"] == "hwpx"

    # agent_run WAS called with the user's text (with cached file note prepended)
    mock_agent.assert_called_once()
    call_kwargs = mock_agent.call_args.kwargs
    assert "제안서 초안 작성" in call_kwargs["user_text"]
    # The injected note should also be present
    assert "[시스템 안내]" in call_kwargs["user_text"]
    assert "rfp.hwpx" in call_kwargs["user_text"]

    # The brief ack was sent, then the agent's response
    say_args = [c[0][0] for c in say.call_args_list]
    assert any("📎 파일 수신" in s and "분석을 시작합니다" in s for s in say_args)
    assert "응답 메시지" in say_args


@patch("listeners.assistant._download_file")
@patch("listeners.assistant.agent_run")
def test_file_without_text_does_not_invoke_agent_run(mock_agent, mock_dl, tmp_path):
    """Regression guard: file-only upload (no text) still parks the file
    and returns without calling agent_run, just like before."""
    dest = tmp_path / "rfp.hwpx"
    mock_dl.side_effect = lambda f, **kw: (dest.write_bytes(b"x") or dest)

    file = _make_file("rfp.hwpx", "application/octet-stream", size=51200)
    _invoke_handler(_make_payload([file], text=""), thread_ts="T-file-only")

    assert STORE.get_cached_file("T-file-only") is not None
    mock_agent.assert_not_called()
