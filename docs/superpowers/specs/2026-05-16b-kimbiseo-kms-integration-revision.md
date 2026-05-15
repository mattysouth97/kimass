# Kimbiseo — KMS Integration Revision (delta over 2026-05-16 spec)

**Date:** 2026-05-16 (later same day, after Task 4 completion)
**Status:** Approved (auto-approved via session-level autonomous authorization)
**Supersedes (partially):** [2026-05-16-kimbiseo-product-redefinition-design.md](2026-05-16-kimbiseo-product-redefinition-design.md) — only the sections listed below; everything else in the parent spec remains authoritative.
**Trigger:** User provided `slack_integration_guidelines.md` mid-execution (after Task 4 completed). The guidelines establish that kimbiseo's Notion writes must follow a specific schema for the existing KMS DB; the KMS has its own AI pipeline (`KMSLinter`, `PageReviser`) that handles synthesis. Kimbiseo's role is the **"raw structured writer"** — produce well-formatted pages with mandated metadata, then let the KMS pipeline do the intelligence layer.

---

## 1. What this revision changes

Five overrides to the parent spec's locked decisions:

| Decision | Parent spec (2026-05-16) | This revision |
|---|---|---|
| **Q2 — Notion shape** | Two databases (Capture Log + Topic Dossiers), Korean property names, two-DB management API | **Single existing KMS database** with English property names per `slack_integration_guidelines.md`. No new DBs created |
| **Q3 — Curation** | Bot autonomously decides log-only vs. update-dossier vs. create-new via Haiku-tier LLM call | **No bot-side curation.** Bot writes structured raw pages. KMS's own `KMSLinter` + `PageReviser` perform AI synthesis asynchronously |
| **Q5 — Answer behavior** | KB-first, cite always (dossier-first reference) | **Web-first for now** (KMS is empty/sparse — citing thin dossiers would harm answer quality). Behavior is env-flag-controlled (`KIMBISEO_KMS_PRIMARY`, defaults off). Flip to KMS-first when volume builds |
| **Q7 — Research tiers** | Single DR-B loop | **Two tiers** — Normal research (web + current Slack thread context) and Deep research (web + Notion KMS cross-reference). Different system-prompt scaffolds, different write targets |
| **Curator role** | `services/curator.py` with LLM-driven decision | **`services/payload_builder.py`** — deterministic, no LLM. Just formats raw inputs into KMS-compliant block payloads |

Three things stay unchanged (do not relitigate):

- All cuts in Tasks 1-4 (already committed) — orthogonal to Notion shape
- DR-B four-round loop structure with progress callbacks (Task 8) — only the write target changes
- F-C hybrid Block Kit + mrkdwn output composer (Task 9) — no change
- Five-surface roadmap (S1+S2 in P1, S3 in P2, S4+S5 in P3) — no change
- Phased rollout with mandatory 3-5 day usage pause (Tasks 14, P2, P3) — no change

---

## 2. New Notion KMS shape (overrides parent §3.4)

Single existing database. Schema mandated by `slack_integration_guidelines.md`:

### 2.1 Required properties (every page kimbiseo writes)

| Property | Type | Value kimbiseo sets |
|---|---|---|
| `Name` | Title | Context-rich title. Slack thread: `[Slack] <topic from first message, ~60 chars>`. Research: `[Research] <query>` or `[Deep Research] <query>`. Fallback: `[Slack Thread] #<channel> - YYYY-MM-DD` |
| `Source` | Select | **Always `"Slack"`** (kimbiseo is a Slack integration; `Source` identifies the writer-system, not the input sources). |
| `Original Link` | URL | Deep link to the Slack thread (`https://<workspace>.slack.com/archives/<channel>/p<ts>`) that triggered the write. For pure deep-research with no triggering thread, fallback to the bot's DM URL or omit |
| `Participants` | Multi-select | For Slack threads: all participating usernames. For bot-only deep research: `[triggering_user_handle, "김비서"]` |
| `Date` | Date | Timestamp of the conversation (Slack thread `ts`) or research run start |
| `AI Summary` | (any) | **Always left blank.** `KMSLinter` populates async |
| `Tags` | Multi-select | **Always left blank.** `KMSLinter` populates async |

If any KMS property the integration doesn't recognize exists in the DB, leave it unset.

### 2.2 Page body content structure

Two body shapes, depending on what kimbiseo is writing:

**Shape A — Slack thread capture (e.g., user invokes `/김비서 capture <thread>` or message shortcut):**

