"""
Smoke tests for services/hwpx_runner.py — exercises the REAL hwpx-core CLI.

Skipped by default unless ALL of the following are true:
  1. HWPX_CORE_SKILL_DIR env var is set (or the default path exists)
  2. The build_hwpx.py script file actually exists at SKILL_DIR/scripts/
  3. KIMBISEO_RUN_SMOKE=1 env var is set
  4. KIMBISEO_ENABLE_RFP_MODE=1 env var is set

These are integration tests and should never run in CI unless the hwpx-core
skill is available in the environment.
"""

import os
import tempfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

_SKILL_DIR_ENV = os.environ.get("HWPX_CORE_SKILL_DIR") or "c:/Users/Nam/.claude/skills/hwpx-core"
_BUILD_SCRIPT = Path(_SKILL_DIR_ENV) / "scripts" / "build_hwpx.py"


@pytest.mark.skipif(
    not _BUILD_SCRIPT.exists(),
    reason="hwpx-core skill scripts not found — set HWPX_CORE_SKILL_DIR to enable smoke tests",
)
def test_real_build_smoke():
    """End-to-end smoke: build a minimal .hwpx from the 'base' template."""
    from services.hwpx_runner import _validate_hwpx_output, build

    if not os.environ.get("KIMBISEO_RUN_SMOKE"):
        pytest.skip("Set KIMBISEO_RUN_SMOKE=1 to run real-CLI smoke tests")

    with tempfile.TemporaryDirectory() as tmp:
        section = Path(tmp) / "section.xml"
        section.write_text("<sec><p>test</p></sec>", encoding="utf-8")
        output = Path(tmp) / "smoke.hwpx"

        result = build(template="base", section_xml_path=section, output_path=output)

        assert result == output
        assert output.exists()
        _validate_hwpx_output(output)


@pytest.mark.skipif(
    not _BUILD_SCRIPT.exists(),
    reason="hwpx-core skill scripts not found",
)
def test_real_validate_smoke():
    """Smoke: build then validate a real .hwpx file."""
    from services.hwpx_runner import _validate_hwpx_output, build, validate

    if not os.environ.get("KIMBISEO_RUN_SMOKE"):
        pytest.skip("Set KIMBISEO_RUN_SMOKE=1 to run real-CLI smoke tests")

    with tempfile.TemporaryDirectory() as tmp:
        section = Path(tmp) / "section.xml"
        section.write_text("<sec><p>validate smoke</p></sec>", encoding="utf-8")
        output = Path(tmp) / "smoke_validate.hwpx"

        build(template="base", section_xml_path=section, output_path=output)
        # validate() is already called inside build(); calling again should be idempotent
        validate(output)


@pytest.mark.skipif(
    not _BUILD_SCRIPT.exists(),
    reason="hwpx-core skill scripts not found",
)
def test_real_text_extract_smoke():
    """Smoke: build a real .hwpx and extract its text."""
    from services.hwpx_runner import build, text_extract

    if not os.environ.get("KIMBISEO_RUN_SMOKE"):
        pytest.skip("Set KIMBISEO_RUN_SMOKE=1 to run real-CLI smoke tests")

    with tempfile.TemporaryDirectory() as tmp:
        section = Path(tmp) / "section.xml"
        section.write_text("<sec><p>hello smoke world</p></sec>", encoding="utf-8")
        output = Path(tmp) / "smoke_extract.hwpx"

        build(template="base", section_xml_path=section, output_path=output)
        text = text_extract(output)
        assert isinstance(text, str)
