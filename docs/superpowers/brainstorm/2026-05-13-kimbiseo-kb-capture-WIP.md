# Brainstorming WIP — Kimbiseo Knowledge-Base Capture Spec

**Status:** Paused mid-brainstorming on 2026-05-13. Resume next session.
**Skill driving this:** `superpowers:brainstorming` → next is `superpowers:writing-plans`
**Final artifact:** `docs/superpowers/specs/YYYY-MM-DD-kimbiseo-kb-capture-design.md`

---

## Origin

User invoked `/superpowers:writing-plans` with the question:

> "One of the objectives of creating slack-app ai is to not only retrieve necessary information from external sources and Notion, but to also create notion documentation from different departments and create an internal knowledge base that facilitates project execution. Notion becomes an organizational knowledge base that users can source information that can be used for executing other tasks and projects. What would this slack app ai spec look like?"

The writing-plans skill requires a spec as input; no spec existed for this scope, so brainstorming was invoked first to draft the spec.

---

## Decisions locked in so far

### Q1 — Spec scope
**Answer:** Capture-first.
- Spec ONLY the workflow for turning department conversations/meetings into structured Notion docs.
- Discovery improvements (semantic search, cross-doc reasoning) and KB taxonomy/governance become **separate later specs** once content exists to search over and curate.
- Rationale: the [usability roadmap](../roadmap/2026-05-11-usability-roadmap.md) analysis already concluded that Lever 3 (capture flywheel) is the highest impact-per-day-of-work because the KB can't grow until departments are actually producing content. Discovery improvements only pay off once there's content to search.

### Q2 — Loss point (what to optimize the capture workflow around)
**Answer:** Project state across people.
- Not "Slack threads vanishing," not "meetings without notes," not "tribal knowledge in heads."
- The pain centers on **projects** as the unit of work, with state scattered across multiple people.

### Q3 — State scope (within-project depth vs cross-project breadth)
**Answer:** Both equally.
- **Depth:** Each project should have ONE always-current synthesized page (input from all contributors).
- **Breadth:** Leadership / PMO needs portfolio-level visibility (status of all active initiatives) that rolls up automatically from the per-project pages.
- Spec must therefore design a **layered model**: per-project page (synthesized from contributors) + auto-aggregated portfolio view (rollup of the per-project pages).
- Larger scope than depth-only or breadth-only, but coherent because the breadth view is a *derivative* of the depth pages — not an independently maintained surface.

---

## Where we paused

The next clarifying question I was about to ask, before the user stopped for the day, would have probed **what "a project" actually looks like in TheKIE today**:

> "For the layered project-state model to work, I need to know what surface a project currently lives on. Does each active TheKIE project have a canonical Notion page already (even if stale), a dedicated Slack channel, both, or neither formal home?"

This matters because:
- **If Notion page exists** → the bot is updating/refreshing it (PATCH workflow).
- **If only Slack channel** → the bot is creating a new canonical page and harvesting from channel scrollback.
- **If both** → the bot can pull live signal from Slack and persist into Notion (this is the richest, most useful workflow but requires Slack channel ID inputs).
- **If neither** → the bot has to bootstrap the project page from scratch (manual onboarding step needed).

---

## Open questions queued after that

Roughly in order of importance — exact phrasing will depend on the answer to the next question.

1. **Project surface today** (above)
2. **Cadence** — weekly default? on-demand only? hybrid? Real-time watching of Slack channels is technically possible but a much bigger spec.
3. **Per-project page schema** — what fields roll up? Candidates: status (🟢/🟡/🔴), owner, contributors, milestones, recent decisions, open blockers, next 1-2 actions, last-updated. The fewer, the better — KB schemas die from over-specification.
4. **Portfolio view shape** — single Notion database with all projects as rows + rollup props? Or a synthesized page generated weekly by the bot? Database is more "live"; synthesized page is more "readable."
5. **Who contributes** — only project owner? Any team member with the project channel? Anyone in TheKIE?
6. **Trigger model** — slash command? @mention? scheduled DM prompt? all three?
7. **Synthesis vs. transcription** — does the bot *summarize* (judgment, lossy) or *log* (literal, lossless)? Synthesis is more useful for portfolio rollup; logging is safer for audit. May need both at different layers.
8. **Approval gate** — does owner review the bot's draft before it commits to the project page? Or does the bot write directly and rely on revision history for rollback?
9. **Stale handling** — when a project page hasn't been touched in 4+ weeks, is it auto-archived, flagged, or just left to age?
10. **Department layer** — the user's original ask emphasized "different departments." Does each project belong to one department, multiple, or is "department" orthogonal to "project" entirely? May not need answering for the depth-layer; will matter for the portfolio layer if leadership rollups are department-segmented.

---

## Other context the next session should load

- Existing spec: [docs/superpowers/specs/2026-05-11-kimbiseo-notion-design.md](../specs/2026-05-11-kimbiseo-notion-design.md) — defines the current bot architecture (Bolt + agent loop + four Notion tools) and explicitly excludes "generic update any block" for safety. This spec must NOT break that constraint without explicit user acknowledgment.
- Five-lever roadmap: [docs/superpowers/roadmap/2026-05-11-usability-roadmap.md](../roadmap/2026-05-11-usability-roadmap.md) — already lists candidates that map to this work: A (Slack→Notion capture), H (action-item extraction), I (auto-tagging), J (daily/weekly digest), K (duplicate detection). New spec should pick from this menu intentionally, not invent in parallel.
- Current Notion module: [services/notion.py](../../../services/notion.py) — has `search`, `read_page`, `create_page`, `append_blocks`. Read_page already returns `freshness_note` (stale ≥ 6 months). No tool for updating page properties / database fields yet — the layered-rollup design likely needs this.
- Tool dispatch & schemas: [services/agent.py:103-109](../../../services/agent.py#L103-L109) and [prompts/tools.py](../../../prompts/tools.py).

---

## How to resume

Open the next session and start with:

> "Continue the kimbiseo KB capture brainstorming from yesterday. Read `docs/superpowers/brainstorm/2026-05-13-kimbiseo-kb-capture-WIP.md` — pick up at the next clarifying question (project surface today)."

I will read this file, the existing spec, the roadmap, and resume from "Where we paused."
