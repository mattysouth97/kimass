# 김비서 Usability Roadmap — Knowledge Base & Productivity

**Date:** 2026-05-11
**Status:** Strategic menu; no implementation commitments
**Audience:** TheKIE Digital Platform Center team; future Claude sessions extending the bot
**Goal:** Improve internal knowledge base and accelerate work productivity and quality

This document captures candidate improvements to 김비서, organized by impact-per-day-of-work. It is not a commitment to build everything — it is a menu to choose from based on actual usage signal once the PoC has been in real use for a few weeks.

---

## Framework — the "Five Levers"

Internal-knowledge-base bots succeed or fail along five distinct levers. Mapping any potential feature onto these levers makes the "build vs. skip" decision concrete rather than vibes-based.

| # | Lever | What it means in practice |
|---|---|---|
| 1 | **Retrieval quality** | Finding the *right* page, not just any matching page. The difference between "search returned 6 results" and "this is the canonical answer." |
| 2 | **Citation & traceability** | Every answer points to its source with timestamp. Users can verify. Quality compounds when claims are verifiable. |
| 3 | **Capture flywheel** | Every useful conversation becomes a future-retrievable note. The KB *grows* from using the bot. |
| 4 | **Stale detection** | Knowing when info is outdated. Bad info from old pages is the #1 trust-killer. |
| 5 | **Productivity hooks** | Meetings, tasks, calendar. Meeting prep, action-item extraction, daily roll-ups. |

### Current state of the bot (as of 2026-05-11)

- ✅ Lever 1 — basic: Notion's keyword search via `notion_search`
- ✅ Lever 2 — basic: Citations encouraged in system prompt, but not enforced
- ❌ Lever 3 — minimal: `notion_create_page` and `notion_append_blocks` exist but no "save this thread" capture path
- ❌ Lever 4 — absent: No freshness markers, no stale-content warnings
- ❌ Lever 5 — absent: No calendar integration, no meeting prep, no action-item extraction

The current bot is conversational scaffolding. Pulling more levers is where it becomes indispensable.

---

## Tier 1 — Quick Wins (0.5–1 day each)

Highest impact-per-day. Each builds trust or starts a flywheel without architectural changes.

### A. Slack thread → Notion page ("save this thread")
**Lever:** 3 (capture flywheel)
**Effort:** ~1 day (~50 lines + 1 new tool)
**The feature:** User has a long Slack thread that decided something important. They type `@김비서 이 대화를 'Q1 EMS 의사결정' 페이지로 저장해줘` → bot fetches the thread via `conversations.replies` API, summarizes into structured Notion blocks, creates the page, posts the URL back.
**Why it matters:** Today, 90% of decisions made in Slack DM threads vanish — nobody remembers to write them up. This makes capture frictionless. The KB grows organically from the conversations that produced it.
**Implementation sketch:** New tool `save_thread_as_page(channel_id, thread_ts, parent_page_id, title)`. Uses Slack's `conversations.replies` API. ~50 lines.

### B. Page freshness in citations
**Lever:** 4 (stale detection)
**Effort:** 1 line of formatting + system-prompt nudge
**The feature:** When the bot quotes a Notion page, include `(마지막 수정: 2024-08-12 — 약 18개월 전)`. If older than 6 months, prefix with `⚠ 오래된 정보일 수 있습니다`.
**Why it matters:** Bad info from old pages is the #1 trust-killer for KB bots. This is the lowest-effort, highest-trust-payoff fix on the list.
**Implementation sketch:** Format `last_edited_time` in `read_page` response; add system-prompt rule to display it in citations.

### C. Multi-result disambiguation cards
**Lever:** 1 (retrieval quality)
**Effort:** Bot-side formatting only
**The feature:** When `notion_search` returns >1 page, instead of dumping a list, the bot replies with the top 3 with title + last-edited + one-sentence preview and asks "어떤 것을 보시겠어요? (1/2/3)". Uses the existing `ask_user_question` pattern.
**Why it matters:** The bot already has the data; surfacing it well dramatically improves "did I get the right page?" Pairs naturally with the clarification mechanism just added.
**Implementation sketch:** System-prompt rule to format multi-result responses. No new tools.

