"""Unit tests for Block Kit approval button handlers."""

from unittest.mock import MagicMock, patch


def _ack_body(action_id: str, value: str):
    """Minimal Block Kit action payload shape that Bolt passes to handlers."""
    return {
        "actions": [{"action_id": action_id, "value": value}],
        "user": {"id": "U1"},
        "channel": {"id": "D1"},
        "message": {"ts": "1.1"},
    }


@patch("listeners.approvals.notion")
def test_approve_writes_body_sections(mock_notion):
    from services.projects import PENDING_APPROVALS
    PENDING_APPROVALS.clear()
    PENDING_APPROVALS[("U1", "p-lucia")] = {
        "stage": "awaiting_approval",
        "project_id": "p-lucia",
        "project_name": "프로젝트 Lucia",
        "summary_markdown": "새로운 현황 요약",
        "log_entry_markdown": "2026-05-16: 진행 사항 정리",
    }

    from listeners.approvals import handle_approve
    ack = MagicMock()
    say = MagicMock()
    body = _ack_body("approve_p-lucia", "U1::p-lucia")

    handle_approve(ack=ack, body=body, say=say)

    ack.assert_called_once()
    mock_notion.replace_body_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📋 현황 요약", new_markdown="새로운 현황 요약",
    )
    mock_notion.append_to_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📝 업데이트 로그", markdown="2026-05-16: 진행 사항 정리",
    )
    mock_notion.clear_section.assert_called_once_with(
        page_id="p-lucia", heading_text="📥 이번 주 받은 업데이트",
    )
    say.assert_called_once()
    assert ("U1", "p-lucia") not in PENDING_APPROVALS


def test_skip_does_not_write_anything():
    from services.projects import PENDING_APPROVALS
    PENDING_APPROVALS.clear()
    PENDING_APPROVALS[("U1", "p-lucia")] = {"stage": "awaiting_approval"}

    from listeners.approvals import handle_skip
    ack = MagicMock()
    say = MagicMock()
    handle_skip(ack=ack, body=_ack_body("skip_p-lucia", "U1::p-lucia"), say=say)

    ack.assert_called_once()
    say.assert_called_once()
    assert ("U1", "p-lucia") not in PENDING_APPROVALS
