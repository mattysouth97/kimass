"""Block Kit interactive-button handlers for KB-capture approvals.

Three buttons: ✅ 승인, ✏️ 수정, ⏭ 스킵. Each is registered by
register_approval_handlers(app) called from app.py.

Handlers are deterministic dispatch — they do NOT go through Claude.
Block Kit interactive payloads have a 3-second ack budget; an LLM round
trip would exceed it. Approval state is read from services.projects.PENDING_APPROVALS.
"""

from services import notion, projects


def _parse_key(value: str) -> tuple:
    """Action button `value` is encoded as 'user_id::project_id'."""
    user_id, project_id = value.split("::", 1)
    return user_id, project_id


def handle_approve(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)

    pending = projects.PENDING_APPROVALS.get((user_id, project_id))
    if not pending:
        say("승인할 대기 중인 초안이 없습니다.")
        return

    notion.replace_body_section(
        page_id=project_id,
        heading_text="📋 현황 요약",
        new_markdown=pending["summary_markdown"],
    )
    notion.append_to_section(
        page_id=project_id,
        heading_text="📝 업데이트 로그",
        markdown=pending["log_entry_markdown"],
    )
    notion.clear_section(
        page_id=project_id,
        heading_text="📥 이번 주 받은 업데이트",
    )
    projects.PENDING_APPROVALS.pop((user_id, project_id), None)
    say(f"✅ {pending.get('project_name', project_id)} 업데이트가 적용되었습니다.")


def handle_edit(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)
    pending = projects.PENDING_APPROVALS.get((user_id, project_id))
    if not pending:
        say("수정할 대기 중인 초안이 없습니다.")
        return
    pending["stage"] = "awaiting_edits"
    say("수정하실 내용을 답변으로 알려주세요. 받은 내용으로 다시 초안을 작성합니다.")


def handle_skip(ack, body: dict, say) -> None:
    ack()
    value = body["actions"][0].get("value", "")
    user_id, project_id = _parse_key(value)
    projects.PENDING_APPROVALS.pop((user_id, project_id), None)
    say("이번 주는 스킵합니다. 다음 주에 다시 안내드릴게요.")


def register_approval_handlers(app) -> None:
    """Wire the three button action_ids into the Bolt app.

    Action IDs are matched by prefix so the project_id can be encoded in
    the action_id itself for routing — e.g., 'approve_p-lucia'.
    """
    import re
    app.action(re.compile(r"^approve_"))(handle_approve)
    app.action(re.compile(r"^edit_"))(handle_edit)
    app.action(re.compile(r"^skip_"))(handle_skip)