### D. "출처" footer on every grounded response
**Lever:** 2 (citation)
**Effort:** System prompt + post-process check
**The feature:** Every reply that used `notion_read_page` ends with `출처: [페이지 제목](url) (수정: YYYY-MM-DD)`. System-prompt enforced; listener checks compliance.
**Why it matters:** Users learn to trust answers when they can click through. Today citations are best-effort; making them mandatory builds the trust habit.
**Implementation sketch:** Strengthen system prompt + add a check in `listeners/assistant.py` that warns/regenerates if a tool-using turn has no URL in the reply.

### E. "Show your work" / debug mode
**Lever:** Trust + operability
**Effort:** ~30 lines
**The feature:** Slash command `/김비서-debug` toggles verbose mode where each tool call is shown to the user inline ("🔍 검색 중: 'EMS' → 5 결과 / 📄 페이지 읽는 중: Q2 로드맵 / ✍ 응답 작성 중"). Off by default.
**Why it matters:** Builds trust by showing the bot's reasoning. Also self-service debugging when something goes wrong — users don't have to ask an admin for logs.
**Implementation sketch:** Channel/user flag in a small state dict; when on, call `set_status` after each tool dispatch.

---

## Tier 2 — Strategic Features (2–5 days each)

Bigger investments that pull a lever transformatively.

### F. Semantic search over Notion (vector embeddings)
**Lever:** 1 (retrieval quality) — transformative
**Effort:** ~300 lines
**The feature:** Index all shared Notion pages into a vector DB (Pinecone / Postgres pgvector / Chroma). Search becomes "what does the user *mean*" not "what literal words did they type". A query like "에너지 절약 정책" finds pages titled "EMS 도입으로 인한 비용 절감" even without the keyword "절약 정책".
**Why it matters:** Notion's built-in search is keyword-based and often misses. This is the difference between "found something matching" and "found what I meant."
**Implementation sketch:** Nightly indexer that pulls all integration-accessible pages, chunks them, embeds via Voyage/OpenAI, stores in pgvector. New tool `notion_semantic_search(query, k=10)`. Hybrid search (keyword + semantic) typically outperforms either alone.

### G. Meeting prep tool
**Lever:** 5 (productivity hook) — highest leverage
**Effort:** ~200 lines
**The feature:** `@김비서 오후 3시 EMS 미팅 준비 도와줘` → bot reads Google Calendar event, finds related Notion pages (semantic search on title + attendees + recent edits), prepares a 1-page brief: "Last meeting decided X, open questions are Y, recent activity on this topic Z."
**Why it matters:** Most knowledge workers walk into meetings cold. This is the single highest-leverage feature for productivity — directly converts the KB into prep time saved.
**Implementation sketch:** Google Calendar API integration via OAuth, "compose brief" prompt template, depends on F (semantic search) for relevance.

### H. Action-item extraction
**Lever:** 5 (productivity hook)
**Effort:** ~100 lines + 1 Notion database
**The feature:** After a Slack thread or meeting note, `@김비서 이 스레드에서 액션 아이템 뽑아줘` → bot extracts a checklist of who-owes-what-by-when, saves to a Notion database, optionally posts back to thread.
**Why it matters:** Action items decided in Slack rarely make it to actual tracking systems. This closes the gap.
**Implementation sketch:** New tool `create_action_items(items: list[{owner, task, due}])` writing into a Notion database. User creates the database once.

### I. Auto-tagging / categorization
**Lever:** 1 (downstream retrieval)
**Effort:** ~150 lines
**The feature:** When `notion_create_page` runs, the bot suggests tags (via a Notion database property) by reading the content and matching against existing tags in the workspace. User can accept/edit.
**Why it matters:** Tagged content is dramatically more findable. Manual tagging dies; automatic tagging compounds.
**Implementation sketch:** Read existing tag taxonomy from a Notion database; prompt Claude to classify; apply via `pages.update`.

### J. Daily/weekly digest
**Lever:** 5 + KB hygiene
**Effort:** ~250 lines
**The feature:** Scheduled cron (Slack message at 9 AM Monday) summarizing: pages edited last week, threads with no resolution, decisions made, open action items by owner.
**Why it matters:** Surfaces what's happening without anyone having to ask. Turns the bot from reactive to proactive.
**Implementation sketch:** APScheduler/cron, persisted subscriber list, generate via a prompt template.

---

