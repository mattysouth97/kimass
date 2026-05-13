"""Unit tests for services/projects.py business logic."""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

KST_TZ = timezone(timedelta(hours=9))

import pytest


@patch("services.projects.notion")
def test_find_project_by_name_exact_match(mock_notion):
    mock_notion.db_query_projects.return_value = [
        {"id": "p-lucia", "제목": "프로젝트 Lucia MRV", "url": "https://...", "단계": "🟢 진행 중",
         "진행상황": "🟢 정상", "담당자": {"id": "U1", "name": "김민수"}, "마지막 업데이트": "2026-05-10"},
    ]

    from services.projects import find_project_by_name
    proj = find_project_by_name("Lucia")

    assert proj is not None
    assert proj["id"] == "p-lucia"
    call_kwargs = mock_notion.db_query_projects.call_args.kwargs
    assert call_kwargs["filter"] == {
        "property": "제목",
        "title": {"contains": "Lucia"},
    }


@patch("services.projects.notion")
def test_find_project_by_name_returns_none_when_missing(mock_notion):
    mock_notion.db_query_projects.return_value = []
    from services.projects import find_project_by_name
    assert find_project_by_name("Nonexistent") is None


@patch("services.projects.notion")
def test_submit_update_appends_attributed_block(mock_notion):
    mock_notion.append_to_section.return_value = {"appended_block_count": 1}

    from services.projects import submit_update

    out = submit_update(
        page_id="p-lucia",
        submitter_display="박지영",
        text="이번 주 블록체인 통합 완료",
        now=datetime(2026, 5, 14, 14, 23, tzinfo=timezone.utc),
    )

    mock_notion.append_to_section.assert_called_once()
    kwargs = mock_notion.append_to_section.call_args.kwargs
    assert kwargs["page_id"] == "p-lucia"
    assert kwargs["heading_text"] == "📥 이번 주 받은 업데이트"
    assert "[@박지영" in kwargs["markdown"]
    assert "이번 주 블록체인 통합 완료" in kwargs["markdown"]
    assert out == {"appended_block_count": 1}


@patch("services.projects.notion")
def test_read_project_brief_returns_korean_summary(mock_notion):
    mock_notion.db_query_projects.return_value = [
        {
            "id": "p-lucia",
            "url": "https://notion.so/p-lucia",
            "제목": "프로젝트 Lucia MRV",
            "단계": "🟢 진행 중",
            "진행상황": "🟢 정상",
            "담당자": {"id": "U1", "name": "김민수"},
            "마지막 업데이트": "2026-05-10",
        },
    ]
    mock_notion.read_page.return_value = {
        "title": "프로젝트 Lucia MRV",
        "url": "https://notion.so/p-lucia",
        "markdown": "## 📋 현황 요약\n계약 협상 마무리 단계.\n\n## 📝 업데이트 로그\n...",
        "last_edited_time": "2026-05-10T00:00:00Z",
        "freshness_note": "",
    }

    from services.projects import read_project_brief
    brief = read_project_brief("Lucia")

    assert "프로젝트 Lucia MRV" in brief
    assert "🟢 진행 중" in brief
    assert "🟢 정상" in brief
    assert "김민수" in brief
    assert "2026-05-10" in brief
    assert "https://notion.so/p-lucia" in brief
    assert "계약 협상 마무리 단계" in brief


@patch("services.projects.notion")
def test_safe_update_property_writes_when_no_override(mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p1", "단계": "🟢 진행 중", "진행상황": "🟢 정상", "담당자": None,
        "제목": "X", "url": "", "마지막 업데이트": "",
    }]
    from services.projects import safe_update_property, BOT_PROPERTY_STATE

    BOT_PROPERTY_STATE.clear()
    BOT_PROPERTY_STATE[("p1", "진행상황")] = "🟢 정상"

    wrote = safe_update_property("p1", "진행상황", "🟡 지연")
    assert wrote is True
    mock_notion.update_project_properties.assert_called_once_with(
        page_id="p1", props={"진행상황": "🟡 지연"}
    )
    assert BOT_PROPERTY_STATE[("p1", "진행상황")] == "🟡 지연"


