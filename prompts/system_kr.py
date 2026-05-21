"""DEPRECATED — the system prompt is now composed by prompts.capabilities.registry.

This module is retained as a backward-compatible shim: it re-exports
``SYSTEM_PROMPT_KR`` (and the private section constants accessed by tests and
``scripts/capture_legacy_golden.py``) by delegating to the capability modules.

The capability migration landed 2026-05-21. Delete this file once no caller
imports it directly.
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Re-export live values from the capability registry so that importers and
# importlib.reload() callers continue to work unchanged.
#
# IMPORTANT: we must NOT use the config.CONFIG singleton here — it is frozen
# at the first import of `config` and would not pick up env-var changes made
# between importlib.reload() calls (which tests rely on).  Instead we call
# Config.load() fresh every time this module body executes so that reload()
# produces a correctly-gated system prompt.
# ---------------------------------------------------------------------------

from config import Config
from prompts.capabilities import registry, frame
from prompts.capabilities import research as _research_cap
from prompts.capabilities import notion as _notion_cap
from prompts.capabilities import g2b as _g2b_cap
from prompts.capabilities.proposal import _RFP_SECTION, _RFP_WRITER_SECTION

# Mode mutex — kept here so importlib.reload() of THIS module still raises on
# simultaneous activation (tests assert on this via test_both_modes_simultaneously_raises_mutex_error).
_rfp_autonomous = os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1"
_rfp_writer = os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1"
_kms_primary = os.environ.get("KIMBISEO_KMS_PRIMARY") == "1"
if _rfp_autonomous and _rfp_writer:
    raise RuntimeError(
        "KIMBISEO_ENABLE_RFP_MODE와 KIMBISEO_ENABLE_RFP_WRITER_MODE는 동시에 활성화할 수 없습니다. "
        "두 모드 중 하나만 선택하세요."
    )

# Build a fresh Config from the current env (no singleton caching).
#
# IMPORTANT: we must NOT call Config.load() here — it validates secrets that
# are absent in tests (SLACK_BOT_TOKEN etc.) and falls back to Config() with
# proposal_mode="off", silently ignoring any mode env vars tests have set via
# monkeypatch.  Construct Config directly so only the mode flags matter.
_mode = (
    "autonomous" if _rfp_autonomous
    else ("interactive" if _rfp_writer else "off")
)
_config = Config(proposal_mode=_mode, kms_primary=_kms_primary)

# Build the live system prompt from the registry (same path as agent.py uses).
_caps = registry.active_capabilities(_config)
SYSTEM_PROMPT_KR: str = registry.build_system_prompt(_caps)

# ---------------------------------------------------------------------------
# Private section constants — accessed by scripts/capture_legacy_golden.py
# and a handful of tests. Sourced from the canonical capability modules.
# ---------------------------------------------------------------------------

_HEADER: str = frame.HEADER
_SLACK_FORMATTING_SECTION: str = frame.SLACK_FORMATTING
_BLOCK_KIT_DECISION_SECTION: str = frame.BLOCK_KIT
_FOOTER: str = frame.FOOTER

_notion_obj = _notion_cap.get_capability(_config)
_NOTION_SECTION: str = _notion_obj.prompt_section if _notion_obj else ""

_g2b_obj = _g2b_cap.get_capability(_config)
_G2B_SECTION: str = _g2b_obj.prompt_section if _g2b_obj else ""

_research_obj = _research_cap.get_capability(_config)
_KMS_RULES_SECTION: str = _research_obj.prompt_section if _research_obj else ""

# _RFP_SECTION and _RFP_WRITER_SECTION are imported directly from proposal module above.

# Methodology path — mirrored for the golden-file script
_METHODOLOGY_PATH = Path(__file__).parent / "korean_rfp_methodology.md"
try:
    _RFP_METHODOLOGY: str = _METHODOLOGY_PATH.read_text(encoding="utf-8")
except (FileNotFoundError, OSError):
    _RFP_METHODOLOGY = ""
