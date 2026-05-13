"""Project-state capture business logic.

Composes the new Notion + Slack tools (from services.notion and services.slack)
into the three on-demand flows + Friday cycle from the KB-capture spec.

State is module-level dicts (PoC). Production migrates these to Redis.
"""

from datetime import datetime, timezone, timedelta
from typing import Any

from services import notion

KST = timezone(timedelta(hours=9))

# Section heading constants — match the page template exactly. Changing these
# breaks the bot's body-write operations.
SECTION_SUMMARY = "📋 현황 요약"
SECTION_INCOMING = "📥 이번 주 받은 업데이트"
SECTION_LOG = "📝 업데이트 로그"

# In-memory state — see spec §6.2. Migrates to Redis per May 11 Phase 4.
PENDING_APPROVALS: dict = {}
BOT_PROPERTY_STATE: dict = {}


def find_project_by_name(name: str) -> dict | None:
    """Lookup a project by partial title match. Returns first hit or None."""
    candidates = notion.db_query_projects(
        filter={"property": "제목", "title": {"contains": name}},
        limit=5,
    )
    return candidates[0] if candidates else None


def submit_update(
    page_id: str,
    submitter_display: str,
    text: str,
    now: datetime | None = None,
) -> dict:
    """Flow A — append an attributed update to the 받은 업데이트 section."""
    when = (now or datetime.now(timezone.utc)).astimezone(KST)
    # Cross-platform date formatting — strftime("%-m/%-d") is POSIX-only.
    # On Windows the leading-zero is fine; on POSIX we strip it manually.
    try:
        stamp = when.strftime("%-m/%-d %H:%M")
    except ValueError:
        stamp = when.strftime("%m/%d %H:%M")
    line = f">>> [@{submitter_display}, {stamp}] {text}"
    return notion.append_to_section(
        page_id=page_id,
        heading_text=SECTION_INCOMING,
        markdown=line,
    )


def read_project_brief(name: str) -> str:
    """Flow C — return a Korean status brief for a project by name."""
    proj = find_project_by_name(name)
    if proj is None:
        return f"'{name}' 프로젝트를 찾지 못했습니다."

    page = notion.read_page(proj["id"])
    owner_name = (proj.get("담당자") or {}).get("name", "(미지정)")

    # Pull only the 현황 요약 section from the body for the brief
    summary_marker = f"## {SECTION_SUMMARY}"
    md = page.get("markdown", "")
    summary_text = ""
    if summary_marker in md:
        chunk = md.split(summary_marker, 1)[1]
        if "\n## " in chunk:
            summary_text = chunk.split("\n## ", 1)[0].strip()
        else:
            summary_text = chunk.strip()

    lines = [
        f"**{proj['제목']}**",
        f"단계: {proj.get('단계', '(미지정)')} / 진행상황: {proj.get('진행상황', '(미지정)')}",
        f"담당자: {owner_name}",
        f"마지막 업데이트: {proj.get('마지막 업데이트', '(없음)')}",
        "",
        "📋 현황 요약",
        summary_text or "(요약 없음)",
        "",
        f"🔗 {proj.get('url', '')}",
    ]
    return "\n".join(lines)
