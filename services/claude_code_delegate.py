"""Delegate a design task to a Claude Code subprocess.

The spawned `claude -p` process inherits the user's Claude Code MCP
configuration, including the working claude.ai Figma server. kimbiseo
can drive Figma file creation without holding its own (currently broken)
FIGMA_MCP_TOKEN — the auth lives in the user's Claude Code config.

Gating:
  KIMBISEO_ENABLE_CC_DELEGATE=1 must be set in .env before the tool
  is added to the design-agent tool list.

Binary resolution:
  KIMBISEO_CLAUDE_BINARY (absolute path, whitespace-stripped) →
  falls back to "claude" for PATH lookup.
"""

import json
import logging
import os
import re
import subprocess
import time
from typing import Optional

_log = logging.getLogger("kimbiseo.claude_code_delegate")

_DEFAULT_TIMEOUT_SECONDS = 1800  # 30 min

# Matches figma.com design / board / file / slides / make / proto URLs.
# Trailing punctuation is stripped in post-processing.
_FIGMA_URL_RE = re.compile(
    r"https?://(?:www\.)?figma\.com/(?:design|board|file|slides|make|proto)"
    r"/[A-Za-z0-9]+(?:/[^\s\)\]]*)?",
    re.IGNORECASE,
)

_TRAILING_PUNCT = re.compile(r"[.,;:)\]]+$")


def _resolve_binary() -> str:
    raw = os.environ.get("KIMBISEO_CLAUDE_BINARY", "")
    return raw.strip() if raw.strip() else "claude"


def _extract_figma_urls(text: str) -> list:
    """Return deduplicated Figma URLs preserving first-appearance order."""
    if not text:
        return []
    seen: dict = {}
    for match in _FIGMA_URL_RE.finditer(text):
        url = _TRAILING_PUNCT.sub("", match.group(0))
        if url not in seen:
            seen[url] = None
    return list(seen.keys())


def _parse_output(stdout: str) -> str:
    """Extract the result string from claude --output-format json output.

    Handles:
    - Single JSON object with a ``result`` field.
    - JSONL (multiple lines): scan lines in reverse for the last object
      that has a ``result`` field.
    - Unparseable: return raw stdout.
    """
    if not stdout or not stdout.strip():
        return ""

    # Try single JSON object first.
    try:
        obj = json.loads(stdout)
        if isinstance(obj, dict) and "result" in obj:
            return obj["result"] or ""
        # Valid JSON but no result key — fall through to raw.
        return stdout
    except json.JSONDecodeError:
        pass

    # JSONL: iterate lines in reverse, find last line with a result field.
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and "result" in obj:
                return obj["result"] or ""
        except json.JSONDecodeError:
            continue

    # Total parse failure: return raw stdout.
    return stdout


def delegate(
    task: str,
    *,
    allowed_tools: Optional[list] = None,
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    """Run a task in a Claude Code subprocess.

    Returns a dict with keys:
      success (bool), result (str), figma_urls (list[str]),
      error (str | None), elapsed_seconds (float).

    Never raises.
    """
    start = time.monotonic()

    def _fail(error: str, result: str = "", figma_urls: Optional[list] = None) -> dict:
        return {
            "success": False,
            "result": result,
            "figma_urls": figma_urls or [],
            "error": error,
            "elapsed_seconds": round(time.monotonic() - start, 3),
        }

    # --- input validation ---
    if not task or not task.strip():
        return _fail("task is empty")

    binary = _resolve_binary()

    argv = [binary, "-p", task, "--output-format", "json", "--permission-mode", "acceptEdits"]
    if allowed_tools:
        argv += ["--allowed-tools", ",".join(allowed_tools)]

    child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    _log.info("cc_delegate START binary=%s timeout=%ds task=%r",
              binary, timeout_seconds, task[:80])

    # --- subprocess ---
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            env=child_env,
        )
    except FileNotFoundError:
        msg = (
            f"`{binary}` not found. Install Claude Code CLI or set "
            "KIMBISEO_CLAUDE_BINARY to the absolute path."
        )
        _log.warning("cc_delegate FAILED %s", msg)
        return _fail(msg)
    except subprocess.TimeoutExpired as exc:
        partial_stdout = (exc.stdout or "") if hasattr(exc, "stdout") else ""
        if isinstance(partial_stdout, bytes):
            partial_stdout = partial_stdout.decode("utf-8", errors="replace")
        msg = f"timeout after {timeout_seconds}s"
        _log.warning("cc_delegate FAILED %s", msg)
        return _fail(msg, result=partial_stdout,
                     figma_urls=_extract_figma_urls(partial_stdout))

    # --- non-zero exit ---
    if proc.returncode != 0:
        stderr_fragment = (proc.stderr or "")[:200]
        msg = f"claude exited {proc.returncode}: {stderr_fragment}"
        combined = (proc.stdout or "") + " " + (proc.stderr or "")
        urls = _extract_figma_urls(combined)
        _log.warning("cc_delegate FAILED returncode=%d", proc.returncode)
        return _fail(msg, result=proc.stdout or "", figma_urls=urls)

    # --- parse output ---
    result_text = _parse_output(proc.stdout or "")
    combined = (proc.stdout or "") + result_text
    urls = _extract_figma_urls(combined)

    elapsed = round(time.monotonic() - start, 3)
    _log.info("cc_delegate OK elapsed=%.1fs figma_urls=%d", elapsed, len(urls))

    return {
        "success": True,
        "result": result_text,
        "figma_urls": urls,
        "error": None,
        "elapsed_seconds": elapsed,
    }