@patch("services.projects.notion")
def test_safe_update_property_detects_human_override(mock_notion):
    """Current value differs from both last_bot_write AND new_value → human override."""
    mock_notion.db_query_projects.return_value = [{
        "id": "p1", "단계": "🟢 진행 중", "진행상황": "🔴 위험",
        "담당자": None, "제목": "X", "url": "", "마지막 업데이트": "",
    }]
    from services.projects import safe_update_property, BOT_PROPERTY_STATE

    BOT_PROPERTY_STATE.clear()
    BOT_PROPERTY_STATE[("p1", "진행상황")] = "🟢 정상"

    wrote = safe_update_property("p1", "진행상황", "🟡 지연")
    assert wrote is False
    mock_notion.update_project_properties.assert_not_called()


@patch("services.projects.notion")
@patch("services.projects.slack")
def test_trigger_sync_dms_owner_with_four_questions(mock_slack, mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p-lucia",
        "제목": "프로젝트 Lucia",
        "단계": "🟢 진행 중",
        "진행상황": "🟢 정상",
        "담당자": {"id": "U1", "name": "김민수"},
        "마지막 업데이트": "2026-05-06",
        "url": "https://..../p-lucia",
    }]
    fake_client = MagicMock()
    mock_slack.send_dm.return_value = {"ts": "1.1", "channel": "D1"}

    from services.projects import trigger_sync
    out = trigger_sync(
        client=fake_client,
        invoking_user_id="U1",
        project_name="Lucia",
    )

    assert out["status"] == "dispatched"
    mock_slack.send_dm.assert_called_once()
    dm_kwargs = mock_slack.send_dm.call_args.kwargs
    assert dm_kwargs["user_id"] == "U1"
    text = dm_kwargs["text"]
    assert "프로젝트 Lucia" in text
    assert "이번 주 진전" in text
    assert "막힌 부분" in text
    assert "다음 주 계획" in text


@patch("services.projects.notion")
def test_trigger_sync_rejects_non_owner(mock_notion):
    mock_notion.db_query_projects.return_value = [{
        "id": "p-lucia",
        "제목": "프로젝트 Lucia",
        "담당자": {"id": "U1", "name": "김민수"},
        "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "", "url": "",
    }]

    from services.projects import trigger_sync
    out = trigger_sync(
        client=MagicMock(),
        invoking_user_id="U999",
        project_name="Lucia",
    )

    assert out["status"] == "rejected"
    assert "담당자" in out["message"]


