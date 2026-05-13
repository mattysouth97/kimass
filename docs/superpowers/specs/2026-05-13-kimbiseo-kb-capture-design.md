# 김비서 — Knowledge-Base Capture: Project-State Synthesis

**Spec date:** 2026-05-13
**Status:** Draft, pending user review
**Project root:** `c:\Users\Nam\Desktop\Slack-App\`
**Predecessor spec:** [2026-05-11-kimbiseo-notion-design.md](2026-05-11-kimbiseo-notion-design.md) (foundation — read first)
**Strategic context:** [docs/superpowers/roadmap/2026-05-11-usability-roadmap.md](../roadmap/2026-05-11-usability-roadmap.md) (5-lever framework)
**Brainstorming WIP:** [docs/superpowers/brainstorm/2026-05-13-kimbiseo-kb-capture-WIP.md](../brainstorm/2026-05-13-kimbiseo-kb-capture-WIP.md) (decisions trail)

---

## 1. Goal

Extend 김비서 with a **project-state capture workflow** that turns scattered information across TheKIE staff into a single Notion database where:

1. **Depth layer** — every active project has ONE always-current Notion page, synthesized weekly from the 담당자 + any contributor's input.
2. **Breadth layer** — leadership has a portfolio view (native Notion DB views) showing all active projects' state, health, and ownership — automatically rolling up from the depth layer at zero synthesis cost.

The bot is the editorial workflow: it prompts owners, collects contributions, drafts synthesis, and writes to Notion under controlled approval gates. Humans curate; the bot accelerates.

This addresses **Lever 3 (capture flywheel)** from the 5-lever roadmap — the highest impact-per-day-of-work for an internal KB at TheKIE's scale, because the KB cannot grow until departments are actively producing content.

---

## 2. Scope

### 2.1 In scope

- A `프로젝트` Notion database with 12 properties, 6 native views, and a body-section template.
- Weekly Friday DM cycle that prompts each 담당자 for project updates.
- On-demand triggers (@mention + DM) for ad-hoc submissions, full syncs, and read-only queries.
- A Friday 17:00 KST portfolio digest posted to a configurable Slack channel.
- Seven new tools exposed to Claude (Notion property update + body section operations + outbound Slack DM/channel posts).
- Three new files (`services/slack.py`, `services/projects.py`, `services/scheduler.py`) and one new listener (`listeners/approvals.py`).
- A Phase 0 bootstrap script (`scripts/setup_projects_db.py`) that programmatically creates the database, properties, and views.
- Block Kit button-based approval UX for body-section commits.
- Bot-state divergence detection (owner manual overrides in Notion are respected, not clobbered).

### 2.2 Out of scope (this spec — see Section 8 for full list)

- Discovery improvements (semantic search, cross-doc reasoning) → future "discovery" spec.
- KB taxonomy / governance / RBAC → future "structure" spec.
- Continuous Slack channel watching.
- Meeting recap workflow.
- Action-item extraction with dedicated DB.
- Auto-archival of completed projects.
- Escalation DMs to managers.
- Production state migration (Redis) — carries forward from May 11 Phase 4.
- HTTP transport — carries forward from May 11 Phase 6.

### 2.3 Carry-over from May 11 spec

The May 11 spec's architecture, non-goals, and configuration model remain authoritative unless this spec explicitly overrides. The one explicit override: the **"no generic update any block"** safety boundary is partially relaxed — typed property updates and heading-scoped section replacement are now allowed, with snapshot-and-restore mitigation (Section 6).

---

## 3. Architecture

### 3.1 The 프로젝트 Notion database

Twelve properties, organized by who owns the value over the project's lifetime.

| # | Property | Type | Owner | Values / notes |
|---|---|---|---|---|
| 1 | **제목** | title | human | Unique project name. Set at creation. |
| 2 | **한 줄 설명** | rich_text | human | 1-sentence "what is this project." Shown in card/gallery views. |
| 3 | **담당자** | people (single) | human | Receives Friday DM prompts. Final curator. |
| 4 | **부서** | select | human | `디지털플랫폼센터` / `사업개발` / `영업` / `경영지원` / `R&D`. Filter dimension in portfolio views. |
| 5 | **시작일** | date | human | Drives Timeline view. |
| 6 | **목표 완료일** | date | human | Drives Timeline view + overdue detection. |
| 7 | **마일스톤** | rich_text | human | Free-form major milestones. Bot may suggest progress notes; owner finalizes. |
| 8 | **단계** | select | **bot** | `🟢 진행 중` / `🟡 보류` / `✅ 완료` / `❌ 중단` — lifecycle. Bot infers from owner's curated reply; owner can override in Notion (override is sticky — Section 7). |
| 9 | **진행상황** | select | **bot** | `🟢 정상` / `🟡 지연` / `🔴 위험` — on-track indicator (orthogonal to 단계). Bot infers from curated input + schedule slip. Owner override sticky. |
| 10 | **마지막 업데이트** | date | **bot** | Set to today() at every successful sync. Drives stale-detection alerts. |
| 11 | **기여자** | people (multi) | **bot** | Auto-populated from anyone whose submission the owner accepted that week. Self-grows over time. |
| 12 | **의존 프로젝트** | relation → `프로젝트` DB | **bot** | Inferred from cross-mentions in curated updates (e.g., "Lucia에 의존"). Best-effort NLP; owner can manually edit. |

**Property ownership summary:** 7 human, 5 bot.
**Sustainability target:** owner touches the page once at creation + ~5 minutes Friday for curation. Bot handles the rest.

### 3.2 Per-project page body structure

Each page has 5 body sections below the property block. Section boundaries are identified by heading text (load-bearing — see safety note below).

| # | Heading | Owner | Operation | Purpose |
|---|---|---|---|---|
| 1 | `## 📋 현황 요약` | **bot** | rewrite weekly (approval-gated) | 1-2 paragraphs: project's current state in 15-second read. |
| 2 | `## 📥 이번 주 받은 업데이트` | **bot** | append during week, clear on Friday | Anyone-submitted updates with attribution: `>>> [@user, M/D HH:MM] 본문`. Owner reads before curating. |
| 3 | `## 📝 업데이트 로그` | **bot** | append-only (immutable history) | Permanent dated entries. Each Friday adds a synthesized summary + contributor list. Audit trail. |
| 4 | `## 🎯 마일스톤` | **human** | bot reads, never writes | Mirrors `마일스톤` property for scrollable display. |
| 5 | `## 💡 메모 / 자유 영역` | **human** | bot never touches | Owner's freeform space. Bot treats as inviolate. |

