# Capability Registry — Design Spec

**Date:** 2026-05-21
**Status:** Approved for planning
**Feature:** Architecture simplification — replace import-frozen system-prompt / tool assembly with a runtime Capability Registry

---

## 1. Problem

kimbiseo's agent is configured by **import-time branching on environment variables**, producing two frozen module-level constants:

- [prompts/system_kr.py](../../../prompts/system_kr.py) reads `KIMBISEO_ENABLE_RFP_MODE` / `KIMBISEO_ENABLE_RFP_WRITER_MODE` / `KIMBISEO_KMS_PRIMARY` at import (`:6-8`), then assembles `SYSTEM_PROMPT_KR` once from a fixed list of `_*_SECTION` constants (`:504-515`).
- [prompts/tools.py](../../../prompts/tools.py) does the same: reads the two RFP flags at import (`:467-468`) and assembles `NOTION_TOOLS` once (`:504-509`).
- Both files **independently** raise `RuntimeError` if both RFP flags are set (`system_kr.py:9-13`, `tools.py:469-473`) — a 3-mode mutex (autonomous / writer / neither) duplicated in two places.

Every capability is **smeared across three files**: its prompt text is a `_*_SECTION` constant in `system_kr.py`, its tool schemas are in `tools.py`, and its dispatch handlers are wired in `services/agent.py::_build_dispatch`. Some tools (`delegate_to_manus`, figma read tools, `delegate_to_claude_code`, channel-aware uploads) are not even in `tools.py` — they are assembled conditionally inside `services/agent.py`, so the tool inventory itself is split across two files.

Adding one capability (e.g. the unbuilt 마케팅 관리) therefore means editing 3–4 files and threading a new `KIMBISEO_ENABLE_*` env var through import-time branching in two of them. This blocks the three goals set for "simpler":

