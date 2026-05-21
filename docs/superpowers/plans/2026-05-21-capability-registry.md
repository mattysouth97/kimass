# Capability Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace kimbiseo's import-frozen `SYSTEM_PROMPT_KR` / `NOTION_TOOLS` assembly with a runtime Capability Registry, so each functional area has one home and the 3-mode env mutex collapses into one knob — with zero change to bot behavior.

**Architecture:** A `Capability` is a frozen dataclass bundling a prompt section, tool schemas, and a per-request `dispatch_factory`. Each capability lives in one module under `prompts/capabilities/`. A registry composes the system prompt, tool list, and dispatch map from the enabled capabilities. Migration is strangler-fig: capabilities move one at a time under golden-fixture characterization tests that prove the assembled output is byte-identical to today, then the legacy assembly is deleted.

**Tech Stack:** Python 3.11, `anthropic` SDK, pytest. Windows host — always invoke `.venv/Scripts/python.exe`.

---

## Spec

This plan implements [docs/superpowers/specs/2026-05-21-capability-registry-design.md](../specs/2026-05-21-capability-registry-design.md). Read it before starting.

## Conventions for this plan

- All test commands use `.venv/Scripts/python.exe -m pytest` (Windows; see [CLAUDE.md](../../../CLAUDE.md)).
- The full suite is run two ways: with `$env:KIMBISEO_ENABLE_RFP_MODE=1` and with no mode env var. Both must pass.
- New capability/registry tests construct a `Config` object **explicitly** — they do NOT depend on env vars, so they need no `pytest.mark.skipif` gate (unlike the legacy RFP-gated tests).
- "Move verbatim" means copy the exact source lines cited; do not retype Korean strings.
- Commit after every task.

## Scope notes (read once)

- **Tool order is behavior-neutral.** Legacy `NOTION_TOOLS` interleaves capabilities (`tools.py:504-509`); the model selects tools by description, not position. Therefore `build_tools` characterization asserts **name→schema dict equality**, not list order. The system *prompt* stays byte-identical (order pinned by `_SECTION_LAYOUT`) because prompt text order is cheap to preserve.
- **`config.py` scope.** This plan centralizes the config the registry needs to compose capabilities (`proposal_mode`, `kms_primary`) and moves the startup secret validation into `Config.load()`. Path/ID env vars read *inside* service modules (`propose_pipeline` deck paths, `thread_state` DB path) are NOT swept here — touching service internals is out of scope per spec §5. The deploy-knob win delivered here: the 3-mode mutex → one `KIMBISEO_PROPOSAL_MODE` knob, both `RuntimeError` guards deleted.
- **`figma` capability.** `services/agent.py:561-565` wires five `figma_*` dispatch handlers, but `prompts/tools.py` declares **no** figma schemas — figma is dispatchable but invisible to the model. The `figma` capability therefore migrates the five handlers with `tools=[]`. No behavior changes.

## File Structure

**Created:**

| File | Responsibility |
|---|---|
| `config.py` | `Config` frozen dataclass + `load()` + module singleton `CONFIG`; validates the 4 secrets at load. |
| `prompts/capabilities/__init__.py` | Empty package marker. |
| `prompts/capabilities/base.py` | `Capability` frozen dataclass. Separate from `registry.py` to break the registry↔capability import cycle. |
| `prompts/capabilities/frame.py` | Always-on frame text: `HEADER`, `SLACK_FORMATTING`, `BLOCK_KIT`, `FOOTER`. |
| `prompts/capabilities/registry.py` | `ALL_CAPABILITIES`, `active_capabilities`, `build_system_prompt`, `build_tools`, `build_dispatch`, `validate_registry`, `_SECTION_LAYOUT`. |
| `prompts/capabilities/core.py` | `ask_user_question` schema + `ASK_USER_TOOL` constant. No prompt section, no handler. |
| `prompts/capabilities/notion.py` | `_NOTION_SECTION` + 7 notion tools + dispatch. |
| `prompts/capabilities/g2b.py` | `_G2B_SECTION` + `g2b_search_bids` + dispatch. |
| `prompts/capabilities/research.py` | `_KMS_RULES_SECTION` (kms_primary branch) + `web_search`/`web_fetch`/`deep_research`/`kms_*` + dispatch. |
| `prompts/capabilities/proposal.py` | `_RFP_SECTION`/`_RFP_WRITER_SECTION` + methodology + 5 RFP tools + intake-cache dispatch. |
| `prompts/capabilities/figma.py` | 5 `figma_*` handlers, `tools=[]`. |
| `scripts/capture_legacy_golden.py` | One-shot script: dumps legacy prompt/tools to golden fixtures. |
| `tests/fixtures/legacy/` | Committed golden snapshots. |
| `tests/test_config.py`, `tests/prompts/capabilities/test_*.py` | Tests. |

**Modified:**

| File | Change |
|---|---|
| `services/agent.py` | `run()` sources prompt/tools/dispatch from the registry; `_select_model(config)`; `_build_dispatch`/`_raising_stub` deleted; capability-specific imports removed. |
| `prompts/system_kr.py` | Section constants + assembly + mutex deleted (Task 14). |
| `prompts/tools.py` | Schema lists + assembly + mutex deleted (Task 14). |
| `app.py` | Secret check replaced by `from config import CONFIG`. |
| `fly.toml`, `CLAUDE.md` | `KIMBISEO_PROPOSAL_MODE` knob; doc updates. |

---

## Task 1: `Capability` dataclass

**Files:**
- Create: `prompts/capabilities/__init__.py`
- Create: `prompts/capabilities/base.py`
- Test: `tests/prompts/capabilities/test_base.py`

- [ ] **Step 1: Create the package marker**

Create `prompts/capabilities/__init__.py` as an empty file (one newline).

- [ ] **Step 2: Write the failing test**

Create `tests/prompts/capabilities/test_base.py`:

```python
"""Tests for the Capability dataclass."""
from __future__ import annotations

from prompts.capabilities.base import Capability


def test_capability_is_frozen_and_holds_all_fields():
    cap = Capability(
        name="demo",
        prompt_section="## Demo",
        tools=[{"name": "demo_tool"}],
        dispatch_factory=lambda ctx: {"demo_tool": lambda inp: None},
    )
    assert cap.name == "demo"
    assert cap.prompt_section == "## Demo"
    assert cap.tools == [{"name": "demo_tool"}]
    assert callable(cap.dispatch_factory)
    # frozen → assignment raises
    import dataclasses
    import pytest
    with pytest.raises(dataclasses.FrozenInstanceError):
        cap.name = "other"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_base.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.base`.

- [ ] **Step 4: Write `base.py`**

Create `prompts/capabilities/base.py`:

```python
"""The Capability unit — one self-describing functional area of the agent.

A Capability bundles everything one area (notion, g2b, research, proposal …)
contributes to the agent: a system-prompt section, the Anthropic tool schemas
it exposes, and a factory that builds its dispatch handlers for a given run.

`dispatch_factory` is a factory rather than a bound handler map because tool
handlers close over per-request context (channel_id, slack_client, thread_ts).

This dataclass lives in its own module — not registry.py — so capability
modules can import it without importing registry.py (which imports them).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from services.run_context import RunContext


@dataclass(frozen=True)
class Capability:
    name: str
    prompt_section: str
    tools: list[dict]
    dispatch_factory: Callable[[RunContext], dict[str, Callable]]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_base.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/__init__.py prompts/capabilities/base.py tests/prompts/capabilities/test_base.py
git commit -m "feat(capabilities): add Capability dataclass"
```

---

## Task 2: `config.py` — single config object

**Files:**
- Create: `config.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_config.py`:

```python
"""Tests for config.Config — the single behavior-config object."""
from __future__ import annotations

import pytest

from config import Config, PROPOSAL_MODES


def test_defaults_are_off_and_web_first():
    cfg = Config()
    assert cfg.proposal_mode == "off"
    assert cfg.kms_primary is False


def test_proposal_modes_constant():
    assert PROPOSAL_MODES == ("off", "autonomous", "interactive")


def test_load_reads_new_proposal_mode_var(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
    monkeypatch.setenv("SLACK_APP_TOKEN", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("NOTION_API_KEY", "x")
    monkeypatch.setenv("KIMBISEO_PROPOSAL_MODE", "interactive")
    assert Config.load().proposal_mode == "interactive"


def test_load_maps_legacy_rfp_flags(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("KIMBISEO_PROPOSAL_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    assert Config.load().proposal_mode == "autonomous"


def test_load_rejects_both_legacy_flags(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("KIMBISEO_PROPOSAL_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    with pytest.raises(ValueError, match="proposal mode"):
        Config.load()


def test_load_fails_fast_on_missing_secret(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(SystemExit, match="NOTION_API_KEY|SLACK_BOT_TOKEN"):
        Config.load()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: config`.