```markdown
# Context
- **Channel:** #engineering-alerts
- **Thread Starter:** @alice_dev
- **Captured by:** @triggering_user via 김비서

# Transcript
**@alice_dev (10:05 AM):** We are seeing a spike in 500 errors on the auth service.
**@bob_ops (10:07 AM):** Looking into it. Looks like the Redis cache reached max memory.
**@bob_ops (10:15 AM):** I scaled up the Redis instance and cleared the stale cache.
**@alice_dev (10:18 AM):** Confirmed, latency is back to normal and errors have stopped.
```

**Shape B — Research session capture (normal or deep research; bot-driven content):**

```markdown
# Context
- **Query:** BEMS 시장 동향 (2026)
- **Triggered by:** @triggering_user via 김비서
- **Research tier:** Normal | Deep
- **Inputs:** Slack thread + Web | Web + Notion KMS

# Sources

## Source 1 — <title>
- **URL:** https://example.com/article
- **Fetched:** 2026-05-16 14:32
- **Snippet:** <first ~500 chars of fetched body>

## Source 2 — <title>
...

# Raw Notes
<raw aggregated text from sources; NO synthesis>
```

**Forbidden in both shapes:**
- Bot-generated executive summary / synthesis / "key takeaways"
- Self-classified tags
- Inferred dependencies between sources
- Anything that pre-empts the KMS pipeline's AI synthesis

The KMS pipeline's `PageReviser` is responsible for synthesizing these raw pages into KMS-compliant "Executive Summary / Root Cause / Resolution" or equivalent structured documents. Kimbiseo's job ends at producing the raw structured input.

---

## 3. Two research tiers (overrides parent §4.3, §5.2)

### 3.1 Normal research

**Trigger:** User asks a question in Slack DM or @mention. Bot determines this is a research-shaped request (web lookup needed).