@patch("services.projects.notion")
@patch("services.projects.slack")
def test_run_friday_cycle_skips_recently_synced(mock_slack, mock_notion):
    """Projects with 마지막 업데이트 within 5 days of today are skipped."""
    today = datetime(2026, 5, 15, 16, 0, tzinfo=KST_TZ)

    mock_notion.db_query_projects.return_value = [
        {"id": "p1", "제목": "P1", "담당자": {"id": "U1", "name": "민수"},
         "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "2026-05-01", "url": ""},
        {"id": "p2", "제목": "P2", "담당자": {"id": "U1", "name": "민수"},
         "단계": "🟢 진행 중", "진행상황": "🟢 정상", "마지막 업데이트": "2026-05-12", "url": ""},
    ]
    mock_slack.send_dm.return_value = {"ts": "1", "channel": "D1"}

    from services.projects import run_friday_cycle
    summary = run_friday_cycle(client=MagicMock(), now=today)

    assert summary["dms_sent"] == 1
    assert summary["projects_skipped_recent"] == 1
    text = mock_slack.send_dm.call_args.kwargs["text"]
    assert "P1" in text
    assert "P2" not in text


@patch("services.projects.notion")
@patch("services.projects.slack")
def test_post_weekly_digest_summarizes_by_health(mock_slack, mock_notion):
    mock_notion.db_query_projects.return_value = [
        {"id": "a", "제목": "A", "단계": "🟢 진행 중", "진행상황": "🟢 정상", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "b", "제목": "B", "단계": "🟢 진행 중", "진행상황": "🟡 지연", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "c", "제목": "C", "단계": "🟢 진행 중", "진행상황": "🔴 위험", "담당자": None, "마지막 업데이트": "", "url": ""},
        {"id": "d", "제목": "D", "단계": "✅ 완료",    "진행상황": "🟢 정상", "담당자": None, "마지막 업데이트": "", "url": ""},
    ]
    mock_slack.post_to_channel.return_value = {"ts": "9"}

    from services.projects import post_weekly_digest
    out = post_weekly_digest(client=MagicMock(), channel="#projects-weekly")

    assert out["posted"] is True
    text = mock_slack.post_to_channel.call_args.kwargs["text"]
    assert "총 3개" in text
    assert "정상: 1" in text
    assert "지연: 1" in text
    assert "위험: 1" in text


def test_post_weekly_digest_returns_skipped_when_channel_unset():
    from services.projects import post_weekly_digest
    out = post_weekly_digest(client=MagicMock(), channel=None)
    assert out == {"posted": False, "reason": "channel_not_configured"}


@patch("services.projects.notion")
@patch("services.projects.slack")
@patch("services.projects._anthropic_client")
def test_process_owner_reply_writes_props_and_emits_approval_dm(mock_anthropic, mock_slack, mock_notion):
    from services.projects import PENDING_APPROVALS, BOT_PROPERTY_STATE, process_owner_reply
    PENDING_APPROVALS.clear()
    PENDING_APPROVALS[("U1", "p-lucia")] = {
        "stage": "awaiting_reply",
        "project_id": "p-lucia",
        "project_name": "프로젝트 Lucia",
        "dm_channel": "D1", "dm_ts": "1.1",
    }

    # Notion lookup returns the project — current property values match last bot
    # writes so safe_update_property's human-override guard does not block writes.
    mock_notion.db_query_projects.return_value = [{
        "id": "p-lucia", "제목": "프로젝트 Lucia",
        "단계": "🟢 진행 중", "진행상황": "🟢 정상",
        "담당자": {"id": "U1", "name": "민수"},
        "마지막 업데이트": "2026-05-01", "url": "",
    }]
    # Seed BOT_PROPERTY_STATE so current == last_bot_write for each property;
    # the guard only skips when current differs from BOTH last_bot_write and new_value.
    BOT_PROPERTY_STATE.clear()
    BOT_PROPERTY_STATE[("p-lucia", "진행상황")] = "🟢 정상"
    BOT_PROPERTY_STATE[("p-lucia", "단계")] = "🟢 진행 중"
    BOT_PROPERTY_STATE[("p-lucia", "마지막 업데이트")] = "2026-05-01"

    # Claude response: JSON
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text='{"stage_change": null, "health": "🟡 지연", "summary_markdown": "이번 주 진전 보고됨.", "log_entry_markdown": "2026-05-15: 진전"}')]
    mock_anthropic.messages.create.return_value = mock_response

    mock_slack.send_dm.return_value = {"ts": "9.9", "channel": "D1"}

    out = process_owner_reply(user_id="U1", reply_text="이번 주 잘 진행됨.", client=MagicMock())

    assert out["status"] == "queued_for_approval"
    # Property updates via safe_update_property
    assert mock_notion.update_project_properties.called
    # Block Kit DM sent with approve/edit/skip buttons
    mock_slack.send_dm.assert_called_once()
    blocks = mock_slack.send_dm.call_args.kwargs.get("blocks", [])
    action_ids = [el["action_id"] for b in blocks if b.get("type") == "actions" for el in b["elements"]]
    assert any(aid.startswith("approve_") for aid in action_ids)
    assert any(aid.startswith("edit_") for aid in action_ids)
    assert any(aid.startswith("skip_") for aid in action_ids)
    # PENDING_APPROVALS now has the synthesized markdowns
    pending = PENDING_APPROVALS[("U1", "p-lucia")]
    assert pending["stage"] == "awaiting_approval"
    assert pending["summary_markdown"] == "이번 주 진전 보고됨."
    assert pending["log_entry_markdown"] == "2026-05-15: 진전"


def test_process_owner_reply_returns_no_pending_when_user_has_no_queued_sync():
    from services.projects import PENDING_APPROVALS, process_owner_reply
    PENDING_APPROVALS.clear()
    out = process_owner_reply(user_id="U999", reply_text="hi", client=MagicMock())
    assert out["status"] == "no_pending"