- [ ] **Step 3: Write `config.py`**

Create `config.py` at the repo root:

```python
"""Single behavior-config object for kimbiseo.

`Config` carries the configuration the capability registry needs to decide
which capabilities are active and how they render. It is loaded once at import
as the module singleton `CONFIG`.

Secrets (Slack/Anthropic/Notion tokens) stay env-only and are validated here so
startup fails fast — `app.py` triggers this by importing `config` after
`load_dotenv()`.

Service-internal env vars (proposal deck paths, thread-state DB path) are read
where they are used and are intentionally NOT centralized here — see the
capability-registry design spec §5.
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
except SystemExit:
    if "pytest" in sys.modules:
        CONFIG = Config()
    else:
        raise
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/test_config.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add config.py tests/test_config.py
git commit -m "feat(config): single Config object with proposal_mode + secret fail-fast"
```

---

## Task 3: Capture legacy golden fixtures

The migration's safety net. We snapshot the legacy `SYSTEM_PROMPT_KR`, `NOTION_TOOLS`, and each `_*_SECTION` constant **before** moving anything, so every later test compares against a frozen baseline that survives the deletion of the legacy code.

**Files:**
- Create: `scripts/capture_legacy_golden.py`
- Create: `tests/fixtures/legacy/` (committed snapshot files)
- Test: `tests/prompts/capabilities/test_golden_fixtures.py`

- [ ] **Step 1: Write the capture script**

Create `scripts/capture_legacy_golden.py`:

```python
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
```

- [ ] **Step 2: Run the capture script three times**

```powershell
.venv/Scripts/python.exe scripts/capture_legacy_golden.py off
$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe scripts/capture_legacy_golden.py autonomous; $env:KIMBISEO_ENABLE_RFP_MODE=$null
$env:KIMBISEO_ENABLE_RFP_WRITER_MODE=1; .venv/Scripts/python.exe scripts/capture_legacy_golden.py interactive; $env:KIMBISEO_ENABLE_RFP_WRITER_MODE=$null
```

Expected: `tests/fixtures/legacy/` now holds `system_prompt_{off,autonomous,interactive}.txt`, `tools_{off,autonomous,interactive}.json`, `section_*.txt` (8 files).

- [ ] **Step 3: Write a fixtures-present test**

Create `tests/prompts/capabilities/test_golden_fixtures.py`:

```python
"""Guards that the legacy golden fixtures exist and are non-empty.

If this fails, re-run scripts/capture_legacy_golden.py (see its docstring).
"""
from __future__ import annotations

from pathlib import Path

import pytest

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"

_EXPECTED = [
    "system_prompt_off.txt", "system_prompt_autonomous.txt",
    "system_prompt_interactive.txt",
    "tools_off.json", "tools_autonomous.json", "tools_interactive.json",
    "section_header.txt", "section_slack_formatting.txt",
    "section_block_kit.txt", "section_footer.txt",
    "section_notion.txt", "section_g2b.txt", "section_kms_rules.txt",
    "section_kms_rules_primary.txt",
]


@pytest.mark.parametrize("name", _EXPECTED)
def test_golden_fixture_exists_and_non_empty(name):
    path = _DIR / name
    assert path.exists(), f"missing golden fixture {name}"
    assert path.read_text(encoding="utf-8").strip(), f"empty golden fixture {name}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_golden_fixtures.py -v`
Expected: PASS (14 tests).

- [ ] **Step 5: Commit**

```bash
git add scripts/capture_legacy_golden.py tests/fixtures/legacy tests/prompts/capabilities/test_golden_fixtures.py
git commit -m "test(capabilities): capture legacy prompt/tool golden fixtures"
```

---

## Task 4: `frame.py` — always-on frame sections

**Files:**
- Create: `prompts/capabilities/frame.py`
- Test: `tests/prompts/capabilities/test_frame.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_frame.py`:

```python
"""frame.py must reproduce the legacy frame constants byte-for-byte."""
from __future__ import annotations

from pathlib import Path

from prompts.capabilities import frame

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def _golden(name: str) -> str:
    return (_DIR / f"section_{name}.txt").read_text(encoding="utf-8")


def test_header_matches_legacy():
    assert frame.HEADER == _golden("header")


def test_slack_formatting_matches_legacy():
    assert frame.SLACK_FORMATTING == _golden("slack_formatting")


def test_block_kit_matches_legacy():
    assert frame.BLOCK_KIT == _golden("block_kit")


def test_footer_matches_legacy():
    assert frame.FOOTER == _golden("footer")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_frame.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.frame`.

- [ ] **Step 3: Write `frame.py`**

Create `prompts/capabilities/frame.py`. Copy the four string constants **verbatim** from `prompts/system_kr.py`, renaming them:
- `HEADER` ← `_HEADER` (`system_kr.py:15-43`)
- `SLACK_FORMATTING` ← `_SLACK_FORMATTING_SECTION` (`system_kr.py:355-402`)
- `BLOCK_KIT` ← `_BLOCK_KIT_DECISION_SECTION` (`system_kr.py:462-471`)
- `FOOTER` ← `_FOOTER` (`system_kr.py:404-432`)

```python
"""Always-on system-prompt frame — present regardless of which capabilities
are enabled. Capability sections slot between these via registry._SECTION_LAYOUT.

The string bodies are copied verbatim from the legacy prompts/system_kr.py
constants; the test in test_frame.py asserts byte-equality against the golden
fixtures. Do not edit the text — this is a move, not a rewrite.
"""
from __future__ import annotations

HEADER = """...verbatim _HEADER body from system_kr.py:15-43..."""

SLACK_FORMATTING = """...verbatim _SLACK_FORMATTING_SECTION body..."""

BLOCK_KIT = """...verbatim _BLOCK_KIT_DECISION_SECTION body..."""

FOOTER = """...verbatim _FOOTER body..."""
```

Note: `system_kr.py` keeps its own copies until Task 14 — two copies coexist during migration (strangler-fig). Do not delete anything from `system_kr.py` in this task.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_frame.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add prompts/capabilities/frame.py tests/prompts/capabilities/test_frame.py
git commit -m "feat(capabilities): add frame.py with always-on prompt sections"
```

---

## Task 5: `registry.py` — composers over an empty registry

**Files:**
- Modify: `prompts/capabilities/base.py` (add the `ASK_USER_TOOL` constant)
- Create: `prompts/capabilities/registry.py`
- Test: `tests/prompts/capabilities/test_registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_registry.py`:

```python
"""Tests for the registry composers, exercised with hand-built capabilities."""
from __future__ import annotations

import pytest

from prompts.capabilities import frame, registry
from prompts.capabilities.base import Capability
from services.run_budget import RunBudget
from services.run_context import RunContext


def _ctx() -> RunContext:
    return RunContext(thread_ts="t", channel_id=None, slack_client=None,
                      budget=RunBudget())


def _cap(name, section="", tools=None, handlers=None) -> Capability:
    tools = tools or []
    handlers = handlers or {}
    return Capability(name=name, prompt_section=section, tools=tools,
                       dispatch_factory=lambda ctx: dict(handlers))


def test_build_system_prompt_orders_by_section_layout():
    caps = [
        _cap("notion", "NOTION-SEC"),
        _cap("research", "RESEARCH-SEC"),
        _cap("g2b", "G2B-SEC"),
    ]
    out = registry.build_system_prompt(caps)
    # frame header first, footer last; research before block_kit; notion/g2b after
    assert out.startswith(frame.HEADER)
    assert out.endswith(frame.FOOTER)
    assert out.index("RESEARCH-SEC") < out.index(frame.BLOCK_KIT)
    assert out.index(frame.BLOCK_KIT) < out.index("NOTION-SEC") < out.index("G2B-SEC")
    assert "\n\n" in out