**Heading-text-as-contract** (warning auto-added to each page by the migration script):

> ⚠ **주의**: 위 5개 섹션의 제목 (이모지 포함)을 수정하면 봇이 해당 섹션을 찾지 못합니다. `💡` 영역 안에서는 자유롭게 편집하세요.

**First-touch migration** (for existing pages without these sections):

1. Scan body for required headings.
2. Prepend missing sections at the top with placeholder content.
3. Wrap any pre-existing body under `## 📚 기존 내용 (마이그레이션 전)` at the bottom.
4. Friday DM includes a note: "기존 페이지 내용을 📚 섹션으로 옮겼습니다. 확인 후 정리해주세요."

### 3.3 Friday DM workflow (scheduled, primary cadence)

```
Friday 16:00 KST  ─── APScheduler fires _friday_cycle()
       ▼
Query 프로젝트 DB: WHERE 단계 IN (진행 중, 보류) AND 마지막 업데이트 < (today - 5 days)
       ▼
Group by 담당자.id; compose ONE consolidated DM per owner
       ▼
Bot ──DM──► 김민수: "이번 주 업데이트 요청드립니다.
              ▸ 프로젝트 Lucia (🟢 진행 중 / 🟢 정상)
                · 받은 업데이트 2건: @박지영(블록체인), @이수민(MRV)
                · 지난 주: '계약 협상 마무리 단계'
                · 1) 이번 주 진전? 2) 막힌 부분? 3) 다음 주 계획? 4) 단계/진행상황 변경?
              ▸ 프로젝트 BEMS 통합 (🟡 보류 / 🔴 위험) ..."
       ▼
Owner ──reply──► (free-form Korean, per-project)
       ▼
Bot synthesizes per project:
  - Property updates: 단계, 진행상황, 마지막 업데이트, 기여자, 의존 프로젝트 → write direct
  - Body drafts: 현황 요약 (new para), 업데이트 로그 (new entry) → queue for approval
       ▼
Bot ──Block Kit DM──► "초안 검토 부탁드립니다.
                       [Lucia 현황 요약 미리보기]
                       [기존 현황 요약 스냅샷 — 복구용]
                       [✅ 승인] [✏️ 수정] [⏭ 스킵]"
       ▼ (button pressed)
Block Kit handler (listeners/approvals.py) — deterministic, no Claude:
  ✅ → Write body sections + clear 받은 업데이트 + confirm with page URL
  ✏️ → Open edit thread; owner sends revised draft; bot rewrites then commits
  ⏭ → Leave page untouched; do NOT mark 위험 (legitimate skip)
       ▼
Bot ──DM──► "Lucia 업데이트 완료: <https://notion.so/...|페이지 링크>"
```

