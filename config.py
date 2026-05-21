"""Single behavior-config object for kimbiseo.

`Config` carries the configuration the capability registry needs to decide
which capabilities are active and how they render. It is loaded once at import
as the module singleton `CONFIG`.

Secrets (Slack/Anthropic/Notion tokens) stay env-only and are validated here so
startup fails fast — `app.py` triggers this by importing `config` after
`load_dotenv()`.

Service-internal env vars (proposal deck paths, thread-state DB path) are read
where they are used and are intentionally NOT centralized here — see the
capability-registry design spec section 5.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

PROPOSAL_MODES = ("off", "autonomous", "interactive")

_REQUIRED_SECRETS = (
    "SLACK_BOT_TOKEN",
    "SLACK_APP_TOKEN",
    "ANTHROPIC_API_KEY",
    "NOTION_API_KEY",
)


@dataclass(frozen=True)
class Config:
    """Registry-gating configuration. Defaults match a fresh install."""

    proposal_mode: str = "off"      # one of PROPOSAL_MODES
    kms_primary: bool = False       # KMS-first research vs web-first

    @classmethod
    def load(cls) -> "Config":
        """Build a Config from the environment, validating as we go.

        Raises SystemExit if a required secret is missing (fail-fast at
        startup). Raises ValueError if the legacy RFP env vars are ambiguous.
        """
        missing = [k for k in _REQUIRED_SECRETS if not os.environ.get(k)]
        if missing:
            raise SystemExit(
                f"Missing required env vars in .env: {', '.join(missing)}"
            )
        return cls(
            proposal_mode=_resolve_proposal_mode(),
            kms_primary=os.environ.get("KIMBISEO_KMS_PRIMARY") == "1",
        )


def _resolve_proposal_mode() -> str:
    """Resolve proposal mode from env.

    `KIMBISEO_PROPOSAL_MODE` (off|autonomous|interactive) is the preferred
    knob. If unset, fall back to the legacy pair `KIMBISEO_ENABLE_RFP_MODE`
    / `KIMBISEO_ENABLE_RFP_WRITER_MODE`. Both legacy flags set at once is
    ambiguous input and raises — boundary validation, not a runtime mutex.
    """
    explicit = os.environ.get("KIMBISEO_PROPOSAL_MODE")
    if explicit:
        if explicit not in PROPOSAL_MODES:
            raise ValueError(
                f"KIMBISEO_PROPOSAL_MODE must be one of {PROPOSAL_MODES}, "
                f"got {explicit!r}"
            )
        return explicit
    autonomous = os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1"
    interactive = os.environ.get("KIMBISEO_ENABLE_RFP_WRITER_MODE") == "1"
    if autonomous and interactive:
        raise ValueError(
            "Ambiguous proposal mode: both KIMBISEO_ENABLE_RFP_MODE and "
            "KIMBISEO_ENABLE_RFP_WRITER_MODE are set. Set exactly one, or "
            "use KIMBISEO_PROPOSAL_MODE."
        )
    if autonomous:
        return "autonomous"
    if interactive:
        return "interactive"
    return "off"


# Module singleton. Imported after load_dotenv() — see app.py ordering note.
# Guarded so importing `config` in a tool-less test process does not crash:
# tests construct Config() directly; only the live app needs CONFIG.
try:
    CONFIG = Config.load()
except (SystemExit, ValueError):
    if "pytest" in sys.modules:
        CONFIG = Config()
    else:
        raise
