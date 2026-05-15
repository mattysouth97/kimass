# Deep Interview Spec: Kimbiseo RFP→HWP Research Pipeline

## Metadata
- Interview ID: di-kimbiseo-rfp-hwp-2026-05-13
- Rounds: 8
- Final Ambiguity Score: **16.5%**
- Type: brownfield
- Generated: 2026-05-13
- Threshold: 20%
- Status: **PASSED**
- Initial Context Summarized: no
- Predecessor work: schema-agnostic refactor at commit `6b5345e`

## Clarity Breakdown
| Dimension | Score | Weight | Weighted |
|---|---|---|---|
| Goal Clarity | 0.85 | 0.35 | 0.298 |
| Constraint Clarity | 0.85 | 0.25 | 0.213 |
| Success Criteria | 0.85 | 0.25 | 0.213 |
| Context Clarity | 0.75 | 0.15 | 0.113 |
| **Total Clarity** | | | **0.835** |
| **Ambiguity** | | | **16.5%** |

## Goal

Build a Slack-bot pipeline that takes a Korean RFP/tender as input and produces a coherent first-draft `.hwp` proposal in **under 30 minutes** (vs. the current 4–8 hour manual baseline). The bot orchestrates research across internal sources (Notion KB + Slack thread history) AND external sources (web + Korean public DBs), composes a structured intake, and delegates `.hwp` generation to the existing `propose` and `hwpx-core` skill stack.

## Constraints

- **Trigger model**: all-on-demand; no scheduled jobs, no Friday cycles
- **Disambiguation pattern**: bot asks 2–3 clarifying questions before any autonomous action (reuse existing `ask_user_question` tool)
- **Source dispatch**: must handle BOTH internal (Notion + Slack history) AND external (web + Korean public DBs); Claude infers intent and routes per-request
- **Output format**: `.hwp` (Korean enterprise/government standard); delegate generation to `propose` + `hwpx-core` skills rather than reimplement
- **Language**: Korean-first for all user-facing strings, prompts, and generated proposal text
- **Speed target**: ≤30 min wall-clock from RFP intake → `.hwp` draft delivered (vs. 4–8 hour baseline)
- **Schema-agnosticism preserved**: no rigid Notion property schemas; bot adapts to whatever exists (per `feedback_schema_agnostic_notion_preference` memory)
- **Scale**: ≤10 users at TheKIE DX Center

## Non-Goals