**No-response fallback**: if owner hasn't replied by Sunday 23:59 KST: leave page untouched, set `진행상황 = 🔴 위험`. Surface in next Friday's DM as "지난 주 응답 없음 (N주 누적)."

**Friday 17:00 KST digest** (one hour after individual DMs, configurable channel via `KIMBISEO_DIGEST_CHANNEL`):

```
📊 이번 주 프로젝트 현황 (2026-05-16)
━━━━━━━━━━━━━━━━━━━━━━━━━━━
총 12개 활성 프로젝트
  🟢 정상: 9
  🟡 지연: 2   ← Lucia (계약 협상 지연), BEMS 통합 (인력 부족)
  🔴 위험: 1   ← FEMS 신규 사업 (응답 없음 2주)

📈 전체 보기: <https://notion.so/...|프로젝트 포트폴리오>
```

Skipped entirely if `KIMBISEO_DIGEST_CHANNEL` env var is unset.

### 3.4 On-demand workflow

Three flows, all triggered by Slack @mention or DM to the bot. Claude classifies intent via the existing agent loop ([services/agent.py](../../../services/agent.py)) — no keyword grammar.

| Flow | Example trigger | Auth | Effect |
|---|---|---|---|
| **A. Submit update** | "@김비서 프로젝트 Lucia에 이번 주 블록체인 통합 마무리했어요" | Anyone in TheKIE | Appends to `## 📥 이번 주 받은 업데이트` with attribution. No prop changes, no synthesis. |
| **B. Trigger full sync** | "@김비서 프로젝트 Lucia 업데이트해줘" (from 담당자) | **담당자 only** | Runs Friday-style flow ad-hoc for one project. Bot DMs the 4 questions; owner replies; standard draft + approval cycle. |
| **C. Read-only query** | "@김비서 프로젝트 Lucia 어떻게 돼가?" | Anyone in TheKIE | Bot reads page, returns Korean brief: 현황 요약 + 단계 + 진행상황 + 마지막 업데이트 + URL. No writes. |

**System-prompt addendum** (instructs Claude):

- When intent is unclear, default to Flow C (read-only). Safe.
- Require explicit "업데이트 / 동기화 / sync" keywords or context for Flow B.
- Detect "@user said X about project Y" patterns as Flow A.
- For Flow B, verify `user_id == project.담당자.id`; reject with friendly Korean message if not.

**Friday/on-demand interaction**: Friday cycle skips projects with `마지막 업데이트 < (today - 5 days)`. The 5-day window is the natural Friday-to-Friday cadence — recent on-demand syncs don't trigger duplicate DMs. Surface in the consolidated DM: "이번 주 N개 프로젝트 중 M개는 최근 동기화되어 제외했습니다."

### 3.5 Portfolio view (breadth layer)

The breadth layer is **native Notion DB views**, not bot-synthesized markdown. Six views configured in Phase 0:

