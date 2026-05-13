"""Project-state capture business logic.

Composes the new Notion + Slack tools (from services.notion and services.slack)
into the three on-demand flows + Friday cycle from the KB-capture spec.

State is module-level dicts (PoC). Production migrates these to Redis.
"""

from datetime import datetime, timezone, timedelta
from typing import Any

from services import notion, slack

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


def safe_update_property(page_id: str, prop_name: str, new_value: Any) -> bool:
    """Write `prop_name = new_value` only if no human override has occurred.

    Override detection: read current value; compare against last_bot_write
    (from BOT_PROPERTY_STATE) and against new_value. If current differs from
    BOTH, a human edited the property since the bot's last write — skip.

    Returns True if the write happened, False if skipped.
    """
    candidates = notion.db_query_projects(
        filter={"property": "제목", "title": {"contains": ""}},
        limit=100,
    )
    current = ""
    for c in candidates:
        if c["id"] == page_id:
            current = c.get(prop_name, "")
            break

    last_bot_write = BOT_PROPERTY_STATE.get((page_id, prop_name))
    if current != last_bot_write and current != new_value:
        return False

    notion.update_project_properties(page_id=page_id, props={prop_name: new_value})
    BOT_PROPERTY_STATE[(page_id, prop_name)] = new_value
    return True


_FRIDAY_QUESTIONS = (
    "1) 이번 주 진전 사항은 무엇인가요?\n"
    "2) 현재 막힌 부분이 있나요?\n"
    "3) 다음 주 계획은 무엇인가요?\n"
    "4) 단계/진행상황을 바꿔야 할까요?"
)


def _compose_sync_dm(project: dict) -> str:
    owner_name = (project.get("담당자") or {}).get("name", "(미지정)")
    return (
        f"이번 주 *{project['제목']}* 업데이트 부탁드립니다.\n"
        f"  현재: {project.get('단계', '(미지정)')} / {project.get('진행상황', '(미지정)')}\n"
        f"  담당자: {owner_name}\n"
        f"  마지막 업데이트: {project.get('마지막 업데이트', '(없음)')}\n\n"
        f"{_FRIDAY_QUESTIONS}"
    )


def trigger_sync(client: Any, invoking_user_id: str, project_name: str) -> dict:
    """Flow B — initiate a full sync for one project.

    Auth: only the 담당자 may trigger. Returns {status, message}.
    On success, queues a PENDING_APPROVALS entry keyed by (owner_id, project_id)
    waiting for the owner's reply.
    """
    project = find_project_by_name(project_name)
    if project is None:
        return {"status": "not_found", "message": f"'{project_name}' 프로젝트를 찾지 못했습니다."}

    owner = project.get("담당자") or {}
    if owner.get("id") != invoking_user_id:
        return {
            "status": "rejected",
            "message": f"전체 동기화는 담당자({owner.get('name', '미지정')})만 트리거할 수 있습니다. "
                       f"업데이트를 제출하려면 '@김비서 프로젝트 {project_name}에 ...' 형식으로 적어주세요.",
        }

    text = _compose_sync_dm(project)
    dm = slack.send_dm(client=client, user_id=invoking_user_id, text=text, blocks=None)

    PENDING_APPROVALS[(invoking_user_id, project["id"])] = {
        "stage": "awaiting_reply",
        "project_id": project["id"],
        "project_name": project["제목"],
        "dm_channel": dm["channel"],
        "dm_ts": dm["ts"],
    }
    return {"status": "dispatched", "message": "전체 동기화 DM을 보냈습니다."}


_FRIDAY_SKIP_DAYS = 5


def _is_recently_synced(last_update_iso: str, now: datetime) -> bool:
    if not last_update_iso:
        return False
    try:
        last = datetime.fromisoformat(last_update_iso)
    except ValueError:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=KST)
    delta = now.astimezone(KST) - last.astimezone(KST)
    return delta < timedelta(days=_FRIDAY_SKIP_DAYS)


def run_friday_cycle(client: Any, now: datetime | None = None) -> dict:
    """Iterate active projects, group by 담당자, send consolidated DMs.

    Skips projects with `마지막 업데이트` within the last 5 days.
    Returns {dms_sent, projects_skipped_recent, projects_no_owner}.
    """
    now = now or datetime.now(KST)
    projects = notion.db_query_projects(
        filter={
            "or": [
                {"property": "단계", "select": {"equals": "🟢 진행 중"}},
                {"property": "단계", "select": {"equals": "🟡 보류"}},
            ],
        },
        limit=200,
    )

    by_owner: dict = {}
    skipped_recent = 0
    no_owner = 0
    for p in projects:
        if _is_recently_synced(p.get("마지막 업데이트", ""), now):
            skipped_recent += 1
            continue
        owner = p.get("담당자")
        if not owner or not owner.get("id"):
            no_owner += 1
            continue
        by_owner.setdefault(owner["id"], []).append(p)

    dms_sent = 0
    for owner_id, owner_projects in by_owner.items():
        text = _compose_consolidated_dm(owner_projects)
        slack.send_dm(client=client, user_id=owner_id, text=text, blocks=None)
        dms_sent += 1

    return {
        "dms_sent": dms_sent,
        "projects_skipped_recent": skipped_recent,
        "projects_no_owner": no_owner,
    }


def _compose_consolidated_dm(projects: list) -> str:
    lines = ["이번 주 프로젝트 업데이트 요청드립니다."]
    for p in projects:
        lines.append(f"\n▸ *{p['제목']}* ({p.get('단계','?')} / {p.get('진행상황','?')})")
        lines.append(f"  · 마지막 업데이트: {p.get('마지막 업데이트', '없음')}")
        lines.append(f"  · {_FRIDAY_QUESTIONS}")
    return "\n".join(lines)


def post_weekly_digest(client: Any, channel: str | None) -> dict:
    """Compose and post the Friday 17:00 portfolio summary.

    If `channel` is falsy (env var unset), return without posting.
    """
    if not channel:
        return {"posted": False, "reason": "channel_not_configured"}

    projects = notion.db_query_projects(
        filter={
            "or": [
                {"property": "단계", "select": {"equals": "🟢 진행 중"}},
                {"property": "단계", "select": {"equals": "🟡 보류"}},
            ],
        },
        limit=200,
    )
    _active_stages = {"🟢 진행 중", "🟡 보류"}
    active_projects = [p for p in projects if p.get("단계", "") in _active_stages]
    counts = {"🟢 정상": 0, "🟡 지연": 0, "🔴 위험": 0}
    flagged: list = []
    for p in active_projects:
        h = p.get("진행상황", "")
        if h in counts:
            counts[h] += 1
        if h in ("🟡 지연", "🔴 위험"):
            flagged.append(p)

    today = datetime.now(KST).strftime("%Y-%m-%d")
    lines = [
        f"📊 *이번 주 프로젝트 현황* ({today})",
        f"총 {len(active_projects)}개 활성 프로젝트",
        f"  🟢 정상: {counts['🟢 정상']}",
        f"  🟡 지연: {counts['🟡 지연']}",
        f"  🔴 위험: {counts['🔴 위험']}",
    ]
    if flagged:
        lines.append("")
        for f in flagged:
            lines.append(f"  • {f.get('진행상황','?')} {f['제목']}")

    text = "\n".join(lines)
    slack.post_to_channel(client=client, channel=channel, text=text, blocks=None)
    return {"posted": True}
