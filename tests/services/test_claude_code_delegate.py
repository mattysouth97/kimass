"""Tests for services.claude_code_delegate.

All subprocess calls are mocked — no actual `claude` invocation occurs.
Covers: binary resolution, URL extraction, output parsing, happy-path,
and all failure modes.
"""

import json
import subprocess
from unittest.mock import MagicMock, patch

import pytest

import services.claude_code_delegate as ccd
from services.claude_code_delegate import delegate, _extract_figma_urls, _parse_output


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    m = MagicMock(spec=subprocess.CompletedProcess)
    m.stdout = stdout
    m.stderr = stderr
    m.returncode = returncode
    return m


def _ok_stdout(result: str = "Done — https://www.figma.com/design/ABC123/MyFile") -> str:
    return json.dumps({"result": result, "session_id": "s1"})


# ---------------------------------------------------------------------------
# 1. Binary resolution (3 tests)
# ---------------------------------------------------------------------------

def test_binary_default_is_claude(monkeypatch):
    monkeypatch.delenv("KIMBISEO_CLAUDE_BINARY", raising=False)
    assert ccd._resolve_binary() == "claude"


def test_binary_env_override(monkeypatch):
    monkeypatch.setenv("KIMBISEO_CLAUDE_BINARY", "/usr/local/bin/claude")
    assert ccd._resolve_binary() == "/usr/local/bin/claude"


def test_binary_env_whitespace_stripped(monkeypatch):
    monkeypatch.setenv("KIMBISEO_CLAUDE_BINARY", "  /opt/claude/bin/claude  ")
    assert ccd._resolve_binary() == "/opt/claude/bin/claude"


# ---------------------------------------------------------------------------
# 2. Figma URL extraction (6 tests)
# ---------------------------------------------------------------------------

def test_extract_single_design_url():
    urls = _extract_figma_urls("see https://www.figma.com/design/ABC123/MyFile here")
    assert urls == ["https://www.figma.com/design/ABC123/MyFile"]


def test_extract_figjam_board_url():
    urls = _extract_figma_urls("board at https://www.figma.com/board/XYZ999/Board end")
    assert urls == ["https://www.figma.com/board/XYZ999/Board"]


def test_extract_strips_trailing_punctuation():
    urls = _extract_figma_urls("(https://www.figma.com/file/DEF456/File).")
    assert urls == ["https://www.figma.com/file/DEF456/File"]


def test_extract_dedup_preserves_order():
    text = (
        "first https://www.figma.com/design/A1/X "
        "second https://www.figma.com/design/B2/Y "
        "again https://www.figma.com/design/A1/X"
    )
    urls = _extract_figma_urls(text)
    assert urls == [
        "https://www.figma.com/design/A1/X",
        "https://www.figma.com/design/B2/Y",
    ]


def test_extract_empty_input_returns_empty_list():
    assert _extract_figma_urls("") == []
    assert _extract_figma_urls(None) == []


def test_extract_ignores_non_figma_urls():
    text = "see https://github.com/org/repo and https://notion.so/page"
    assert _extract_figma_urls(text) == []


# ---------------------------------------------------------------------------
# 3. Result parsing (4 tests)
# ---------------------------------------------------------------------------

def test_parse_single_json_object():
    out = json.dumps({"result": "hello world", "session_id": "s1"})
    assert _parse_output(out) == "hello world"


def test_parse_jsonl_takes_last_result_line():
    lines = [
        json.dumps({"type": "system"}),
        json.dumps({"type": "assistant", "text": "thinking"}),
        json.dumps({"result": "final answer", "session_id": "s2"}),
    ]
    assert _parse_output("\n".join(lines)) == "final answer"


def test_parse_unparseable_returns_raw_stdout():
    raw = "not json at all {broken"
    assert _parse_output(raw) == raw


def test_parse_empty_or_none_returns_empty_string():
    assert _parse_output("") == ""
    assert _parse_output(None) == ""


# ---------------------------------------------------------------------------
# 4. delegate() happy path (4 tests)
# ---------------------------------------------------------------------------