| # | View name | Type | Filter | Group / Sort | Use case |
|---|---|---|---|---|---|
| 1 | **현재 진행** | Board | `단계 ∈ {진행 중, 보류}` | Group by `단계` | Default landing view. Cards show 진행상황, 담당자, 마지막 업데이트. |
| 2 | **부서별** | Table | none | Group by `부서` | What's each department doing. |
| 3 | **타임라인** | Timeline | `단계 ≠ 중단` | Span: 시작일 → 목표 완료일 | Gantt-style milestone view. |
| 4 | **주의 필요** | Table | `진행상황 ∈ {🟡, 🔴}` | Sort by `진행상황` desc | Leadership triage. |
| 5 | **오래된** | Table | `마지막 업데이트 < (today - 14d)` AND `단계 = 진행 중` | Sort by `마지막 업데이트` asc | KB hygiene; pages going stale. |
| 6 | **내 프로젝트** | Table | `담당자 = me` | Sort by `목표 완료일` asc | Per-user view (Notion's `me` filter). |

Views are configured once at Phase 0 and never touched by the bot.

---

## 4. New tool surface

### 4.1 Tools exposed to Claude (added to [prompts/tools.py](../../../prompts/tools.py))

| Tool name | Inputs | Returns | Module |
|---|---|---|---|
| `notion_db_query_projects` | `filter: dict` (Notion filter), `limit: int=10` | `list[{id, 제목, 단계, 진행상황, 담당자, 마지막 업데이트, url}]` | services/notion.py |
| `notion_update_project_properties` | `page_id: str`, `props: dict` (subset of: 단계 / 진행상황 / 마지막 업데이트 / 기여자 / 의존 프로젝트) | `{updated_props: list[str], overridden_skipped: list[str]}` | services/notion.py |
| `notion_replace_body_section` | `page_id: str`, `heading_text: str`, `new_markdown: str` | `{replaced_block_count: int, snapshot: list[str]}` — snapshot = markdown of deleted blocks, for paste-back recovery | services/notion.py |
| `notion_append_to_section` | `page_id: str`, `heading_text: str`, `markdown: str` | `{appended_block_count: int}` | services/notion.py |
| `notion_clear_section` | `page_id: str`, `heading_text: str` | `{cleared_block_count: int, snapshot: list[str]}` | services/notion.py |
| `slack_send_dm` | `user_id: str`, `text: str`, `blocks: list \| None` | `{ts: str, channel: str}` | services/slack.py (new) |
| `slack_post_to_channel` | `channel: str`, `text: str`, `blocks: list \| None` | `{ts: str}` | services/slack.py (new) |

### 4.2 Internal modules (NOT tools — agent-loop-internal code)

| Module | Responsibility |
|---|---|
| **services/scheduler.py** (new) | APScheduler setup; registers `_friday_cycle` (Fri 16:00 KST) and `_friday_digest` (Fri 17:00 KST). Started from `app.py`. |
| **services/projects.py** (new) | Business logic: `find_project_by_name`, `run_friday_cycle`, `submit_update`, `trigger_sync`, `post_weekly_digest`, `safe_update_property` (override detection). Composes tools above. |
| **listeners/approvals.py** (new) | Block Kit `app.action()` handlers for `✅` / `✏️` / `⏭` buttons. Deterministic dispatch — does NOT go through Claude (button latency budget < 3s; Claude round-trip is too slow). |
| **listeners/assistant.py** (modified) | Recognize on-demand triggers (Flows A/B/C from §3.4) and route through `services/projects.py`. |

### 4.3 File map (deltas to current repo)

```
services/
├── notion.py           [MODIFY: add 5 new functions]
├── slack.py            [NEW: 2 outbound functions]
├── projects.py         [NEW: project-flow business logic + override detection]
├── scheduler.py        [NEW: APScheduler setup + job registration]
└── agent.py            [MODIFY: extend _TOOL_DISPATCH with 7 new entries]

listeners/
├── assistant.py        [MODIFY: route on-demand triggers]
└── approvals.py        [NEW: Block Kit button handlers]

prompts/
├── tools.py            [MODIFY: add 7 new tool schemas]
└── system_kr.py        [MODIFY: add KB-workflow instructions to system prompt]

scripts/
└── setup_projects_db.py [NEW: Phase 0 bootstrap — creates DB, properties, views]

app.py                  [MODIFY: start scheduler at boot, register approvals handler]

requirements.txt        [MODIFY: add apscheduler>=3.10.0]

.env                    [MODIFY: add NOTION_PROJECTS_DB_ID, NOTION_PROJECTS_PARENT_PAGE_ID, KIMBISEO_DIGEST_CHANNEL (optional)]
```

### 4.4 Safety: deviation from May 11 spec

| May 11 boundary | This spec |
|---|---|
| "No generic update any block in any page" | **Relaxed in controlled form**: typed property updates (low risk — Notion API validates) AND body-section replacement scoped to named headings (medium risk — mitigated by snapshot-and-restore: bot DMs the deleted markdown to owner as part of approval message; paste-back recovery is one click) |
| "Append-only writes" | Still the default — `notion_append_blocks` and `notion_append_to_section` are the primary write tools; replacement is opt-in per operation. |

---

## 5. Edge cases and stale handling

General principle: **degrade gracefully, never auto-decide on behalf of humans for things that matter (단계 transitions, ownership)**.

| # | Scenario | Bot behavior |
|---|---|---|
| 1 | Page stale > 14 days | `진행상황 = 🔴` auto-set; surfaced in "오래된" view + Friday digest. **No 단계 transition.** Next Friday DM shows "지난 N주 응답 없음". |
| 2 | Owner manually overrides property in Notion | `safe_update_property` reads current value before write. If `current != last_bot_write AND current != new_value`, log `override_detected` and SKIP the write. Other properties write normally. |
| 3 | Project page deleted while bot tracks it | Notion API 404. Log warning; remove from active set for this cycle; surface in digest: `⚠ 프로젝트 X: 페이지를 찾을 수 없음`. Don't crash. |
| 4 | 담당자 changes (human edits in Notion) | Picked up automatically next Friday via `notion_db_query_projects`. No special handling. |
| 5 | Two contributors submit contradicting updates | Both land in `## 📥 이번 주 받은 업데이트` with attribution. Bot does NOT reconcile. Owner curates. |
| 6 | Notion 429 rate limit | Exponential backoff (1s, 2s, 4s; max 3 retries). After exhaustion: log + abandon that one request; continue cycle. |
| 7 | Slack DM rate limit | Inter-DM sleep of 1s in Friday batch loop. |
| 8 | Phase 0 not configured / DB missing | Fail fast at boot ([app.py](../../../app.py) startup check). Error: `프로젝트 데이터베이스를 찾을 수 없습니다. scripts/setup_projects_db.py를 실행하세요.` |
| 9 | Property inconsistency (단계=완료 + 진행상황=🔴) | Bot detects on read; logs warning. Surfaces in digest: `⚠ 데이터 불일치: 프로젝트 X (완료 + 위험)`. **No auto-correction.** |
| 10 | Owner unresponsive 4+ weeks | Same as #1. No escalation. Spec explicitly **does not** auto-DM managers or auto-archive. Surfaced only in views + digest. |

### 5.1 Override-detection algorithm

```python
# services/projects.py
def safe_update_property(page_id, prop_name, new_value, bot_state):
    current = notion.read_property(page_id, prop_name)
    last_bot_write = bot_state.get((page_id, prop_name))
    if current != last_bot_write and current != new_value:
        log.info(f"override_detected: {page_id}.{prop_name} = {current!r}, skipping bot write")
        return False    # human overrode since last bot write
    notion.update_property(page_id, prop_name, new_value)
    bot_state[(page_id, prop_name)] = new_value
    return True
```

`bot_state` lives in the same in-memory dict that holds `PENDING_APPROVALS` (see §6.2). Survives process lifetime; resets on restart (deliberate — Redis migration deferred per May 11 Phase 4).

---

## 6. Configuration, state, and scheduling

### 6.1 New environment variables

| Variable | Purpose | Required? |
|---|---|---|
| `NOTION_PROJECTS_DB_ID` | UUID of the 프로젝트 database created by Phase 0 script | Yes — bot fails fast at boot if missing |
| `NOTION_PROJECTS_PARENT_PAGE_ID` | Parent page where the DB lives (used by bootstrap script only) | Required only when running `scripts/setup_projects_db.py` |
| `KIMBISEO_DIGEST_CHANNEL` | Slack channel for Friday digest (e.g., `#projects-weekly`) | Optional — digest is skipped if unset |

`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `ANTHROPIC_API_KEY`, `NOTION_API_KEY` carry forward from May 11 spec.

### 6.2 In-process state (PoC; Redis migration per May 11 Phase 4)

| State key | Shape | Lifetime |
|---|---|---|
| `THREAD_HISTORY` (existing) | `dict[thread_ts, list[message]]` | Process lifetime |
| `PENDING_APPROVALS` (new) | `dict[(owner_id, project_id), draft_state]` | Process lifetime; cleared after ✅/✏️/⏭ |
| `BOT_PROPERTY_STATE` (new) | `dict[(page_id, prop_name), last_written_value]` | Process lifetime; used by override detection |

All three are module-level dicts; Redis migration replaces them with a unified Redis JSON client. Same API surface; only storage backend changes.

### 6.3 Scheduling

APScheduler `BackgroundScheduler` started in [app.py](../../../app.py) before `SocketModeHandler.start()`. Two cron jobs:

```python
sched.add_job(_friday_cycle,  CronTrigger(day_of_week='fri', hour=16, minute=0, timezone='Asia/Seoul'))
sched.add_job(_friday_digest, CronTrigger(day_of_week='fri', hour=17, minute=0, timezone='Asia/Seoul'))
```

**Known limitation (deliberate)**: if the bot is offline at the trigger time (laptop sleep, restart), the job is silently missed. No catch-up. Production migration (server + systemd) fixes the availability gap; PoC tolerates.

---

## 7. Phase 0 setup (one-time, human-triggered)

The bootstrap script `scripts/setup_projects_db.py`:

1. Reads `NOTION_API_KEY` and `NOTION_PROJECTS_PARENT_PAGE_ID` from `.env`.
2. Calls Notion API `POST /v1/databases` with the schema from §3.1 (12 properties).
3. Configures the 6 views from §3.5.
4. Outputs the new database's UUID; user copies into `.env` as `NOTION_PROJECTS_DB_ID`.
5. Optionally creates 2-3 seed projects for testing.

Manual Phase-0 step (one time, after running the script):

1. In Notion, open the new database → ••• → **Connections** → add the `kimbiseo` integration with Read, Update, Insert permissions.
2. Verify by running `python -m services.projects --health-check` (small utility the spec mandates) — exits 0 if everything is reachable.

---

## 8. Non-goals

### 8.1 Permanent non-goals (not on any future roadmap)

| Item | Why not |
|---|---|
| Generic "edit any block in any page" tool | May 11 safety boundary; body updates remain scoped to typed properties, named-heading sections, or append-only logs. |
| Auto-transition of 단계 (e.g., bot moves to 중단 after inactivity) | Trust failure mode. Owner decisions stay owner decisions. Bot signals via 진행상황 only. |
| Bot DMing managers / escalation paths | Policy decision, not bot decision. |
| Auto-merging contradicting contributor updates | Bot is not authoritative over project narrative. Owner curates. |

### 8.2 Deferred to future specs

| Item | Future-spec hint |
|---|---|
| Semantic search over project pages and Notion KB | "Discovery" spec (roadmap F). |
| Cross-project synthesis ("all decisions about Lucia last quarter") | "Discovery" spec. |
| KB taxonomy + tagging governance | "Structure" spec. |
| Per-user read permissions | RBAC spec + roadmap M (personalization). |
| Audit logging of all tool calls | May 11 Phase 5; carry forward. |
| Slash command triggers (`/kim-update lucia`) | Section 4 alternative; adds discoverability. Not blocking. |
| Continuous Slack channel watching | Q7 alternative — bigger than this spec by itself. |
| Meeting recap workflow | Roadmap A variant; natural follow-on if a transcript source appears. |
| Action-item extraction with 작업 DB | Roadmap H; composes on top of this spec. |
| Auto-archive of completed projects | Section 7 punt; future small spec. |
| Production state migration to Redis/Postgres | May 11 Phase 4; carry forward. |
| HTTP transport (Socket Mode → SlackRequestHandler) | May 11 Phase 6; carry forward. |

---

## 9. Validation scenarios

The May 11 spec's six tests stay. Add five more.

### Test 7: Phase 0 bootstrap

Run `python scripts/setup_projects_db.py` → database appears in Notion with 12 properties and 6 views; UUID printed to stdout.

### Test 8: Friday cycle with one project

Seed a project. Manually call `services.projects.run_friday_cycle()` (bypass scheduler). Owner receives consolidated DM. Reply with a Korean update. Verify:

- Property writes succeed (단계, 진행상황, 마지막 업데이트).
- Approval DM arrives with ✅/✏️/⏭ buttons.
- Click ✅ → `현황 요약` section is rewritten, `업데이트 로그` gets new entry, `받은 업데이트` is cleared.
- Confirmation DM contains page URL.

### Test 9: On-demand submit (Flow A)

A non-담당자 user types `@김비서 프로젝트 Lucia에 이번 주 X 진행했습니다`. Verify:

- `## 📥 이번 주 받은 업데이트` gets the attributed line.
- No property changes.
- Bot reply confirms submission.

### Test 10: On-demand read (Flow C)

Any user types `@김비서 프로젝트 Lucia 어떻게 돼가?`. Verify:

- Bot returns Korean brief with 현황 요약 + 단계 + 진행상황 + 마지막 업데이트 + URL.
- No writes.

### Test 11: Override stickiness (Edge case 2)

After a successful Friday sync that set `진행상황 = 🟢`, manually edit `진행상황 = 🔴` in Notion. Trigger another sync that wants to write `진행상황 = 🟢`. Verify:

- Log emits `override_detected`.
- 진행상황 in Notion remains `🔴`.
- Other properties (마지막 업데이트, 단계) still update normally.

---

## 10. Open questions / known limitations

- **Body-section regex robustness** — the section-finder relies on heading text. Test 8 implicitly validates the happy path; edge cases (similar heading text in 메모 section, emoji rendering differences across clients) need stress-testing during implementation.
- **Notion API quirks for `relation` properties** — creating a relation property in the bootstrap script requires the target DB to already exist. Script handles by creating without the relation first, then patching the relation in a second call.
- **Dependency inference NLP** — Claude detects `"X에 의존"` patterns in curated updates. False positives expected initially (mentions ≠ dependencies). Spec implementation should make this conservative: only auto-link when the language is explicit (`"~에 의존"`, `"~ 기반"`, `"~을 사용"`). Owner can manually edit.
- **Block Kit button TTL** — Slack interactive payloads expire after 30 days. PENDING_APPROVALS state should also expire; spec mandates a daily cleanup pass removing entries older than 7 days.
- **Friday digest channel permissions** — bot must be invited to `KIMBISEO_DIGEST_CHANNEL` or the post fails silently. Spec's health-check utility (§7) validates this at startup.

---

## 11. Deployment migration path

Carries forward unchanged from [2026-05-11-kimbiseo-notion-design.md §11](2026-05-11-kimbiseo-notion-design.md). Specifically:

- Socket Mode → HTTP transport: only [app.py](../../../app.py) entrypoint changes.
- In-memory state dicts (now 3 instead of 1) → Redis JSON adapter: drop-in replacement.
- No changes required to `listeners/`, `services/`, or `prompts/`.

One **addition** from this spec: APScheduler `BackgroundScheduler` runs inside the Python process. When migrating to multi-worker HTTP deployment, scheduler must run in **exactly one** worker (use a leader-election mechanism or run scheduler as a separate process). Not relevant for PoC single-process Socket Mode.

---

## Appendix A — Database schema (Python dict for bootstrap script)

```python
PROJECTS_DB_SCHEMA = {
    "title": [{"type": "text", "text": {"content": "프로젝트"}}],
    "properties": {
        "제목":            {"title": {}},
        "한 줄 설명":      {"rich_text": {}},
        "담당자":          {"people": {}},
        "부서":            {"select": {"options": [
            {"name": "디지털플랫폼센터", "color": "blue"},
            {"name": "사업개발",         "color": "green"},
            {"name": "영업",             "color": "orange"},
            {"name": "경영지원",         "color": "purple"},
            {"name": "R&D",              "color": "red"},
        ]}},
        "시작일":          {"date": {}},
        "목표 완료일":     {"date": {}},
        "마일스톤":        {"rich_text": {}},
        "단계":            {"select": {"options": [
            {"name": "🟢 진행 중", "color": "green"},
            {"name": "🟡 보류",    "color": "yellow"},
            {"name": "✅ 완료",    "color": "blue"},
            {"name": "❌ 중단",    "color": "red"},
        ]}},
        "진행상황":        {"select": {"options": [
            {"name": "🟢 정상", "color": "green"},
            {"name": "🟡 지연", "color": "yellow"},
            {"name": "🔴 위험", "color": "red"},
        ]}},
        "마지막 업데이트": {"date": {}},
        "기여자":          {"people": {}},
        "의존 프로젝트":   {"relation": {"database_id": "SELF", "single_property": {}}},
        #                  ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
        #                  bootstrap script substitutes the new DB's own UUID after creation
    },
}
```

## Appendix B — System prompt addendum

Appended to `SYSTEM_PROMPT_KR` in [prompts/system_kr.py](../../../prompts/system_kr.py):

```
TheKIE의 프로젝트 현황 워크플로우에 대해 알아두세요:

1. 프로젝트 DB: 모든 활성 프로젝트는 Notion '프로젝트' 데이터베이스에 있습니다.
   - 사용자가 특정 프로젝트의 현황·진행상황·업데이트를 물으면 notion_db_query_projects로 찾으세요.
   - 프로젝트 이름은 부분 일치도 허용합니다 (예: "Lucia" → "프로젝트 Lucia MRV").

2. 사용자 의도 분류:
   - 다른 사람의 작업을 보고 ("@박지영 ~했어요") → 업데이트 제출 (Flow A): notion_append_to_section "이번 주 받은 업데이트"
   - 본인의 프로젝트 동기화 요청 ("업데이트해줘", "sync") → 전체 동기화 (Flow B): 4가지 질문 후 ask_user_question
   - 현황 조회 ("어떻게 돼가?", "현재 상태?") → 읽기 전용 (Flow C): notion_read_page
   - 의도가 불분명하면 Flow C(읽기)를 기본으로 합니다.

3. Flow B (전체 동기화)는 담당자만 트리거 가능. 다른 사용자가 시도하면 정중하게 거절하고 Flow A 또는 Flow C를 제안하세요.

4. 프로젝트 페이지를 업데이트할 때:
   - 속성 변경 (단계 / 진행상황 / 마지막 업데이트 / 기여자 / 의존 프로젝트)은 notion_update_project_properties로 즉시 씁니다.
   - 본문 섹션 (현황 요약 / 업데이트 로그) 변경은 사용자 승인 후 notion_replace_body_section 또는 notion_append_to_section으로 씁니다.
   - 응답을 작성할 때 페이지 URL과 마지막 업데이트 일자를 항상 인용하세요 (출처 명시 규칙).

5. 의존 프로젝트 탐지: 사용자의 업데이트에 "~에 의존", "~ 기반", "~을 사용" 같은 명시적 표현이 있을 때만 의존 관계를 추론하세요. 단순 언급은 의존이 아닙니다.
```

---

## 12. Changelog

- **2026-05-13**: Initial draft. Brainstormed across 11 questions over two sessions (decisions trail in [docs/superpowers/brainstorm/2026-05-13-kimbiseo-kb-capture-WIP.md](../brainstorm/2026-05-13-kimbiseo-kb-capture-WIP.md)).