- NOT a scheduled curator — no Friday digests, no daily project summaries (rejected in this session's KB-capture pivot)
- NOT a substitute for human review — bot produces first drafts; users edit before submission
- NOT a Notion DB designer — bot writes to whatever DBs exist; doesn't propose new structures
- NOT a PPTX/Word generator in v1 — only HWP is in scope
- NOT multi-tenant — designed for TheKIE DX; no per-tenant isolation
- NOT a replacement for `propose` / `hwpx-core` — the bot ORCHESTRATES these skills, doesn't reimplement them
- NOT a real-time monitor of external sources — external search is invoked per request, not continuously

## Acceptance Criteria

- [ ] User uploads or pastes a Korean RFP (text or `.hwp` file) in a Slack DM with kimbiseo; bot acknowledges within 3 seconds
- [ ] Bot extracts key fields from the RFP: deadline, target agency, scope, evaluation criteria, budget range (where present)
- [ ] Bot asks 2–3 clarifying questions (e.g., "어떤 접근 방향?", "이전 제안 경험 있는 프로젝트?") and waits for user reply via `ask_user_question` short-circuit
- [ ] Bot retrieves relevant Notion KB context: past proposals, competitor info on the procuring agency, related TheKIE projects
- [ ] Bot retrieves relevant Slack thread history (past discussions of similar proposals/competitors/agencies)
- [ ] Bot searches external sources: web (Anthropic `web_search` tool OR Exa SDK) and Korean public DBs (data.go.kr, KISTEP, NIA — adapters TBD by available APIs)
- [ ] Bot composes a structured intake document matching the `propose` skill's input format (target tender + company deck + domain references)
- [ ] Bot invokes the `propose` skill which produces a `.hwp` file via `hwpx-core`
- [ ] Bot uploads the `.hwp` file to the Slack thread AND creates a Notion page that references the draft for later retrieval
- [ ] **Wall-clock from RFP intake to `.hwp` delivered: ≤30 min** (measured on representative test RFPs)
- [ ] User can open the `.hwp` directly in HanWord/한컴오피스 and start editing immediately — bot's output is a starting draft, not the final version

## Assumptions Exposed & Resolved

| Assumption | Challenge (Round) | Resolution |
|---|---|---|
| One workflow is the MVP, others are follow-ups | Q1: pick a spine | All three are layered/interdependent — pipeline architecture, not 3 separate MVPs |
| All-on-demand triggering is fine (consistent with earlier "no Friday cycle") | Q2: confirm trigger model | Confirmed — fully reactive bot |
| Bot writes autonomously immediately | Q3: autonomy bar | Bot asks 2–3 clarifying questions first, then writes autonomously |
| Sources are unbounded ("anywhere") | Q4 Contrarian: external vs internal primacy | BOTH equally — Claude infers per-request which mode |
| Success is loosely "useful" | Q5: concrete demo outcome | Speed: <30 min proposal draft (measurable) |
| External sources could be deferred to v2 | Q6 Simplifier: internal-only v1 | NO — external is essential to the <30 min target; cannot defer |
| Output format is markdown / docs | Q7: format choice | HWP — Korean enterprise standard; existing skills handle this |
| <30 min is vague about boundaries | Q8: speed measurement | From RFP intake → `.hwp` ready for editing; baseline 4–8 hours |

## Technical Context

### Brownfield codebase (at commit `6b5345e`)

**Bot architecture:**
- Slack Bolt (Socket Mode) at [app.py](app.py)
- Anthropic Claude agent loop at [services/agent.py](services/agent.py); model `claude-sonnet-4-5`, max 8 iterations
- Schema-agnostic Notion tools at [services/notion.py](services/notion.py)
- Thread-keyed in-memory history (`THREAD_HISTORY: dict[str, list[dict]]`)
- Cross-thread memory: designed but deferred (see `project_kimbiseo_memory_layer_design_deferred` memory)

**Current 8 tools:** `notion_search`, `notion_read_page`, `notion_create_page`, `notion_append_blocks`, `notion_query_database`, `notion_update_page_properties`, `g2b_search_bids`, `ask_user_question`.

**Existing skills (delegatable):**
- `hwpx-core` — HWPX XML-first authoring with script-based build pipelines (handles section0.xml/header.xml deterministically)
- `propose` — Korean consulting/RFP-response proposal generator from PPTX deck + HWP tender + PDF references

### Missing capabilities (must be added)

| Capability | Implementation note |
|---|---|
| Web search | Use Anthropic Claude's native `web_search` tool (in tool_use API) — no extra service required. Alternative: Exa Python SDK with `EXA_API_KEY` |
| Slack thread history search | Slack API `conversations.history` + `conversations.replies`; consider Slack `search.messages` (requires app-level token) |
| Korean public DB adapters beyond g2b | KISTEP / NIA / 정부24 — depends on per-API availability. Start with whatever data.go.kr endpoints cover; expand as needed |
| RFP file ingestion (.hwp upload) | Slack file_share event handler; bot downloads attached file; pass to `hwpx-core` for parsing |
| Skill invocation from inside the bot | Slash skills are designed for slash-command interaction. Need to expose `propose` and `hwpx-core` as callable functions OR run them out-of-band via a sub-process. Architectural decision deferred to planning. |
| HWP file upload back to Slack | Slack API `files.upload_v2` |

### Notion environment

- Integration: `LUA_KIM` (after deprecated `kimbiseo` integration)
- Per-data-source ACL asymmetry documented (see `reference_notion_api_data_sources_quirks` memory) — bot must use `data_sources.query` not `databases.query`

## Ontology (Key Entities)

| Entity | Type | Fields | Relationships |
|---|---|---|---|
| **RFP / Tender** | external input | source URL or .hwp file, deadline, agency, scope text, evaluation criteria, budget | input to bot pipeline; consumed by `propose` skill |
| **경쟁사 / 아이템** | KB record (Notion) | name, 제품/서비스, 강점, 약점, 출처 URLs, last reviewed | feeds proposal context; populated by workflow 1 |
| **정부 과제** | KB record (Notion) | source, deadline, fit score, summary, requirements | feeds proposal context; populated by workflow 2 |
| **제안서 draft** | generative output (.hwp) | sections matching RFP structure (개요, 추진 배경, 추진 방안, 일정, 예산, 기대 효과 etc.) | produced by `propose` skill from intake |
| **Notion KB** | shared substrate | freeform — schema-agnostic | written-to by workflows 1+2; read-from by workflow 3 |
| **Slack thread history** | retrieval source | past conversation summaries, decision logs | retrieval source for workflow 3 |

## Ontology Convergence

| Round | Entity Count | New | Changed | Stable | Stability Ratio | Note |
|---|---|---|---|---|---|---|
| 1 | 4 | 4 | 0 | 0 | N/A | First round — all new |
| 2 | 4 | 0 | 0 | 4 | 100% | Trigger model — no new entities |
| 3 | 4 | 0 | 0 | 4 | 100% | Autonomy bar — no new entities |
| 4 | 4 | 0 | 0 | 4 | 100% | Contrarian source-primacy — domain locked |
| 5 | 4 | 0 | 0 | 4 | 100% | Success criteria — speed metric added but no new entities |
| 6 | 4 | 0 | 0 | 4 | 100% | Simplifier — external requirement confirmed |
| 7 | 5 | 1 | 0 | 4 | 80% | HWP format → RFP/Tender entity surfaced |
| 8 | 6 | 1 | 0 | 5 | 83% | Speed boundary → Slack thread history surfaced |

**Reading:** rounds 1–6 the domain language was fully locked (4 entities). Rounds 7–8 added 2 entities (RFP, Slack history) as the pipeline boundary became explicit — healthy expansion, not churn.

## Interview Transcript

<details>
<summary>Full Q&A (8 rounds)</summary>

### Round 1 | Goal Clarity | Ambiguity 68% → 61%
**Q:** Among 경쟁사 발굴 / 정부 과제 검색 / 제안서 초안 — which ONE is the MVP spine?
**A:** All three are equal — must build layered.

### Round 2 | Constraint Clarity | Ambiguity 61% → 56%
**Q:** How does each stage of the pipeline get triggered?
**A:** All on-demand (user invokes each).

### Round 3 | Goal Clarity | Ambiguity 56% → 50%
**Q:** When user invokes a workflow, what's the ideal outcome after one round-trip?
**A:** Bot asks 2–3 clarifying questions first, then autonomously writes.

### Round 4 | Contrarian Mode → Goal Clarity | Ambiguity 50% → 48%
**Q:** What if external discovery is the edge case, not the default? Bot's primary job structuring scattered internal info?
**A:** Both equally, depends on intent.

### Round 5 | Success Criteria | Ambiguity 48% → 35%
**Q:** What ONE outcome makes your boss say "와, 이거 대박이네"?
**A:** Speed: proposal draft in <30 min.

### Round 6 | Simplifier Mode → Goal Clarity | Ambiguity 35% → 30%
**Q:** What if v1 was internal-sources-only, external deferred to v2?
**A:** No — external is essential to <30min.

### Round 7 | Constraint Clarity | Ambiguity 30% → 23%
**Q:** Output format for the proposal draft — Markdown / Word / HWP / PPT?
**A:** HWP (Korean enterprise standard).

### Round 8 | Success Criteria | Ambiguity 23% → 16.5%
**Q:** What's <30 min measured from and to? Baseline?
**A:** From RFP intake to `.hwp` draft ready for editing. Baseline 4–8 hours.

</details>

## Next steps

Per the deep-interview skill's Execution Bridge, the user should pick one of:
1. Ralplan → Autopilot (3-stage pipeline — recommended for max quality)
2. Autopilot only (skip ralplan)
3. Ralph (persistence loop with verification)
4. Team (parallel agents)
5. Refine further

Given the bot is already running schema-agnostic at commit `6b5345e` and the scope is meaningful (new tools + skill orchestration + HWP pipeline), **ralplan → autopilot** is the recommended path. But the user may prefer to bite off a smaller v1 first (e.g., just the proposal-drafting workflow 3 against existing KB content) to validate the speed metric before building external-research infra.