## Tier 3 — Bigger Bets (1+ week each)

Strategic plays. Only worth doing AFTER Tier 1+2 has been in real use for ~1 month and usage data shows what people actually need.

### K. Conflict / duplicate detection
**Lever:** 4 — KB hygiene at scale
Nightly job: for every page edited in the last 24h, semantic-search for other pages making similar claims. If two pages disagree on a date/decision/owner, flag in the daily digest.
**Why it matters:** As KBs grow, contradictions multiply. Nothing kills trust faster than two pages saying different things; nothing more rare than a tool that catches this proactively.

### L. Multi-source RAG (Slack history + Notion + email + Drive)
**Lever:** 1 — coverage
Beyond Notion: index Slack message archive, Google Drive docs, Gmail subject/body. Bot answers questions across all of them with unified citations.
**Why it matters:** Most institutional knowledge lives in Slack threads or shared docs, not Notion. Notion alone misses 50%+ of real context.

### M. Per-user personalization
**Lever:** 1 + relationship
Bot learns each user's role, current projects, vocabulary preferences from their question history. "EMS" means different things to a sales rep vs. an engineer. Stored per-user in a Notion DB or Redis.
**Why it matters:** The bot stops being one-size-fits-all. Improves retrieval relevance and tone.

### N. Korean ↔ English bilingual mirror for external comms
**Lever:** Specific to TheKIE international work (Lucia MRV, government partnerships, etc.)
A specific subset of pages get auto-mirrored: write in Korean, English version maintained automatically; English-speaking partners see English; edits to either side propagate.
**Why it matters:** Removes language friction with international partners. Faster collaboration cycles.

---

## What NOT to prioritize

These are technically possible but DON'T pull any of the five levers strongly. Skip unless there's a specific demand.

| Anti-feature | Why skip |
|---|---|
| Streaming responses (Phase 3 in original plan) | Pure polish; users don't care about token-by-token vs. 4-second wait |
| Voice input | Mobile UX problem, not a KB problem |
| Custom Slack themes / emoji reactions | Cute but doesn't pull any lever |
| AI image generation | Wrong job for a KB bot |
| "Chat with multiple LLMs side by side" | Distracts from making ONE assistant trusted |
| Per-channel bot personalities | Maintenance nightmare, low payoff |

---

## Recommended sequencing — "If you only do 3 things this quarter"

Based on payoff-per-day-of-work for the stated goal (improve internal KB and accelerate productivity):

1. **D (mandatory citations) + B (freshness markers)** — half a day combined. Buys you trust, which is the prerequisite for everything else.
2. **A (Slack → Notion capture)** — one day. Starts the capture flywheel. The KB grows from using the bot.
3. **G (meeting prep) OR F (semantic search)** — pick based on user feedback after ~1 month of usage:
   - If people say "I can't find anything" → F
   - If people say "I'm always behind in meetings" → G

Tier 3 work only makes sense after Tier 1+2 have been in production use for a month and you have real usage data.

---

## Open questions to revisit later

- **Embeddings vendor** — Voyage (best Korean support today), OpenAI (most familiar), or Cohere (multilingual)?
- **Vector DB** — pgvector (simplest, reuses existing Postgres if any), Pinecone (managed), or Chroma (in-process for PoC)?
- **Per-user permissions** — when do we need to scope search results by who's asking? Currently anyone with bot access sees anything the integration can reach.
- **Audit logging** — when does usage volume justify logging every tool call to a separate sink (vs. terminal-only today)?
- **Multi-tenant** — does TheKIE want a single bot installation per workspace, or per team?

---

## How to use this document

- **Choosing what to build next** — pick the item from Tier 1 or 2 with the lever you most need to pull.
- **Building it** — if it's a new tool, follow the existing pattern: declare schema in `prompts/tools.py`, implement in `services/`, wire dispatch in `services/agent.py:_TOOL_DISPATCH`, add tests, commit atomically.
- **Justifying it to the team** — the "Why it matters" sentence is meant to be lift-and-shippable as the elevator pitch.
- **Revisiting** — re-read this in 1 month. Mark items based on actual usage. Move items between tiers as priorities shift.

The PoC delivered (16 commits, 33 tests) was the foundation. This roadmap is the next layer of value — and the layer that turns the bot from "neat" into "indispensable."
