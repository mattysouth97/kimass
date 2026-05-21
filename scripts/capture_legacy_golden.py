"""One-shot: snapshot the legacy frozen prompt/tool assembly to golden files.

Run THREE times, once per mode, before the capability migration begins:

    .venv/Scripts/python.exe scripts/capture_legacy_golden.py off
    $env:KIMBISEO_ENABLE_RFP_MODE=1;        .venv/Scripts/python.exe scripts/capture_legacy_golden.py autonomous
    $env:KIMBISEO_ENABLE_RFP_WRITER_MODE=1; .venv/Scripts/python.exe scripts/capture_legacy_golden.py interactive

Each run reads the env-frozen legacy modules and writes:
    tests/fixtures/legacy/system_prompt_<mode>.txt
    tests/fixtures/legacy/tools_<mode>.json

The `off`-mode run additionally writes per-section goldens used by the
per-capability tests:
    tests/fixtures/legacy/section_<name>.txt   (notion, g2b, kms_rules,
                                                header, slack_formatting,
                                                block_kit, footer)
and the kms_primary variant:
    tests/fixtures/legacy/section_kms_rules_primary.txt
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

_OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "legacy"


def main(mode: str) -> None:
    _OUT.mkdir(parents=True, exist_ok=True)
    import prompts.system_kr as sk
    import prompts.tools as tk
    importlib.reload(sk)
    importlib.reload(tk)

    (_OUT / f"system_prompt_{mode}.txt").write_text(sk.SYSTEM_PROMPT_KR, encoding="utf-8")
    (_OUT / f"tools_{mode}.json").write_text(
        json.dumps(tk.NOTION_TOOLS, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if mode == "off":
        sections = {
            "header": sk._HEADER,
            "slack_formatting": sk._SLACK_FORMATTING_SECTION,
            "block_kit": sk._BLOCK_KIT_DECISION_SECTION,
            "footer": sk._FOOTER,
            "notion": sk._NOTION_SECTION,
            "g2b": sk._G2B_SECTION,
            "kms_rules": sk._KMS_RULES_SECTION,
        }
        for name, text in sections.items():
            (_OUT / f"section_{name}.txt").write_text(text, encoding="utf-8")
        # kms_primary variant
        os.environ["KIMBISEO_KMS_PRIMARY"] = "1"
        importlib.reload(sk)
        (_OUT / "section_kms_rules_primary.txt").write_text(
            sk._KMS_RULES_SECTION, encoding="utf-8"
        )
        del os.environ["KIMBISEO_KMS_PRIMARY"]


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "off")