def test_build_system_prompt_skips_absent_and_empty_sections():
    out = registry.build_system_prompt([_cap("core", "")])  # core has no section
    assert out == frame.HEADER + "\n\n" + frame.SLACK_FORMATTING + "\n\n" \
        + frame.BLOCK_KIT + "\n\n" + frame.FOOTER


def test_build_tools_concatenates():
    caps = [_cap("a", tools=[{"name": "t1"}]), _cap("b", tools=[{"name": "t2"}])]
    assert registry.build_tools(caps) == [{"name": "t1"}, {"name": "t2"}]


def test_build_dispatch_merges_factories():
    caps = [
        _cap("a", handlers={"t1": lambda inp: "A"}),
        _cap("b", handlers={"t2": lambda inp: "B"}),
    ]
    d = registry.build_dispatch(caps, _ctx())
    assert set(d) == {"t1", "t2"}
    assert d["t1"](None) == "A"


def test_validate_registry_raises_on_tool_without_handler():
    caps = [_cap("bad", tools=[{"name": "orphan_tool"}], handlers={})]
    with pytest.raises(RuntimeError, match="orphan_tool"):
        registry.validate_registry(caps)


def test_validate_registry_exempts_ask_user_tool():
    from prompts.capabilities.base import ASK_USER_TOOL
    caps = [_cap("core", tools=[{"name": ASK_USER_TOOL}], handlers={})]
    registry.validate_registry(caps)  # must not raise


def test_active_capabilities_drops_none():
    # ALL_CAPABILITIES is wired in later tasks; with the real registry an
    # off-config still yields a non-empty list (core/notion/g2b/research).
    from config import Config
    caps = registry.active_capabilities(Config())
    assert all(c is not None for c in caps)
```

Note: all 7 tests pass in this task — no `xfail` marks are needed. `ASK_USER_TOOL` lives in `base.py` (added in Step 3a below), so `validate_registry` and its tests have zero dependency on `core`. `test_active_capabilities_drops_none` passes because `active_capabilities` over the empty `ALL_CAPABILITIES` returns `[]` and `all(... for c in [])` is vacuously true.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_registry.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.registry`.

- [ ] **Step 3a: Add `ASK_USER_TOOL` to `base.py`**

`validate_registry` must exempt the short-circuited `ask_user_question` tool from the every-tool-needs-a-handler check. Its name constant lives in `base.py` — the no-cycle shared-primitives module — so both `registry.py` and the later `core.py` can import it without a circular import. Add to `prompts/capabilities/base.py`, after the imports and before the `Capability` dataclass:

```python
# The one tool the agent loop short-circuits (pauses to ask the user) instead
# of dispatching. registry.validate_registry exempts it from the
# every-tool-needs-a-handler check; core.py re-exports it.
ASK_USER_TOOL = "ask_user_question"
```

- [ ] **Step 3b: Write `registry.py`**

Create `prompts/capabilities/registry.py`:

```python
"""The Capability Registry — composes the agent's system prompt, tool list,
and dispatch map from the set of active capabilities.

build_system_prompt / build_tools are pure functions of config and are meant
to be computed once at startup. build_dispatch is per-request because handlers
close over RunContext.
"""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities import frame
from prompts.capabilities.base import Capability
from services.run_budget import RunBudget
from services.run_context import RunContext

# Explicit prompt layout. Upper-case keys resolve to frame.<KEY>; lower-case
# keys resolve to the prompt_section of the capability with that name (skipped
# if the capability is absent or its section is empty). This sequence
# reproduces the legacy prompts/system_kr.py assembly order exactly.
_SECTION_LAYOUT: tuple[str, ...] = (
    "HEADER",
    "SLACK_FORMATTING",
    "research",
    "BLOCK_KIT",
    "notion",
    "g2b",
    "proposal",
    "FOOTER",
)

# Ordered capability entry points. Wired incrementally across Tasks 6-11.
ALL_CAPABILITIES: list[Callable[[Config], Capability | None]] = []


def active_capabilities(config: Config) -> list[Capability]:
    """Every capability that is enabled for this config (None entries dropped)."""
    out: list[Capability] = []
    for get_capability in ALL_CAPABILITIES:
        cap = get_capability(config)
        if cap is not None:
            out.append(cap)
    return out


def build_system_prompt(caps: list[Capability]) -> str:
    """Assemble the system prompt: frame + capability sections, in layout order."""
    by_name = {c.name: c.prompt_section for c in caps}
    parts: list[str] = []
    for key in _SECTION_LAYOUT:
        if key.isupper():
            parts.append(getattr(frame, key))
        else:
            section = by_name.get(key, "")
            if section:
                parts.append(section)
    return "\n\n".join(parts)


def build_tools(caps: list[Capability]) -> list[dict]:
    """Concatenate every active capability's tool schemas."""
    return [tool for cap in caps for tool in cap.tools]


def build_dispatch(caps: list[Capability], ctx: RunContext) -> dict[str, Callable]:
    """Merge every active capability's dispatch handlers for this run."""
    dispatch: dict[str, Callable] = {}
    for cap in caps:
        dispatch.update(cap.dispatch_factory(ctx))
    return dispatch


def validate_registry(caps: list[Capability]) -> None:
    """Startup self-check: every declared tool must have a dispatch handler.

    ask_user_question is exempt — the agent loop short-circuits it before
    dispatch, so it intentionally has no handler.
    """
    from prompts.capabilities.base import ASK_USER_TOOL

    probe_ctx = RunContext(thread_ts="_validate_", channel_id=None,
                           slack_client=None, budget=RunBudget())
    handlers = set(build_dispatch(caps, probe_ctx))
    declared = {t["name"] for cap in caps for t in cap.tools} - {ASK_USER_TOOL}
    missing = declared - handlers
    if missing:
        raise RuntimeError(
            f"capabilities declare tools with no dispatch handler: {sorted(missing)}"
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_registry.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add prompts/capabilities/registry.py tests/prompts/capabilities/test_registry.py
git commit -m "feat(capabilities): add registry composers over an empty registry"
```

---

## Task 6: `core` capability

**Files:**
- Create: `prompts/capabilities/core.py`
- Test: `tests/prompts/capabilities/test_core.py`
- Modify: `prompts/capabilities/registry.py` (append `core` to `ALL_CAPABILITIES`)

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_core.py`:

```python
"""core capability — the always-on ask_user_question tool."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import core

_TOOLS = Path(__file__).resolve().parents[2] / "fixtures" / "legacy" / "tools_off.json"


def test_core_declares_ask_user_question_with_legacy_schema():
    cap = core.get_capability(Config())
    assert cap is not None
    names = [t["name"] for t in cap.tools]
    assert names == [core.ASK_USER_TOOL] == ["ask_user_question"]
    legacy = {t["name"]: t for t in json.loads(_TOOLS.read_text(encoding="utf-8"))}
    assert cap.tools[0] == legacy["ask_user_question"]


def test_core_has_no_prompt_section_and_no_handlers():
    cap = core.get_capability(Config())
    assert cap.prompt_section == ""
    assert cap.dispatch_factory(None) == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_core.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.core`.

- [ ] **Step 3: Write `core.py`**

Create `prompts/capabilities/core.py`. Copy the `ask_user_question` schema **verbatim** from `prompts/tools.py:207-243` (the dict inside `_LEGACY_TOOLS`).

```python
"""core capability — always on.

