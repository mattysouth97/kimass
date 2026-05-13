"""Unit tests for services/projects.py business logic."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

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
