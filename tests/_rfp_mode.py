"""Shared RFP-mode test gate.

The runtime accepts BOTH the new `KIMBISEO_PROPOSAL_MODE` knob and the legacy
`KIMBISEO_ENABLE_RFP_MODE` / `KIMBISEO_ENABLE_RFP_WRITER_MODE` env vars
(`config.py` maps legacy → new). This module exports a single pytest skipif
marker so every RFP-gated test file honors both — centralised so future env-var
changes only need to update one predicate.

Usage:

    from tests._rfp_mode import rfp_mode_skipif
    pytestmark = rfp_mode_skipif

Leading underscore keeps pytest from collecting this file as a test module.
"""
from __future__ import annotations

import os
import pytest


def _rfp_mode_active() -> bool:
    """True when any accepted RFP-mode activation env var is set."""
    if os.environ.get("KIMBISEO_PROPOSAL_MODE", "").lower() in ("autonomous", "interactive"):
        return True
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1":
        return True
    if os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1":
        return True
    return False


rfp_mode_skipif = pytest.mark.skipif(
    not _rfp_mode_active(),
    reason=(
        "RFP mode dormant; set KIMBISEO_PROPOSAL_MODE=autonomous "
        "(or legacy KIMBISEO_ENABLE_RFP_MODE=1) to run."
    ),
)