Owns the ask_user_question tool. The agent loop short-circuits this tool
before dispatch (it pauses the loop to ask the user), so it has no handler.
The prompt rules for asking questions live in frame.HEADER, so core
contributes no prompt section of its own.
"""
from __future__ import annotations

from config import Config
from prompts.capabilities.base import ASK_USER_TOOL, Capability
from services.run_context import RunContext

# ASK_USER_TOOL is re-exported from base (its single source of truth) so that
# `core.ASK_USER_TOOL` resolves for callers such as agent.py.

_ASK_USER_QUESTION_TOOL = {
    "name": "ask_user_question",
    # ...verbatim schema body from prompts/tools.py:207-243...
}


def _build_dispatch(ctx: RunContext) -> dict:
    return {}


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="core",
        prompt_section="",
        tools=[_ASK_USER_QUESTION_TOOL],
        dispatch_factory=_build_dispatch,
    )
```

- [ ] **Step 4: Wire `core` into the registry**

In `prompts/capabilities/registry.py`, add the import and append to `ALL_CAPABILITIES`:

```python
from prompts.capabilities import core

ALL_CAPABILITIES: list[Callable[[Config], Capability | None]] = [
    core.get_capability,
]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_core.py tests/prompts/capabilities/test_registry.py -v`
Expected: PASS (all — 2 core + 9 registry).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/core.py prompts/capabilities/registry.py tests/prompts/capabilities/test_core.py tests/prompts/capabilities/test_registry.py
git commit -m "feat(capabilities): add core capability (ask_user_question)"
```

---

## Task 7: `notion` capability

**Files:**
- Create: `prompts/capabilities/notion.py`
- Test: `tests/prompts/capabilities/test_notion_capability.py`
- Modify: `prompts/capabilities/registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_notion_capability.py`:

```python
"""notion capability — section + 7 tools + dispatch handlers."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import notion as notion_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def _ctx():
    return RunContext(thread_ts="t", channel_id="C1", slack_client=object(),
                      budget=RunBudget())


def test_notion_section_matches_legacy_golden():
    cap = notion_cap.get_capability(Config())
    assert cap.prompt_section == (_DIR / "section_notion.txt").read_text(encoding="utf-8")


def test_notion_declares_seven_tools_with_legacy_schemas():
    cap = notion_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    expected = [
        "notion_search", "notion_read_page", "notion_create_page",
        "notion_append_blocks", "notion_query_database",
        "notion_update_page_properties", "notion_query_projects",
    ]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_notion_dispatch_has_a_handler_per_tool():
    cap = notion_cap.get_capability(Config())
    dispatch = cap.dispatch_factory(_ctx())
    assert set(dispatch) == {t["name"] for t in cap.tools}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_notion_capability.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.notion`.

- [ ] **Step 3: Write `notion.py`**

Create `prompts/capabilities/notion.py`. Move verbatim:
- `_NOTION_SECTION` body from `prompts/system_kr.py:45-63`.
- The six schemas `notion_search`, `notion_read_page`, `notion_create_page`, `notion_append_blocks`, `notion_query_database`, `notion_update_page_properties` from `prompts/tools.py:_LEGACY_TOOLS` (lines 18-99 and 124-159).
- The `notion_query_projects` schema from `prompts/tools.py:479-502`.

Dispatch handlers are the seven `notion_*` lambdas from `services/agent.py:551-558`.

```python
"""notion capability — Notion CRUD + project-KB query."""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import notion
from services import projects as _projects_mod
from services.run_context import RunContext

_NOTION_SECTION = """...verbatim _NOTION_SECTION body from system_kr.py:45-63..."""

_NOTION_TOOLS = [
    {"name": "notion_search", ...},               # tools.py:18-38
    {"name": "notion_read_page", ...},             # tools.py:39-54
    {"name": "notion_create_page", ...},           # tools.py:55-79
    {"name": "notion_append_blocks", ...},         # tools.py:80-99
    {"name": "notion_query_database", ...},        # tools.py:124-140
    {"name": "notion_update_page_properties", ...},# tools.py:141-159
    {"name": "notion_query_projects", ...},        # tools.py:479-502
]


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {
        "notion_search":                 lambda inp: notion.search(**inp),
        "notion_read_page":              lambda inp: notion.read_page(**inp),
        "notion_create_page":            lambda inp: notion.create_page(**inp),
        "notion_append_blocks":          lambda inp: notion.append_blocks(**inp),
        "notion_query_database":         lambda inp: notion.query_database(**inp),
        "notion_update_page_properties": lambda inp: notion.update_page_properties(**inp),
        "notion_query_projects":         lambda inp: _projects_mod.query_projects(**inp),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="notion",
        prompt_section=_NOTION_SECTION,
        tools=_NOTION_TOOLS,
        dispatch_factory=_build_dispatch,
    )
```

- [ ] **Step 4: Wire into the registry**

In `registry.py`, add `from prompts.capabilities import notion` and append `notion.get_capability` to `ALL_CAPABILITIES` (after `core`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_notion_capability.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/notion.py prompts/capabilities/registry.py tests/prompts/capabilities/test_notion_capability.py
git commit -m "feat(capabilities): add notion capability"
```

---

## Task 8: `g2b` capability

**Files:**
- Create: `prompts/capabilities/g2b.py`
- Test: `tests/prompts/capabilities/test_g2b_capability.py`
- Modify: `prompts/capabilities/registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_g2b_capability.py`:

```python
"""g2b capability — section + g2b_search_bids tool + dispatch."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import g2b as g2b_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_g2b_section_matches_legacy_golden():
    cap = g2b_cap.get_capability(Config())
    assert cap.prompt_section == (_DIR / "section_g2b.txt").read_text(encoding="utf-8")


def test_g2b_declares_search_bids_with_legacy_schema():
    cap = g2b_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    assert [t["name"] for t in cap.tools] == ["g2b_search_bids"]
    assert cap.tools[0] == legacy["g2b_search_bids"]


def test_g2b_dispatch_has_handler():
    cap = g2b_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {"g2b_search_bids"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_g2b_capability.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.g2b`.

- [ ] **Step 3: Write `g2b.py`**

Create `prompts/capabilities/g2b.py`. Move `_G2B_SECTION` verbatim from `system_kr.py:65-91` and the `g2b_search_bids` schema verbatim from `tools.py:100-123`.

```python
"""g2b capability — 나라장터 입찰공고 search."""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import g2b
from services.run_context import RunContext

_G2B_SECTION = """...verbatim _G2B_SECTION body from system_kr.py:65-91..."""

_G2B_TOOLS = [
    {"name": "g2b_search_bids", ...},  # verbatim from tools.py:100-123
]


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {"g2b_search_bids": lambda inp: g2b.search_bids(**inp)}


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="g2b",
        prompt_section=_G2B_SECTION,
        tools=_G2B_TOOLS,
        dispatch_factory=_build_dispatch,
    )
```

- [ ] **Step 4: Wire into the registry**