def test_happy_path_returns_correct_keys():
    with patch("subprocess.run", return_value=_completed(_ok_stdout())):
        r = delegate("create a wireframe")
    assert r["success"] is True
    assert "figma_urls" in r
    assert r["error"] is None
    assert isinstance(r["elapsed_seconds"], float)
    assert "result" in r


def test_allowed_tools_becomes_comma_joined_arg():
    with patch("subprocess.run", return_value=_completed(_ok_stdout())) as mock_run:
        delegate("task", allowed_tools=["mcp__figma__create", "mcp__figma__edit"])
    argv = mock_run.call_args[0][0]
    idx = argv.index("--allowed-tools")
    assert argv[idx + 1] == "mcp__figma__create,mcp__figma__edit"


def test_kimbiseo_claude_binary_changes_argv0(monkeypatch):
    monkeypatch.setenv("KIMBISEO_CLAUDE_BINARY", "C:\\custom\\claude.exe")
    with patch("subprocess.run", return_value=_completed(_ok_stdout())) as mock_run:
        delegate("task")
    assert mock_run.call_args[0][0][0] == "C:\\custom\\claude.exe"


def test_env_passed_to_subprocess_contains_pythonioencoding():
    with patch("subprocess.run", return_value=_completed(_ok_stdout())) as mock_run:
        delegate("task")
    passed_env = mock_run.call_args.kwargs["env"]
    assert passed_env["PYTHONIOENCODING"] == "utf-8"


# ---------------------------------------------------------------------------
# 5. delegate() failure modes (7 tests)
# ---------------------------------------------------------------------------

def test_empty_task_returns_failure_with_empty_in_error():
    r = delegate("")
    assert r["success"] is False
    assert "empty" in r["error"]


def test_whitespace_only_task_returns_failure_with_empty_in_error():
    r = delegate("   \n\t  ")
    assert r["success"] is False
    assert "empty" in r["error"]


def test_file_not_found_returns_failure_with_hint():
    with patch("subprocess.run", side_effect=FileNotFoundError("not found")):
        r = delegate("task")
    assert r["success"] is False
    assert "not found" in r["error"].lower()
    assert "KIMBISEO_CLAUDE_BINARY" in r["error"]


def test_timeout_returns_failure_with_timeout_message():
    exc = subprocess.TimeoutExpired(cmd="claude", timeout=1800)
    exc.stdout = "partial output so far"
    with patch("subprocess.run", side_effect=exc):
        r = delegate("task", timeout_seconds=1800)
    assert r["success"] is False
    assert "timeout after 1800s" in r["error"]
    assert r["result"] == "partial output so far"


def test_nonzero_exit_returns_failure_with_exit_code_and_stderr():
    with patch("subprocess.run", return_value=_completed(
        stdout="", stderr="something exploded", returncode=3
    )):
        r = delegate("task")
    assert r["success"] is False
    assert "exited 3" in r["error"]
    assert "something exploded" in r["error"]


def test_nonzero_exit_with_figma_url_in_stdout_surfaces_urls():
    stdout_with_url = "partial: https://www.figma.com/design/ZZZ999/PartialFile"
    with patch("subprocess.run", return_value=_completed(
        stdout=stdout_with_url, stderr="err", returncode=1
    )):
        r = delegate("task")
    assert r["success"] is False
    assert r["figma_urls"] == ["https://www.figma.com/design/ZZZ999/PartialFile"]


def test_bad_json_but_returncode_zero_returns_success_with_raw_stdout():
    with patch("subprocess.run", return_value=_completed(stdout="not json {broken")):
        r = delegate("task")
    assert r["success"] is True
    assert r["result"] == "not json {broken"


# ---------------------------------------------------------------------------
# 6. Figma URL surfaced in successful result
# ---------------------------------------------------------------------------

def test_figma_urls_extracted_from_successful_result():
    result_text = "Created https://www.figma.com/design/ABC123/MyFile — enjoy!"
    with patch("subprocess.run", return_value=_completed(_ok_stdout(result_text))):
        r = delegate("create a wireframe")
    assert r["success"] is True
    assert "https://www.figma.com/design/ABC123/MyFile" in r["figma_urls"]