- **Easier to extend** — a new capability touches 4 files + a new env var.
- **Fewer deploy knobs** — ~25 env vars and a 3-mode mutex (see [§3](#3-locked-decisions)).
- **Fewer moving parts** — no single home for a capability.

This spec is the outcome of a `superpowers:brainstorming` session (2026-05-20) that began as a gap analysis between the as-built service architecture and the target capability diagram (기획팀 업무).

## 2. Goal

Replace the import-frozen assembly with a **Capability Registry**: each functional area is one self-describing module; the system prompt and tool list are *composed* from the enabled capabilities. Behavior MUST be byte-identical to today for every existing config — this is a pure architecture refactor, not a behavior change.

## 3. Locked decisions

From the brainstorming session (2026-05-20):

1. The target capability diagram (기획팀 업무) is the required feature set. Unbuilt features (**마케팅 관리**, the **design / Figma agent**) WILL be built, but as **follow-on specs** — out of scope here.
2. "Simpler" = easier to extend + fewer deploy knobs + fewer moving parts. Cost / latency explicitly de-prioritized.
3. Research engine = in-house W7 ([services/deep_research.py](../../../services/deep_research.py) + [services/dr_gates.py](../../../services/dr_gates.py)) stays. **Manus is retired** — the `delegate_to_manus` tool and `MANUS_API_URL` / `MANUS_API_KEY` are deleted.
4. Approach **A — Capability Registry** (chosen over B sub-agent dispatch / C config-only).
5. Package location: `prompts/capabilities/` (nested under `prompts/`).
6. Config: env vars centralized in a single `config.py` with typed defaults (chosen over a `config.toml` file).

## 4. Scope

In scope: the registry refactor of every capability currently exposed to the agent, a single `config.py`, and Manus retirement.

**Capability inventory** (existing tools, partitioned):

| Capability | Prompt section (current constant) | Tools |
|---|---|---|
| `core` (always on) | — (frame only) | `ask_user_question` |
| `notion` | `_NOTION_SECTION` | `notion_search`, `notion_read_page`, `notion_create_page`, `notion_append_blocks`, `notion_query_database`, `notion_update_page_properties`, `notion_query_projects` |
| `g2b` | `_G2B_SECTION` | `g2b_search_bids` |
| `research` | `_KMS_RULES_SECTION` | `web_search`, `web_fetch`, `deep_research`, `kms_record_slack_thread`, `kms_record_research_session`, `kms_query`, `kms_find_page` |
| `proposal` | `_RFP_SECTION` (autonomous) \| `_RFP_WRITER_SECTION` (interactive), each + the methodology bridge | `extract_rfp`, `compose_hwpx_draft`, `upload_pdf_to_thread`, `upload_hwpx_to_thread`, `upload_docx_to_thread` |
| `figma` | — (dormant) | figma read tools + `delegate_to_claude_code`, currently wired in `services/agent.py` outside `tools.py` |

Frame sections (always present, owned by `frame.py`): `_HEADER`, `_SLACK_FORMATTING_SECTION`, `_BLOCK_KIT_DECISION_SECTION`, `_FOOTER`.

**Discovery task for writing-plans:** `delegate_to_manus`, the figma read tools, `delegate_to_claude_code`, and channel-aware uploads are assembled inside `services/agent.py`, not `prompts/tools.py`. The implementation plan MUST first enumerate the complete current tool set across both files so no tool is dropped in the migration. This is a bounded discovery step, not an open question.

## 5. Non-goals

- Building 마케팅 관리 or the design / Figma agent — follow-on specs. The `figma` capability here only re-homes whatever figma tooling already exists; it adds no new capability.
- Changing the agent loop, `_call_anthropic`, the MCP beta path, or any tool's runtime behavior.
- Reorganizing `services/` — the implementation layer stays; `prompts/capabilities/` is a thin declaration layer over it.
- A config-file format (`config.toml`) — config stays env-var-based, just centralized.
- Touching the bundled `skills/propose/` + `skills/hwpx-core/` indirection.

## 6. Architecture

### AD-1 — The `Capability` unit

```python
@dataclass(frozen=True)
class Capability:
    name: str                          # "g2b"
    prompt_section: str                # text appended to the system prompt ("" if none)
    tools: list[dict]                  # Anthropic tool schemas
    dispatch_factory: Callable[[RunContext], dict[str, Callable]]
```

`dispatch_factory` is a factory rather than a bound handler map because dispatch handlers close over per-request context (`channel_id`, `slack_client`, `thread_ts`) — the same closure pattern `agent._build_dispatch(ctx)` uses today.

### AD-2 — `get_capability(config)` is the on/off switch

Each `prompts/capabilities/<name>.py` exposes exactly one entry point:

```python
def get_capability(config: Config) -> Capability | None: ...
```

Returning `None` means "disabled" — the capability simply is not in the registry's output. There is no separate `enabled` boolean and no mutex. `proposal.py` returns `None` when `config.proposal_mode == "off"`, and otherwise selects `_RFP_SECTION` vs `_RFP_WRITER_SECTION` from the mode. The illegal "both RFP modes on" state is **unrepresentable** because `proposal_mode` is a single enum field — so both `RuntimeError` guards are deleted, not relocated.

### AD-3 — The registry composes; the loop consumes

`prompts/capabilities/registry.py`:

- `ALL_CAPABILITIES` — the ordered list of capability modules.
- `active_capabilities(config) -> list[Capability]` — calls each module's `get_capability`, drops `None`s.
- `build_system_prompt(caps) -> str` — assembles frame + capability sections by an explicit `_SECTION_LAYOUT` order (see AD-5).
- `build_tools(caps) -> list[dict]` — concatenated `tools`.
- `build_dispatch(caps, ctx) -> dict[str, Callable]` — merges each capability's `dispatch_factory(ctx)`.

`build_system_prompt` and `build_tools` are pure functions of `config` → computed once at startup and memoized. `build_dispatch` runs per request because handlers need `ctx`.

### AD-4 — `config.py` — one config object

A single `Config` frozen dataclass, loaded once. Secrets (`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `ANTHROPIC_API_KEY`, `NOTION_API_KEY`) stay required env vars and still fail-fast at startup if missing. Behavior config becomes typed fields with defaults, read in this one module instead of via scattered `os.environ.get` calls. The 3-mode mutex collapses into:

```python
proposal_mode: Literal["off", "autonomous", "interactive"] = "off"
```

Always-on capabilities (`core`, `notion`, `g2b`, `research`) get no toggle field at all — they are simply always active. Genuinely optional knobs survive as typed fields (`proposal_mode`, `figma_enabled`, `kms_primary`). Paths / IDs (company deck, thread-state DB, projects DB) are read once here and consulted only when their capability is active. Net effect: ~25 env vars → ~10, all read in one place.

### AD-5 — Byte-identical assembly order

The current `system_kr.py` assembly interleaves a capability section (`_KMS_RULES_SECTION`, the `research` capability) *between* two frame sections:
`_HEADER, _SLACK_FORMATTING_SECTION, _KMS_RULES_SECTION, _BLOCK_KIT_DECISION_SECTION, _NOTION_SECTION, _G2B_SECTION, [proposal], _FOOTER`.

To keep the migration genuinely byte-identical (not merely "same sections"), `build_system_prompt` uses an explicit `_SECTION_LAYOUT` list that reproduces this exact sequence — frame constants and capability `prompt_section`s interleaved at their legacy positions, joined by `\n\n`. Normalizing the order (grouping all frame sections, then all capability sections) is behavior-neutral but is **deliberately deferred** to optional Step F polish, each such change re-verified by the characterization test — it is not part of the required migration.

### AD-6 — `agent.run()` calls the registry

`run()` replaces `from prompts.system_kr import SYSTEM_PROMPT_KR` and `from prompts.tools import NOTION_TOOLS` with the memoized `build_system_prompt` / `build_tools` outputs, and `_build_dispatch` becomes `build_dispatch(caps, ctx)`. The loop body, the `ask_user_question` short-circuit, `_sanitize_tool_error`, and `_call_anthropic` (including the MCP beta path) are unchanged.

## 7. Migration — strangler-fig, 6 steps

| Step | Action | Safety property |
|---|---|---|
| A | Add `Capability`, `prompts/capabilities/registry.py`, the three composers, `config.py` | additive — nothing consumes them yet |
| B | Characterization tests: `build_system_prompt` / `build_tools` output equals the legacy `SYSTEM_PROMPT_KR` / assembled tool list, for **all 3 legacy modes** (default / RFP-autonomous / RFP-writer) | locks behavior byte-for-byte |
| C | Move capabilities **one at a time** — `_G2B_SECTION` + g2b schema + g2b dispatch → `prompts/capabilities/g2b.py` | characterization test stays green after each move |
| D | `agent.run()` switches from the frozen constants to the registry composers | characterization test still green |
| E | Delete the legacy assembly in `system_kr.py` + `tools.py`; delete both `RuntimeError` mutexes; retire `delegate_to_manus` + `MANUS_*`; land `config.py` as the sole config reader | — |
| F | Retire the characterization tests (they compare a now-deleted constant); per-capability tests remain. Optional behavior-neutral section-order normalization | — |

Between Step B and Step E the assembled prompt + tools are **provably byte-identical** to today for every config — the refactor cannot silently change bot behavior.

## 8. Testing

- **Characterization** (migration scaffold, retired at Step F): 3 tests — for each legacy mode, `build_system_prompt(active_capabilities(cfg))` equals legacy `SYSTEM_PROMPT_KR` and `build_tools(...)` equals the legacy tool list, byte-for-byte.
- **Per-capability:** `get_capability(config)` returns a valid `Capability`; each tool schema's `required` field matches the underlying handler's signature — reusing the existing `test_*_schema_matches_function_signature` contract pattern (see [CLAUDE.md](../../../CLAUDE.md) "Schema↔function contract").
- **Registry:** toggling a capability adds/removes exactly its section + tools; `proposal_mode` selects the correct section; `proposal_mode="off"` yields no proposal capability.
- **Config:** `Config.load()` with a missing secret fails fast (preserves `app.py` startup behavior); the both-RFP-modes-on state is unrepresentable (a type guarantee — no test needed).
- **Startup self-check:** an assertion that every tool name declared by an active capability has a handler in that capability's `dispatch_factory` output — a class of bug the frozen design could not catch.
- The existing **full suite stays green** throughout migration — that is exactly what the characterization tests guarantee.

## 9. Error handling

- A capability raising during `get_capability` (bad config) → fail fast at startup with a message naming the capability — replacing today's opaque import-time `RuntimeError`.
- Tool dispatch errors → unchanged: `agent._sanitize_tool_error` still wraps handler exceptions; the dispatch map keeps the same `{name: callable}` shape, only the assembly differs.
- A capability declaring a tool with no matching handler → caught by the Step-8 startup self-check, before any request is served.

## 10. Risks

| Risk | Mitigation |
|---|---|
| A scattered tool (figma, `delegate_to_claude_code`, channel-aware upload) is missed in the migration and silently dropped | §4 mandates writing-plans enumerate the full tool set across `tools.py` + `agent.py` first; the characterization test on `build_tools` fails if any tool is dropped |
| Characterization test passes but a capability's `dispatch_factory` misses a handler | Step-8 startup self-check asserts tool↔handler completeness independently of the prompt/tool characterization |
| `config.py` changes the fail-fast contract for missing secrets | Explicit test that `Config.load()` raises on each missing required secret, mirroring current `app.py` behavior |
| Section-order interleaving makes "byte-identical" fragile | AD-5 pins an explicit `_SECTION_LAYOUT`; order normalization is deferred to optional Step F, never bundled with a capability move |

## 11. Acceptance criteria

1. `prompts/capabilities/` exists with `registry.py`, `frame.py`, and one module per capability (`core`, `notion`, `g2b`, `research`, `proposal`, `figma`), each exposing `get_capability(config) -> Capability | None`.
2. `build_system_prompt` and `build_tools` reproduce the legacy `SYSTEM_PROMPT_KR` and tool list byte-for-byte for all 3 legacy modes (proven by the characterization tests at Step B).
3. `agent.run()` sources its system prompt, tool list, and dispatch map from the registry; the loop body and `_call_anthropic` are unchanged.
4. Both `RuntimeError` mutexes are deleted; the both-RFP-modes-on state is unrepresentable via the `proposal_mode` enum.
5. `config.py` is the single reader of behavior config; `delegate_to_manus` and `MANUS_*` are removed.
6. The startup self-check rejects any active capability whose declared tools lack handlers.
7. The full test suite passes: `$env:KIMBISEO_ENABLE_RFP_MODE=1; .venv/Scripts/python.exe -m pytest -q` — and also passes with no mode env var set.

## 12. Follow-on (out of scope, enabled by this work)

Once the registry exists, **마케팅 관리** and the **design / Figma agent** each become a single new `prompts/capabilities/<name>.py` module plus one `ALL_CAPABILITIES` entry — no edits to `agent.py`, `frame.py`, or `config.py` beyond an optional toggle field. Each gets its own spec → plan.