**Inputs:**
- Current Slack thread context (existing thread history from `services/thread_state.py` — the user's recent messages; NOT a separate Slack-wide history search)
- Web (`web_search` + `web_fetch`)

**Output:**
- Short-form Block Kit answer in Slack (research_result_card) with citations to web sources
- **One KMS write**: a "Research session" page (Shape B above) with `Research tier: Normal`, `Inputs: Slack thread + Web`
- No KMS query happens at this tier (we're not cross-referencing prior pages while KMS is sparse)

**Latency target:** 30-60 seconds.

### 3.2 Deep research (DR-B loop)

**Trigger:** Explicit `/김비서 research <q>` slash command (Phase 2), or `@김비서 ... 깊이 조사` keyword, or `deep_research` tool call.

**Inputs:**
- Web (`web_search` + `web_fetch`)
- **Notion KMS** — bot calls `kms_query(filter_text=<query>)` to cross-reference existing pages; relevant prior pages are summarized into the "Sources" section alongside web sources

**Output:**
- 4-round progress UI in Slack (same as parent spec §4.3)
- **One KMS write**: a "Deep research session" page (Shape B with `Research tier: Deep`, `Inputs: Web + Notion KMS`)
- The KMS query results appear as `## Source N — [KMS] <page title>` entries alongside web sources

**Latency target:** 3-5 minutes (per parent spec §4.3).

---

## 4. Updated module roster (overrides parent §4)

| Module | Parent spec role | Revised role |
|---|---|---|
| `services/notion_kb.py` | Two-DB management (record_capture, find_dossier, ...) | **Single-KMS writer + reader.** Methods: `kms_record_slack_thread`, `kms_record_research_session`, `kms_query`, `kms_find_page`, `kms_health_check`. All AI Summary + Tags fields left blank |
| `services/curator.py` | Autonomous log-vs-dossier LLM decision | **Eliminated.** No bot-side curation |
| `services/payload_builder.py` (new) | n/a | **Deterministic block-payload builder.** Takes raw inputs (Slack thread messages OR research sources), returns KMS-compliant `properties` dict + `children` blocks list. No LLM, no synthesis |
| `services/deep_research.py` | 4-round loop; writes synthesized dossier | 4-round loop unchanged. Round 4 writes **raw structured research session page** to KMS via `payload_builder.build_research_session_payload(...)` + `kms_record_research_session(...)`. No synthesis |
| `services/response_blocks.py` | F-C hybrid composer | No change. Maps cleanly onto new flows |
| `prompts/system_kr.py` | KB-first rule | **Web-first rule** (env-flagged); also "do NOT synthesize before KMS write" rule; two-tier research routing |
| `prompts/tools.py` | `kb_record_capture`, `kb_find_dossier`, etc. | **`kms_record_slack_thread`, `kms_record_research_session`, `kms_query`, `kms_find_page`** — same shape, KMS-named |
| `scripts/setup_kb_dbs.py` (reverted) | Created two new DBs | **`scripts/verify_kms_access.py`** (new, much smaller): smoke-tests that `KIMBISEO_KMS_DB_ID` is set, the integration can read/write the DB, and the expected properties are present |

---

## 5. Updated env vars

Replace the parent spec's two-DB env vars with one:

| Variable | Required? | Purpose |
|---|---|---|
| `KIMBISEO_KMS_DB_ID` | **Yes (when Phase 1 ships)** | UUID of the existing Notion KMS database. Bot fails fast at startup if missing. (How to find: see Q2 answer in conversation thread or the `verify_kms_access.py` script's docstring.) |
| `KIMBISEO_KMS_PRIMARY` | Optional, default off | When set to `1`, the system prompt flips from "web-first" to "KMS-first" answering behavior. Use only when KMS has accumulated enough volume that citing from it improves answer quality. |
| `NOTION_KB_PARENT_PAGE_ID` | (removed) | Not needed — we use an existing DB, not a parent page |
| `KIMBISEO_KB_CAPTURE_LOG_DB_ID` | (removed) | n/a — single DB |
| `KIMBISEO_KB_DOSSIERS_DB_ID` | (removed) | n/a — single DB |

---

## 6. Plan delta (per-task changes — driving Task 5′/6′/7′)

See the plan doc (`2026-05-16-kimbiseo-phase1-flywheel-core.md`) — Tasks 5/6/7 rewritten inline in that file. Quick summary:

- **Task 5′ — KMS access verifier** (`scripts/verify_kms_access.py`). Smaller and different goal than the reverted Task 5
- **Task 6′ — Single-KMS writer API** (`services/notion_kb.py` extensions to `kms_*` methods). Smaller surface than the two-DB API
- **Task 7′ — `payload_builder.py`** (deterministic, no LLM). Much simpler than the old `curator.py`
- **Task 8 — `deep_research.py`** — round-4 logic changes target from `curator.curate()` to `kms_record_research_session(...)` via `payload_builder`. Loop structure unchanged
- **Tasks 9-14** — unchanged in shape; minor wording updates where they reference the old curator / two-DB language

---

## 7. Risks introduced by this revision

| # | Risk | Mitigation |
|---|---|---|
| 1 | The KMS pipeline (`KMSLinter`/`PageReviser`) is external to kimbiseo. If it's broken or slow, our pages sit raw and unsummarized | Out of scope — that's the KMS team's problem (which may be the same person, but the boundary is clean) |
| 2 | Raw structured pages may pile up in KMS without summaries if `KMSLinter` doesn't fire on bot-written pages | Verify in manual gate (Task 14) that at least one bot-written page actually gets a `KMSLinter` run within ~24 hours |
| 3 | Web-first answering means kimbiseo doesn't yet leverage its own contributions — slow flywheel takeoff | Accepted. The flip to KMS-first via `KIMBISEO_KMS_PRIMARY=1` happens when volume + quality meet a threshold (~50 KMS pages and PageReviser has rewritten the most-cited ones) |
| 4 | `Participants` multi-select requires Slack username strings; if Notion rejects unknown options on first write, the page creation fails | KMS DB should have `Participants` configured to allow new options (Notion's default behavior for multi-select). Add a unit test that exercises the multi-select handling |

---

## 8. Why this revision was right to land mid-execution

Catching this between Task 4 and Task 6 is fortunate timing:
- Tasks 1-4 (cuts) had zero dependency on Notion shape — they survive intact
- Task 5 was a wrong-direction commit; reverted cleanly with no ripple
- Task 6 was about to be implemented with the old two-DB shape; we caught it before any wrong code shipped
- Tasks 8-13 still depend on the same agent-loop, tool-dispatch, and response-composer abstractions — only the *contents* of curator/payload_builder and the *shape* of what notion_kb writes shifts

The alternative — discovering this after Task 13 — would have meant ripping out curator + redoing notion_kb + reworking the agent flow's KB-first assumption + re-running review loops for half the plan.

---

## Changelog

- **2026-05-16 (later)**: Initial draft. Auto-approved via session-level authorization. Triggered by user-provided `slack_integration_guidelines.md`. Next: plan doc edits for Tasks 5′/6′/7′; resume execution.
