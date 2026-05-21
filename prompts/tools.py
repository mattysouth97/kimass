"""DEPRECATED — tool schemas are now owned by the capability modules.

This module is retained as a backward-compatible shim: it re-exports
``NOTION_TOOLS``, ``_LEGACY_TOOLS``, ``_RFP_TOOLS``, and ``_KMS_TOOLS``
by delegating to the capability modules, so that existing importers and
``importlib.reload()`` callers continue to work unchanged.

The capability migration landed 2026-05-21. Delete this file once no caller
imports it directly.
"""
from __future__ import annotations

import os

# Mode mutex — kept here so importlib.reload() of THIS module still raises on
# simultaneous activation (tests assert on this via test_both_modes_simultaneously_raises_mutex_error).
_rfp_autonomous = os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1"
_rfp_writer = os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1"
if _rfp_autonomous and _rfp_writer:
    raise RuntimeError(
        "KIMBISEO_ENABLE_RFP_MODE와 KIMBISEO_ENABLE_RFP_WRITER_MODE는 동시에 활성화할 수 없습니다. "
        "두 모드 중 하나만 선택하세요."
    )

# ---------------------------------------------------------------------------
# Import the canonical schemas from capability modules.
# ---------------------------------------------------------------------------
from prompts.capabilities.notion import _NOTION_TOOLS
from prompts.capabilities.g2b import _G2B_TOOLS
from prompts.capabilities.research import _RESEARCH_TOOLS
from prompts.capabilities.core import _ASK_USER_QUESTION_TOOL
from prompts.capabilities.proposal import _RFP_TOOLS

# Reconstruct the legacy groupings that test_rfp_to_hwp_e2e.py imports directly.
# _LEGACY_TOOLS: everything except RFP pipeline tools (notion + g2b + research + ask_user_question).
# Order matches the original prompts/tools.py so schema↔function tests are unaffected.
_LEGACY_TOOLS: list[dict] = (
    _NOTION_TOOLS          # notion_search, notion_read_page, …, notion_query_projects
    + [_ASK_USER_QUESTION_TOOL]
    + [_G2B_TOOLS[0]]      # g2b_search_bids (single tool)
    + _RESEARCH_TOOLS      # web_search, web_fetch, deep_research, kms_* (7 tools)
)

# _KMS_TOOLS: the KMS-specific subset (for callers that imported this name).
_KMS_TOOLS: list[dict] = [
    t for t in _RESEARCH_TOOLS
    if t["name"] in {
        "deep_research",
        "kms_record_slack_thread",
        "kms_record_research_session",
        "kms_query",
        "kms_find_page",
    }
]

# NOTION_TOOLS: the full set exposed to the agent (gated by env vars).
NOTION_TOOLS: list[dict] = (
    _LEGACY_TOOLS
    + (_RFP_TOOLS if (_rfp_autonomous or _rfp_writer) else [])
)