In `registry.py`, add `from prompts.capabilities import g2b` and append `g2b.get_capability` to `ALL_CAPABILITIES` (after `notion`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_g2b_capability.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/g2b.py prompts/capabilities/registry.py tests/prompts/capabilities/test_g2b_capability.py
git commit -m "feat(capabilities): add g2b capability"
```

---

## Task 9: `research` capability

The `_KMS_RULES_SECTION` text differs by `config.kms_primary` (`system_kr.py:434-460` builds it from a conditional). The capability reproduces both branches.

**Files:**
- Create: `prompts/capabilities/research.py`
- Test: `tests/prompts/capabilities/test_research_capability.py`
- Modify: `prompts/capabilities/registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_research_capability.py`:

```python
"""research capability — web + KMS + deep_research; kms_primary branch."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import research as research_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_research_section_web_first_matches_legacy():
    cap = research_cap.get_capability(Config(kms_primary=False))
    assert cap.prompt_section == (_DIR / "section_kms_rules.txt").read_text(encoding="utf-8")


def test_research_section_kms_primary_matches_legacy():
    cap = research_cap.get_capability(Config(kms_primary=True))
    assert cap.prompt_section == (_DIR / "section_kms_rules_primary.txt").read_text(encoding="utf-8")


def test_research_declares_seven_tools_with_legacy_schemas():
    cap = research_cap.get_capability(Config())
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_off.json").read_text(encoding="utf-8"))}
    expected = ["web_search", "web_fetch", "deep_research",
                "kms_record_slack_thread", "kms_record_research_session",
                "kms_query", "kms_find_page"]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_research_dispatch_has_a_handler_per_tool():
    cap = research_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id="C", slack_client=object(), budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {t["name"] for t in cap.tools}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_research_capability.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.research`.

- [ ] **Step 3: Write `research.py`**

Create `prompts/capabilities/research.py`. The `_KMS_RULES_SECTION` is built by a conditional on `kms_primary` — port `system_kr.py:434-460` into a function. Move the `web_search`/`web_fetch` schemas verbatim from `tools.py:160-206`, and the `deep_research`/`kms_*` schemas from `tools.py:368-465`. Dispatch handlers: `web_search`/`web_fetch` from `agent.py:559-560`; `deep_research`/`kms_*` plus the `_post_progress` and `_now_dt` closures from `agent.py:668-722`.

```python
"""research capability — web search/fetch, deep research, and KMS tools."""
from __future__ import annotations

import datetime as _dt
import logging
from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import web_search, web_fetch
from services import deep_research as _dr_mod
from services import notion_kb as _notion_kb_mod
from services import response_blocks as _rb_mod
from services.run_context import RunContext

_log = logging.getLogger("kimbiseo.capabilities.research")

# Verbatim from system_kr.py:438-444 — the two kms_primary branches.
_KMS_RULES_PRIMARY = """...verbatim primary-branch text..."""
_KMS_RULES_WEB_FIRST = """...verbatim web-first-branch text..."""
# Verbatim header + tier rules from system_kr.py:434-437 and :445-460.
_KMS_RULES_HEAD = """...verbatim head..."""
_KMS_RULES_TAIL = """...verbatim tier-rules tail..."""


def _kms_rules_section(kms_primary: bool) -> str:
    branch = _KMS_RULES_PRIMARY if kms_primary else _KMS_RULES_WEB_FIRST
    return _KMS_RULES_HEAD + branch + _KMS_RULES_TAIL


_RESEARCH_TOOLS = [
    {"name": "web_search", ...},                    # tools.py:160-185
    {"name": "web_fetch", ...},                     # tools.py:186-206
    {"name": "deep_research", ...},                 # tools.py:368-393
    {"name": "kms_record_slack_thread", ...},       # tools.py:394-414
    {"name": "kms_record_research_session", ...},   # tools.py:415-433
    {"name": "kms_query", ...},                     # tools.py:434-450
    {"name": "kms_find_page", ...},                 # tools.py:451-464
]


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    channel_id = ctx.channel_id
    thread_ts = ctx.thread_ts
    slack_client = ctx.slack_client
    user_id = ctx.user_id

    def _post_progress(progress) -> None:
        # verbatim body from agent.py:669-684
        ...

    return {
        "web_search": lambda inp: web_search.web_search(**inp),
        "web_fetch":  lambda inp: web_fetch.fetch(**inp),
        "deep_research": lambda inp: _dr_mod.deep_research(
            query=inp["query"],
            ctx={"user_id": user_id, "channel_id": channel_id, "thread_ts": thread_ts},
            progress_callback=_post_progress,
            tier=inp.get("tier", "deep"),
        ),
        "kms_record_slack_thread": lambda inp: _notion_kb_mod.kms_record_slack_thread(
            name=inp["name"], original_link=inp["original_link"],
            participants=inp.get("participants", []),
            date=inp.get("date") or _dt.datetime.now(),
            body_blocks=inp.get("body_blocks", []), triggered_by=user_id,
        ),
        "kms_record_research_session": lambda inp: _notion_kb_mod.kms_record_research_session(
            name=inp["name"], query=inp["query"], tier=inp.get("tier", "normal"),
            inputs=inp.get("inputs", ["Web"]), triggered_by=user_id,
            sources=inp.get("sources", []), raw_notes_md=inp.get("raw_notes_md", ""),
            original_link=inp.get("original_link", ""),
        ),
        "kms_query": lambda inp: _notion_kb_mod.kms_query(
            inp["filter_text"], inp.get("limit", 5)),
        "kms_find_page": lambda inp: _notion_kb_mod.kms_find_page(inp["name_query"]),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="research",
        prompt_section=_kms_rules_section(config.kms_primary),
        tools=_RESEARCH_TOOLS,
        dispatch_factory=_build_dispatch,
    )
```

Note: when copying `_KMS_RULES_*` fragments, verify the concatenation `_KMS_RULES_HEAD + branch + _KMS_RULES_TAIL` reproduces the golden byte-for-byte — the test in Step 1 enforces this. Adjust the split points if the test fails.

- [ ] **Step 4: Wire into the registry**

In `registry.py`, add `from prompts.capabilities import research` and append `research.get_capability` to `ALL_CAPABILITIES` (after `g2b`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_research_capability.py -v`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/research.py prompts/capabilities/registry.py tests/prompts/capabilities/test_research_capability.py
git commit -m "feat(capabilities): add research capability (web + KMS + deep_research)"
```

---

## Task 10: `proposal` capability

The most complex capability: mode-dependent prompt section, the methodology bridge, the 5 RFP tools, and the intake-cache dispatch logic (`_intake_cache_path`, `_dispatch_extract_rfp`, `_dispatch_compose_hwpx_draft`, channel-aware uploads).

**Files:**
- Create: `prompts/capabilities/proposal.py`
- Test: `tests/prompts/capabilities/test_proposal_capability.py`
- Modify: `prompts/capabilities/registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_proposal_capability.py`:

```python
"""proposal capability — mode-gated section + 5 RFP tools + intake-cache dispatch."""
from __future__ import annotations

import json
from pathlib import Path

from config import Config
from prompts.capabilities import proposal as proposal_cap
from services.run_budget import RunBudget
from services.run_context import RunContext

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"


def test_proposal_off_returns_none():
    assert proposal_cap.get_capability(Config(proposal_mode="off")) is None


def test_proposal_autonomous_section_appears_in_legacy_prompt():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    assert cap is not None
    golden = (_DIR / "system_prompt_autonomous.txt").read_text(encoding="utf-8")
    assert cap.prompt_section and cap.prompt_section in golden


def test_proposal_interactive_section_appears_in_legacy_prompt():
    cap = proposal_cap.get_capability(Config(proposal_mode="interactive"))
    golden = (_DIR / "system_prompt_interactive.txt").read_text(encoding="utf-8")
    assert cap.prompt_section and cap.prompt_section in golden


def test_proposal_declares_five_rfp_tools_with_legacy_schemas():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    legacy = {t["name"]: t for t in json.loads((_DIR / "tools_autonomous.json").read_text(encoding="utf-8"))}
    expected = ["extract_rfp", "compose_hwpx_draft", "upload_hwpx_to_thread",
                "upload_docx_to_thread", "upload_pdf_to_thread"]
    assert [t["name"] for t in cap.tools] == expected
    for tool in cap.tools:
        assert tool == legacy[tool["name"]]


def test_proposal_dispatch_wires_uploads_with_channel():
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    ctx = RunContext(thread_ts="t", channel_id="C1", slack_client=object(), budget=RunBudget())
    assert {t["name"] for t in cap.tools} <= set(cap.dispatch_factory(ctx))


def test_proposal_dispatch_stubs_uploads_without_channel():
    import pytest
    cap = proposal_cap.get_capability(Config(proposal_mode="autonomous"))
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    dispatch = cap.dispatch_factory(ctx)
    assert "upload_pdf_to_thread" in dispatch          # key present
    with pytest.raises(RuntimeError, match="channel_id"):
        dispatch["upload_pdf_to_thread"]({"pdf_path": "x"})  # stub raises on call
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_proposal_capability.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.proposal`.

- [ ] **Step 3: Write `proposal.py`**

Create `prompts/capabilities/proposal.py`. The prompt section is mode-dependent:
- `autonomous` → `_RFP_SECTION` (`system_kr.py:93-239`) + `"\n\n"` + the methodology block (`_KIMBISEO_METHODOLOGY_BRIDGE` + `_RFP_METHODOLOGY` file body) — see `system_kr.py:505-512`.
- `interactive` → `_RFP_WRITER_SECTION` (`system_kr.py:241-353`) + the same methodology block.

The methodology file read is `system_kr.py:473-477`. Move `_KIMBISEO_METHODOLOGY_BRIDGE` verbatim from `system_kr.py:479-502`. The 5 RFP schemas move verbatim from `tools.py:_RFP_TOOLS` (lines 246-366). Move `_raising_stub` (`agent.py:505-517`) and `_intake_cache_path` (`agent.py:520-530`) into this module — they belong to the proposal capability. Dispatch logic ports `agent.py:568-666`.

```python
"""proposal capability — RFP extraction, draft composition, and file upload."""
from __future__ import annotations

import json
import logging
import re
import tempfile
from pathlib import Path
from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services.run_context import RunContext

_log = logging.getLogger("kimbiseo.capabilities.proposal")

_RFP_SECTION = """...verbatim _RFP_SECTION from system_kr.py:93-239..."""
_RFP_WRITER_SECTION = """...verbatim _RFP_WRITER_SECTION from system_kr.py:241-353..."""
_METHODOLOGY_BRIDGE = """...verbatim _KIMBISEO_METHODOLOGY_BRIDGE from system_kr.py:479-502..."""

_METHODOLOGY_PATH = Path(__file__).resolve().parents[1] / "korean_rfp_methodology.md"
try:
    _RFP_METHODOLOGY = _METHODOLOGY_PATH.read_text(encoding="utf-8")
except (FileNotFoundError, OSError):
    _RFP_METHODOLOGY = ""

_RFP_TOOLS = [
    {"name": "extract_rfp", ...},            # tools.py:246-270
    {"name": "compose_hwpx_draft", ...},     # tools.py:271-302
    {"name": "upload_hwpx_to_thread", ...},  # tools.py:303-323
    {"name": "upload_docx_to_thread", ...},  # tools.py:324-344
    {"name": "upload_pdf_to_thread", ...},   # tools.py:345-365
]


def _prompt_section(mode: str) -> str:
    base = _RFP_SECTION if mode == "autonomous" else _RFP_WRITER_SECTION
    if _RFP_METHODOLOGY:
        return base + "\n\n" + _METHODOLOGY_BRIDGE + _RFP_METHODOLOGY
    return base


def _raising_stub(name: str) -> Callable:
    # verbatim from agent.py:505-517
    def _raise(*args, **kwargs):
        raise RuntimeError(
            f"{name} requires channel_id in ctx; "
            "use build_dispatch(ctx) with a valid channel_id, not None"
        )
    return _raise


def _intake_cache_path(thread_ts: str) -> Path:
    # verbatim from agent.py:520-530
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", thread_ts) or "default"
    return Path(tempfile.gettempdir()) / f"kimbiseo_intake_{safe}.json"


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    # ports agent.py:568-666 — lazy service imports preserved verbatim.
    from services import rfp_extract as _rfp_extract_mod
    from services import propose_pipeline as _propose_pipeline_mod
    from services import slack_upload as _slack_upload_mod

    thread_ts = ctx.thread_ts
    dispatch: dict[str, Callable] = {}

    def _dispatch_extract_rfp(inp: dict):
        ...  # verbatim from agent.py:574-599

    def _dispatch_compose_hwpx_draft(inp: dict):
        ...  # verbatim from agent.py:603-625, with ctx=ctx

    dispatch["extract_rfp"] = _dispatch_extract_rfp
    dispatch["compose_hwpx_draft"] = _dispatch_compose_hwpx_draft

    if ctx.channel_id and ctx.slack_client is not None:
        _ch, _ts, _wc = ctx.channel_id, thread_ts, ctx.slack_client
        dispatch["upload_hwpx_to_thread"] = lambda inp: _slack_upload_mod.upload_hwpx_to_thread(
            channel=_ch, thread_ts=_ts, hwpx_path=inp["hwpx_path"],
            title=inp.get("title"), client=_wc)
        dispatch["upload_docx_to_thread"] = lambda inp: _slack_upload_mod.upload_docx_to_thread(
            channel=_ch, thread_ts=_ts, docx_path=inp["docx_path"],
            title=inp.get("title"), client=_wc)
        dispatch["upload_pdf_to_thread"] = lambda inp: _slack_upload_mod.upload_pdf_to_thread(
            channel=_ch, thread_ts=_ts, pdf_path=inp["pdf_path"],
            title=inp.get("title"), client=_wc)
    else:
        dispatch["upload_hwpx_to_thread"] = _raising_stub("upload_hwpx_to_thread")
        dispatch["upload_docx_to_thread"] = _raising_stub("upload_docx_to_thread")
        dispatch["upload_pdf_to_thread"] = _raising_stub("upload_pdf_to_thread")
    return dispatch


def get_capability(config: Config) -> Capability | None:
    if config.proposal_mode == "off":
        return None
    return Capability(
        name="proposal",
        prompt_section=_prompt_section(config.proposal_mode),
        tools=_RFP_TOOLS,
        dispatch_factory=_build_dispatch,
    )
```

Important: the `_dispatch_compose_hwpx_draft` body must pass `ctx=ctx` to `compose_hwp_draft` (the closure captures the `ctx` argument of `_build_dispatch`). Copy the body from `agent.py:603-625` exactly, including the intake-cache read and the `format=inp.get("format", "pdf")` default.

- [ ] **Step 4: Wire into the registry**

In `registry.py`, add `from prompts.capabilities import proposal` and append `proposal.get_capability` to `ALL_CAPABILITIES` (after `research`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_proposal_capability.py -v`
Expected: PASS (6 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/proposal.py prompts/capabilities/registry.py tests/prompts/capabilities/test_proposal_capability.py
git commit -m "feat(capabilities): add proposal capability (RFP tools + intake cache)"
```

---

## Task 11: `figma` capability

`figma_*` handlers exist in `agent.py:561-565` but `prompts/tools.py` declares no figma schemas — figma is dispatchable but invisible. The capability migrates the five handlers with `tools=[]`.

**Files:**
- Create: `prompts/capabilities/figma.py`
- Test: `tests/prompts/capabilities/test_figma_capability.py`
- Modify: `prompts/capabilities/registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/prompts/capabilities/test_figma_capability.py`:

```python
"""figma capability — dispatch-only (no schemas yet; design agent is a follow-on)."""
from __future__ import annotations

from config import Config
from prompts.capabilities import figma as figma_cap
from services.run_budget import RunBudget
from services.run_context import RunContext


def test_figma_declares_no_tools_and_no_prompt_section():
    cap = figma_cap.get_capability(Config())
    assert cap is not None
    assert cap.tools == []
    assert cap.prompt_section == ""


def test_figma_dispatch_has_five_handlers():
    cap = figma_cap.get_capability(Config())
    ctx = RunContext(thread_ts="t", channel_id=None, slack_client=None, budget=RunBudget())
    assert set(cap.dispatch_factory(ctx)) == {
        "figma_get_file", "figma_get_nodes", "figma_get_image_urls",
        "figma_get_team_components", "figma_post_comment",
    }
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_figma_capability.py -v`
Expected: FAIL — `ModuleNotFoundError: prompts.capabilities.figma`.

- [ ] **Step 3: Write `figma.py`**

Create `prompts/capabilities/figma.py`. Move the five `figma_*` lambdas verbatim from `agent.py:561-565`.

```python
"""figma capability — Figma REST read tools.

Currently dispatch-only: there are no figma tool schemas, so the model never
calls these. Migrated for completeness — the design/Figma agent follow-on
will add schemas and a prompt section here.
"""
from __future__ import annotations

from typing import Callable

from config import Config
from prompts.capabilities.base import Capability
from services import figma as _figma_mod
from services.run_context import RunContext


def _build_dispatch(ctx: RunContext) -> dict[str, Callable]:
    return {
        "figma_get_file":            lambda inp: _figma_mod.get_file(**inp),
        "figma_get_nodes":           lambda inp: _figma_mod.get_nodes(**inp),
        "figma_get_image_urls":      lambda inp: _figma_mod.get_image_urls(**inp),
        "figma_get_team_components": lambda inp: _figma_mod.get_team_components(**inp),
        "figma_post_comment":        lambda inp: _figma_mod.post_comment(**inp),
    }


def get_capability(config: Config) -> Capability | None:
    return Capability(
        name="figma",
        prompt_section="",
        tools=[],
        dispatch_factory=_build_dispatch,
    )
```

- [ ] **Step 4: Wire into the registry**

In `registry.py`, add `from prompts.capabilities import figma` and append `figma.get_capability` to `ALL_CAPABILITIES` (last).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_figma_capability.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add prompts/capabilities/figma.py prompts/capabilities/registry.py tests/prompts/capabilities/test_figma_capability.py
git commit -m "feat(capabilities): add figma capability (dispatch-only)"
```

---

## Task 12: Whole-assembly characterization tests

Now that every capability is migrated, prove the registry reproduces the legacy assembly for all 3 modes.

**Files:**
- Test: `tests/prompts/capabilities/test_characterization.py`

- [ ] **Step 1: Write the characterization test**

Create `tests/prompts/capabilities/test_characterization.py`:

```python
"""Characterization: the registry must reproduce the legacy frozen assembly.

System prompt — byte-identical (order pinned by registry._SECTION_LAYOUT).
Tool list — name→schema dict equality (legacy tool ORDER is behavior-neutral;
see the plan's Scope notes).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import Config
from prompts.capabilities import registry

_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "legacy"

_MODES = {
    "off": Config(proposal_mode="off"),
    "autonomous": Config(proposal_mode="autonomous"),
    "interactive": Config(proposal_mode="interactive"),
}


@pytest.mark.parametrize("mode,cfg", list(_MODES.items()))
def test_system_prompt_is_byte_identical_to_legacy(mode, cfg):
    caps = registry.active_capabilities(cfg)
    built = registry.build_system_prompt(caps)
    golden = (_DIR / f"system_prompt_{mode}.txt").read_text(encoding="utf-8")
    assert built == golden


@pytest.mark.parametrize("mode,cfg", list(_MODES.items()))
def test_tool_set_matches_legacy(mode, cfg):
    caps = registry.active_capabilities(cfg)
    built = {t["name"]: t for t in registry.build_tools(caps)}
    golden = {t["name"]: t for t in
              json.loads((_DIR / f"tools_{mode}.json").read_text(encoding="utf-8"))}
    assert built == golden


def test_validate_registry_passes_for_every_mode():
    for cfg in _MODES.values():
        registry.validate_registry(registry.active_capabilities(cfg))
```

- [ ] **Step 2: Run the characterization test**

Run: `.venv/Scripts/python.exe -m pytest tests/prompts/capabilities/test_characterization.py -v`
Expected: PASS (7 tests). If `test_system_prompt_is_byte_identical_to_legacy` fails, diff `built` vs `golden` — the cause is almost always a section-split mistake in `research.py` (Task 9) or a missing `\n\n`; fix the capability, not the test.

- [ ] **Step 3: Commit**

```bash
git add tests/prompts/capabilities/test_characterization.py
git commit -m "test(capabilities): characterization — registry reproduces legacy assembly"
```

---

## Task 13: Switch `agent.run()` to the registry

**Files:**
- Modify: `services/agent.py`
- Test: `tests/services/test_agent_registry.py`

- [ ] **Step 1: Write the failing test**

Create `tests/services/test_agent_registry.py`:

```python
"""agent.py must source prompt/tools/dispatch from the registry."""
from __future__ import annotations

import services.agent as agent
from config import Config
from prompts.capabilities import registry
from services.run_budget import RunBudget
from services.run_context import RunContext


def test_agent_module_prompt_matches_registry():
    caps = registry.active_capabilities(agent.CONFIG)
    assert agent._SYSTEM_PROMPT == registry.build_system_prompt(caps)
    assert agent._TOOLS == registry.build_tools(caps)


def test_agent_build_dispatch_keys_cover_declared_tools():
    ctx = RunContext(thread_ts="t", channel_id="C1", slack_client=object(),
                     budget=RunBudget())
    dispatch = registry.build_dispatch(agent._CAPS, ctx)
    declared = {t["name"] for c in agent._CAPS for t in c.tools}
    declared.discard("ask_user_question")  # short-circuited, no handler
    assert declared <= set(dispatch)


def test_select_model_uses_proposal_mode():
    assert agent._select_model(Config(proposal_mode="interactive")) == agent.MODEL_RFP_WRITER
    assert agent._select_model(Config(proposal_mode="autonomous")) == agent.MODEL
    assert agent._select_model(Config(proposal_mode="off")) == agent.MODEL
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_agent_registry.py -v`
Expected: FAIL — `AttributeError: module 'services.agent' has no attribute 'CONFIG'`.

- [ ] **Step 3: Edit `services/agent.py` — imports and module-level composition**

In the import block (`agent.py:19-31`), remove only `from prompts.system_kr import SYSTEM_PROMPT_KR` and `from prompts.tools import NOTION_TOOLS`. **Leave the `services` imports (`notion`, `g2b`, `web_search`, …) in place** — the still-present `_build_dispatch` references them; they are removed together with `_build_dispatch` in Task 14. Add:

```python
from config import CONFIG
from prompts.capabilities import registry
from prompts.capabilities.core import ASK_USER_TOOL
```

Delete the local `ASK_USER_TOOL = "ask_user_question"` line (`agent.py:89`) — it now comes from `core`.

After `_select_model` (around `agent.py:84`), add module-level composition. `from config import CONFIG` already exposes `agent.CONFIG`; no re-assignment is needed.

```python
# Capability registry — composed once at import (config is static per process).
_CAPS = registry.active_capabilities(CONFIG)
registry.validate_registry(_CAPS)            # startup self-check — fails fast
_SYSTEM_PROMPT = registry.build_system_prompt(_CAPS)
_TOOLS = registry.build_tools(_CAPS)
```

- [ ] **Step 4: Edit `_select_model` to take config**

Replace `_select_model` (`agent.py:76-84`):

```python
def _select_model(config) -> str:
    """Pick the Anthropic model. Interactive proposal mode uses Opus 4.7."""
    if config.proposal_mode == "interactive":
        return MODEL_RFP_WRITER
    return MODEL
```

- [ ] **Step 5: Edit `run()` to use the registry**

In `run()`: replace `profile = {"system_prompt": SYSTEM_PROMPT_KR, "tools": NOTION_TOOLS}` (`agent.py:327`) — delete the `profile` dict. Replace `dispatch = _build_dispatch(ctx)` (`agent.py:336`) with `dispatch = registry.build_dispatch(_CAPS, ctx)`. In the `kwargs` build, change `profile["system_prompt"]` → `_SYSTEM_PROMPT` (`agent.py:358`) and `list(profile["tools"])` → `list(_TOOLS)` (`agent.py:368`). Change `_select_model()` → `_select_model(CONFIG)` (`agent.py:353`).

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/services/test_agent_registry.py -v`
Expected: PASS (3 tests).

- [ ] **Step 7: Run the agent's existing tests**

Run: `.venv/Scripts/python.exe -m pytest tests/services/ -q -k agent`
Expected: PASS — no regression in existing agent tests.

- [ ] **Step 8: Commit**

```bash
git add services/agent.py tests/services/test_agent_registry.py
git commit -m "refactor(agent): source system prompt, tools, dispatch from the registry"
```

---

## Task 14: Delete the legacy assembly

`agent.run()` no longer uses the legacy code. Delete it.

**Files:**
- Modify: `services/agent.py` (delete `_build_dispatch`, `_raising_stub`, `_intake_cache_path`)
- Modify: `prompts/system_kr.py`
- Modify: `prompts/tools.py`
- Modify: `app.py`

- [ ] **Step 1: Delete dead code from `agent.py`**

Delete `_build_dispatch` (`agent.py:533-724`), `_raising_stub` (`agent.py:505-517`), and `_intake_cache_path` (`agent.py:520-530`) — all three now live in capability modules. Then delete every import they were the sole user of:

- the capability service imports `notion`, `g2b`, `web_search`, `web_fetch`, `figma as _figma_mod`, `projects as _projects_mod`, `notion_kb as _notion_kb_mod`, `deep_research as _dr_mod`, `response_blocks as _rb_mod`;
- `import datetime as _dt`, `import tempfile`, `from pathlib import Path`.

Keep: `json` (used by `_execute_tool`), `re` (used by the module-level `_URL_RE`/`_TOKEN_RE`), `question_blocks as _qb_mod` (used by the ask short-circuit in `run()`), `Anthropic`/`BadRequestError`, `RunBudget`, `RunContext`, `STORE`/`ThreadStateStore`, `os`, `logging`, `time`, `Callable`. Run `.venv/Scripts/python.exe -c "import services.agent"` to confirm no `NameError`/`ImportError`.

- [ ] **Step 2: Reduce `prompts/system_kr.py` to a compat shim**

Replace the entire contents of `prompts/system_kr.py` with:

```python
"""DEPRECATED — the system prompt is now composed by prompts.capabilities.registry.

Retained only as an import-safe stub in case an external script imports this
module. The capability migration (2026-05-21) moved every _*_SECTION constant
into prompts/capabilities/. Delete this file once no caller imports it.
"""
```

Then run `git grep -n "system_kr" -- "*.py"` to find importers. Any non-test importer other than the deleted `agent.py` line must be updated to use the registry. (Expected: none remain.)

- [ ] **Step 3: Reduce `prompts/tools.py` to a compat shim**

Replace the entire contents of `prompts/tools.py` with the same style of deprecation stub. Run `git grep -n "from prompts.tools\|import prompts.tools\|NOTION_TOOLS" -- "*.py"` and update any remaining importer (notably check `tests/test_tools.py` — its schema↔function contract tests must now import schemas from the capability modules; update those imports to pull from `prompts.capabilities.*`).

- [ ] **Step 4: Switch `app.py` to `config`**

In `app.py`, replace the `_required` / `_missing` block (`app.py:31-35`) with:

```python
# Validates the 4 required secrets at import (fail-fast); see config.py.
from config import CONFIG  # noqa: F401
```

Keep this import directly after `load_dotenv()` and before the listener imports — the ordering note in `app.py:25-29` still applies.

- [ ] **Step 5: Run the full suite**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`
Then: `$env:KIMBISEO_ENABLE_RFP_MODE=$null; .venv/Scripts/python.exe -m pytest -q`
Expected: both green, no failures. Fix any importer the shims broke.

- [ ] **Step 6: Commit**

```bash
git add services/agent.py prompts/system_kr.py prompts/tools.py app.py tests/test_tools.py
git commit -m "refactor: delete legacy frozen prompt/tool assembly and mode mutex"
```

---

## Task 15: Retire Manus

Spec decision 3 — Manus is removed. Its wiring location is unknown (`delegate_to_manus` is in neither `tools.py` nor `agent.py`), so this task begins with a locate step.

**Files:**
- Modify/Delete: whatever the grep finds.

- [ ] **Step 1: Locate every Manus reference**

Run: `git grep -in "manus" -- "*.py" "*.toml" "*.md"`
Record every hit. Expected categories: a `services/` module, possibly a tool schema/dispatch entry, `fly.toml` / `.env` references, and the `CLAUDE.md` env table rows.

- [ ] **Step 2: Write a guard test**

Create `tests/test_no_manus.py`:

```python
"""Manus was retired (capability-registry spec, decision 3)."""
from __future__ import annotations

import subprocess


def test_no_manus_references_in_source():
    result = subprocess.run(
        ["git", "grep", "-il", "manus", "--", "*.py"],
        capture_output=True, text=True,
    )
    hits = [ln for ln in result.stdout.splitlines() if ln and "test_no_manus" not in ln]
    assert hits == [], f"Manus references remain: {hits}"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/test_no_manus.py -v`
Expected: FAIL — lists the files found in Step 1.

- [ ] **Step 4: Delete Manus**

Remove every hit from Step 1: delete the `services/` Manus module if one exists, remove any `delegate_to_manus` tool schema and dispatch entry, and remove `MANUS_API_URL` / `MANUS_API_KEY` from `.env.example` (if present) and any deploy file. Do NOT edit `CLAUDE.md` here — that is Task 16.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_no_manus.py -v`
Then: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`
Expected: both green.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "refactor: retire Manus integration (capability-registry spec decision 3)"
```

---

## Task 16: Documentation + deploy knob + final verification

**Files:**
- Modify: `CLAUDE.md`, `fly.toml`, `.env.example` (if present)

- [ ] **Step 1: Update `fly.toml`**

In the `fly.toml` `[env]` block, replace any `KIMBISEO_ENABLE_RFP_MODE` / `KIMBISEO_ENABLE_RFP_WRITER_MODE` entry with the single knob, e.g. `KIMBISEO_PROPOSAL_MODE = "off"` (use the value matching current production). If neither legacy var was set in `fly.toml`, add `KIMBISEO_PROPOSAL_MODE = "off"` for explicitness.

- [ ] **Step 2: Update `CLAUDE.md`**

Update `CLAUDE.md`:
- The "Mode env-vars" section: replace the three-mode mutex description with `KIMBISEO_PROPOSAL_MODE` (`off`/`autonomous`/`interactive`); note the legacy `KIMBISEO_ENABLE_RFP_*` vars are still accepted as a fallback.
- The "Architecture" section: add a line that the system prompt + tool list are composed by `prompts/capabilities/registry.py` from per-capability modules.
- The "Env vars (full reference)" table: remove the `MANUS_API_URL` / `MANUS_API_KEY` rows; replace the two `KIMBISEO_ENABLE_RFP_*` rows with one `KIMBISEO_PROPOSAL_MODE` row.

- [ ] **Step 3: Retire the golden-fixture scaffolding decision**

The characterization tests in `tests/prompts/capabilities/test_characterization.py` and the golden fixtures stay — they remain a cheap regression guard against accidental prompt drift. Leave them. (Spec Step F's "retire" is optional; keeping them costs nothing and catches future drift. Add a one-line comment at the top of `test_characterization.py` noting they may be deleted if the legacy fixtures ever block an intentional prompt change.)

- [ ] **Step 4: Final full-suite verification**

Run: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q`
Run: `$env:KIMBISEO_ENABLE_RFP_MODE=$null; .venv/Scripts/python.exe -m pytest -q`
Run: `$env:KIMBISEO_PROPOSAL_MODE="interactive"; .venv/Scripts/python.exe -m pytest -q; $env:KIMBISEO_PROPOSAL_MODE=$null`
Expected: all three green.

- [ ] **Step 5: Verify the app imports cleanly**

Run: `.venv/Scripts/python.exe -c "import app"`
Expected: no error (the secret check + registry self-check both run at import; with a populated `.env` it succeeds).

- [ ] **Step 6: Commit**

```bash
git add CLAUDE.md fly.toml .env.example
git commit -m "docs: KIMBISEO_PROPOSAL_MODE knob; capability-registry architecture"
```

---

## Acceptance criteria (from spec §11)

1. `prompts/capabilities/` exists with `base.py`, `registry.py`, `frame.py`, `core.py`, `notion.py`, `g2b.py`, `research.py`, `proposal.py`, `figma.py` — each capability module exposes `get_capability(config) -> Capability | None`. ✔ Tasks 1, 4-11
2. `build_system_prompt` / `build_tools` reproduce legacy output for all 3 modes (prompt byte-identical; tools name→schema-identical). ✔ Task 12
3. `agent.run()` sources prompt/tools/dispatch from the registry; the loop body and `_call_anthropic` unchanged. ✔ Task 13
4. Both `RuntimeError` mutexes deleted; the both-modes state unrepresentable via `Config.proposal_mode`. ✔ Tasks 2, 14
5. `config.py` is the single reader of registry-gating config; `delegate_to_manus` + `MANUS_*` removed. ✔ Tasks 2, 15
6. The startup self-check (`validate_registry`) rejects any active capability whose tools lack handlers. ✔ Tasks 5, 13
7. Full suite passes with `KIMBISEO_ENABLE_RFP_MODE=1` and with no mode env var. ✔ Task 16

## Self-review notes (planner)

- **Spec coverage:** every spec §11 criterion maps to a task (table above). Spec §7's 6 migration steps map: A→Tasks 1-5, B→Task 3+12, C→Tasks 6-11, D→Task 13, E→Tasks 14-15, F→Task 16 Step 3.
- **Refinement vs. spec:** the spec said tool output is "byte-for-byte"; this plan characterizes tools as **name→schema dict equality** because legacy tool *order* interleaves capabilities arbitrarily and is behavior-neutral (see Scope notes). The system *prompt* remains byte-identical. Flag for the user at review.
- **Refinement vs. spec:** the spec implied `config.py` absorbs all path/ID env vars; this plan scopes `config.py` to registry-gating config + secret validation, because path/ID vars are read inside service modules and editing those is out of scope per spec §5. The mutex→single-knob win is still delivered. Flag for the user.
- **Type consistency:** `Capability(name, prompt_section, tools, dispatch_factory)`, `get_capability(config)`, `Config(proposal_mode, kms_primary)`, `build_system_prompt/build_tools/build_dispatch/validate_registry/active_capabilities` — used identically across all tasks.
