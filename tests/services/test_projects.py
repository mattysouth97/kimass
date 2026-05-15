"""tests/services/test_projects.py

services/projects.py 에 대한 단위 테스트.
모든 Notion API 호출은 mock으로 처리합니다.
"""

import logging
from unittest.mock import MagicMock, patch, call

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_intake(**overrides) -> dict:
    base = {
        "project_name": "테스트 사업",
        "발주처": "국토교통부",
        "detected_fields": {"deadline": "2026-06-30"},
    }
    base.update(overrides)
    return base


def _mock_page_response(page_id: str = "page-abc", url: str = "https://notion.so/page-abc") -> dict:
    return {"id": page_id, "url": url}


def _mock_db_query_response(items: list) -> dict:
    return {"results": items, "has_more": False}


def _make_db_item(
    item_id: str = "item-1",
    url: str = "https://notion.so/item-1",
    title: str = "테스트 사업",
    summary: str = "국토교통부 발주 사업",
    status: str = "🟢 진행 중",
) -> dict:
    return {
        "id": item_id,
        "url": url,
        "properties": {
            "제목": {
                "title": [{"plain_text": title}],
            },
            "한 줄 설명": {
                "rich_text": [{"plain_text": summary}],
            },
            "단계": {
                "select": {"name": status},
            },
        },
    }


# ---------------------------------------------------------------------------
# create_project_page 테스트
# ---------------------------------------------------------------------------

class TestCreateProjectPage:

    def test_happy_path_returns_url(self, monkeypatch):
        """정상 케이스: URL이 반환되고 pages.create가 호출된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-123")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response(
                url="https://notion.so/new-page"
            )
            result = projects.create_project_page(_minimal_intake())

        assert result == "https://notion.so/new-page"
        mock_client.pages.create.assert_called_once()

    def test_happy_path_schema_mapping(self, monkeypatch):
        """pages.create 호출 시 올바른 DB ID와 속성이 전달된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-xyz")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response()
            projects.create_project_page(_minimal_intake())

        call_kwargs = mock_client.pages.create.call_args.kwargs
        assert call_kwargs["parent"] == {"database_id": "db-xyz"}
        props = call_kwargs["properties"]
        # 제목 속성 확인
        title_content = props["제목"]["title"][0]["text"]["content"]
        assert title_content == "테스트 사업"
        # 한 줄 설명 확인 (발주처 → summary)
        summary_content = props["한 줄 설명"]["rich_text"][0]["text"]["content"]
        assert summary_content == "국토교통부"

    def test_returns_none_when_db_id_unset(self, monkeypatch, caplog):
        """NOTION_PROJECTS_DB_ID 미설정 시 None 반환 및 경고 로그."""
        monkeypatch.delenv("NOTION_PROJECTS_DB_ID", raising=False)

        from services import projects

        with caplog.at_level(logging.WARNING, logger="kimbiseo.projects"):
            result = projects.create_project_page(_minimal_intake())

        assert result is None
        assert any("미설정" in m for m in caplog.messages)

    def test_returns_none_on_notion_api_error(self, monkeypatch):
        """Notion API 오류 발생 시 예외가 외부로 전파되지 않고 None 반환."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-err")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.side_effect = RuntimeError("API 오류")
            result = projects.create_project_page(_minimal_intake())

        assert result is None

    def test_no_exception_escapes_on_api_error(self, monkeypatch):
        """Notion API 오류가 있어도 예외가 밖으로 나오지 않아야 한다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-err2")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.side_effect = Exception("hard failure")
            try:
                projects.create_project_page(_minimal_intake())
            except Exception as exc:
                pytest.fail(f"create_project_page가 예외를 전파했습니다: {exc}")

    def test_default_stage_is_진행중(self, monkeypatch):
        """intake에 단계가 없으면 '🟢 진행 중'이 기본값으로 설정된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-defaults")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response()
            projects.create_project_page(_minimal_intake())

        props = mock_client.pages.create.call_args.kwargs["properties"]
        assert props["단계"]["select"]["name"] == "🟢 진행 중"

    def test_default_department_is_디지털플랫폼센터(self, monkeypatch):
        """intake에 부서가 없으면 '디지털플랫폼센터'가 기본값으로 설정된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-defaults2")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response()
            projects.create_project_page(_minimal_intake())

        props = mock_client.pages.create.call_args.kwargs["properties"]
        assert props["부서"]["select"]["name"] == "디지털플랫폼센터"

    def test_custom_stage_and_department_passed_through(self, monkeypatch):
        """intake에 단계/부서가 명시된 경우 그 값이 그대로 전달된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-custom")

        from services import projects

        intake = _minimal_intake(단계="✅ 완료", 부서="R&D")
        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response()
            projects.create_project_page(intake)

        props = mock_client.pages.create.call_args.kwargs["properties"]
        assert props["단계"]["select"]["name"] == "✅ 완료"
        assert props["부서"]["select"]["name"] == "R&D"

    def test_missing_url_in_response_returns_none(self, monkeypatch):
        """Notion 응답에 url이 없으면 None을 반환한다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-nourl")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = {"id": "p-123"}
            result = projects.create_project_page(_minimal_intake())

        assert result is None

    def test_korean_key_과업명_used_as_title(self, monkeypatch):
        """project_name 없이 '과업명' 키가 있어도 올바르게 제목에 반영된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-kr")

        from services import projects

        intake = {"과업명": "EMS 플랫폼", "발주처": "환경부"}
        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.create.return_value = _mock_page_response()
            projects.create_project_page(intake)

        props = mock_client.pages.create.call_args.kwargs["properties"]
        title_content = props["제목"]["title"][0]["text"]["content"]
        assert title_content == "EMS 플랫폼"


# ---------------------------------------------------------------------------
# query_projects 테스트
# ---------------------------------------------------------------------------

class TestQueryProjects:

    def test_happy_path_returns_list_of_dicts(self, monkeypatch):
        """정상 케이스: id/url/title/summary/status 키를 포함한 리스트 반환."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-q1")

        from services import projects

        item = _make_db_item(
            item_id="item-001",
            url="https://notion.so/item-001",
            title="스마트시티 사업",
            summary="국토교통부 발주",
            status="🟢 진행 중",
        )
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([item])
            results = projects.query_projects("스마트시티")

        assert len(results) == 1
        r = results[0]
        assert r["id"] == "item-001"
        assert r["url"] == "https://notion.so/item-001"
        assert r["title"] == "스마트시티 사업"
        assert r["summary"] == "국토교통부 발주"
        assert r["status"] == "🟢 진행 중"

    def test_filter_passed_to_notion_correctly(self, monkeypatch):
        """databases.query 호출 시 OR 필터가 올바르게 전달된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-q2")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([])
            projects.query_projects("테스트 검색어", limit=3)

        call_kwargs = mock_client.databases.query.call_args.kwargs
        assert call_kwargs["database_id"] == "db-q2"
        notion_filter = call_kwargs["filter"]
        assert "or" in notion_filter
        conditions = notion_filter["or"]
        assert len(conditions) == 2
        # 첫 번째 조건: 제목
        assert conditions[0]["property"] == "제목"
        assert conditions[0]["title"]["contains"] == "테스트 검색어"
        # 두 번째 조건: 한 줄 설명
        assert conditions[1]["property"] == "한 줄 설명"
        assert conditions[1]["rich_text"]["contains"] == "테스트 검색어"

    def test_empty_result_returns_empty_list(self, monkeypatch):
        """검색 결과가 없으면 빈 리스트를 반환한다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-q3")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([])
            results = projects.query_projects("없는 사업")

        assert results == []

    def test_returns_empty_list_when_db_id_unset(self, monkeypatch, caplog):
        """NOTION_PROJECTS_DB_ID 미설정 시 빈 리스트 반환 및 경고 로그."""
        monkeypatch.delenv("NOTION_PROJECTS_DB_ID", raising=False)

        from services import projects

        with caplog.at_level(logging.WARNING, logger="kimbiseo.projects"):
            results = projects.query_projects("검색어")

        assert results == []
        assert any("미설정" in m for m in caplog.messages)

    def test_notion_api_error_returns_empty_list(self, monkeypatch):
        """Notion API 오류 발생 시 예외 전파 없이 빈 리스트 반환."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-q-err")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.side_effect = Exception("DB 쿼리 오류")
            results = projects.query_projects("검색어")

        assert results == []

    def test_multiple_results_returned(self, monkeypatch):
        """여러 결과가 있을 때 모두 반환된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-q-multi")

        from services import projects

        items = [
            _make_db_item(item_id=f"item-{i}", title=f"사업 {i}")
            for i in range(3)
        ]
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response(items)
            results = projects.query_projects("사업")

        assert len(results) == 3


# ---------------------------------------------------------------------------
# update_project_status 테스트
# ---------------------------------------------------------------------------

class TestUpdateProjectStatus:

    def test_happy_path_calls_pages_update(self, monkeypatch):
        """유효한 상태로 호출하면 pages.update가 올바른 인수로 호출된다."""
        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.update.return_value = {}
            projects.update_project_status("page-123", "✅ 완료")

        call_kwargs = mock_client.pages.update.call_args.kwargs
        assert call_kwargs["page_id"] == "page-123"
        assert call_kwargs["properties"]["단계"]["select"]["name"] == "✅ 완료"

    def test_all_valid_stages_accepted(self, monkeypatch):
        """모든 유효한 단계 값에 대해 pages.update가 호출된다."""
        from services import projects

        valid_stages = ["🟢 진행 중", "🟡 보류", "✅ 완료", "❌ 중단"]
        for stage in valid_stages:
            with patch("services.projects._notion._client") as mock_client:
                mock_client.pages.update.return_value = {}
                projects.update_project_status("page-xyz", stage)
            mock_client.pages.update.assert_called_once()

    def test_unknown_status_is_noop_with_warning(self, caplog):
        """알 수 없는 상태 값이면 pages.update를 호출하지 않고 경고 로그를 남긴다."""
        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            with caplog.at_level(logging.WARNING, logger="kimbiseo.projects"):
                projects.update_project_status("page-123", "🚀 알수없음")

        mock_client.pages.update.assert_not_called()
        assert any("알 수 없는" in m for m in caplog.messages)

    def test_notion_api_error_does_not_propagate(self, monkeypatch):
        """pages.update 오류가 발생해도 예외가 밖으로 나오지 않는다."""
        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.update.side_effect = RuntimeError("Notion 오류")
            try:
                projects.update_project_status("page-err", "🟢 진행 중")
            except Exception as exc:
                pytest.fail(f"update_project_status가 예외를 전파했습니다: {exc}")

    def test_마지막_업데이트_date_is_set(self, monkeypatch):
        """pages.update 호출 시 마지막 업데이트 속성도 함께 설정된다."""
        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.pages.update.return_value = {}
            projects.update_project_status("page-ts", "🟡 보류")

        call_kwargs = mock_client.pages.update.call_args.kwargs
        assert "마지막 업데이트" in call_kwargs["properties"]
        date_payload = call_kwargs["properties"]["마지막 업데이트"]["date"]
        assert "start" in date_payload


# ---------------------------------------------------------------------------
# Friday cycle 테스트 — _query_active_projects / build_portfolio_digest / run_friday_cycle
# ---------------------------------------------------------------------------

class TestQueryActiveProjects:

    def test_filters_by_진행중_stage(self, monkeypatch):
        """databases.query에 단계='🟢 진행 중' select 필터가 전달된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-active")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([])
            projects._query_active_projects()

        notion_filter = mock_client.databases.query.call_args.kwargs["filter"]
        assert notion_filter["property"] == "단계"
        assert notion_filter["select"]["equals"] == "🟢 진행 중"

    def test_returns_parsed_rows(self, monkeypatch):
        """결과 행이 _parse_project_row 형식으로 반환된다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-active2")

        from services import projects

        items = [_make_db_item(item_id="a-1", title="진행 사업 1")]
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response(items)
            results = projects._query_active_projects()

        assert len(results) == 1
        assert results[0]["title"] == "진행 사업 1"

    def test_returns_empty_when_db_id_unset(self, monkeypatch):
        """NOTION_PROJECTS_DB_ID 미설정 시 빈 리스트 반환."""
        monkeypatch.delenv("NOTION_PROJECTS_DB_ID", raising=False)

        from services import projects

        assert projects._query_active_projects() == []

    def test_api_error_returns_empty(self, monkeypatch):
        """Notion API 오류 발생 시 예외 전파 없이 빈 리스트 반환."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-active-err")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.side_effect = Exception("쿼리 오류")
            assert projects._query_active_projects() == []


class TestBuildPortfolioDigest:

    def test_returns_mrkdwn_digest_with_projects(self, monkeypatch):
        """진행 중 프로젝트가 있으면 제목·요약을 담은 mrkdwn 문자열을 반환한다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-digest")

        from services import projects

        items = [
            _make_db_item(item_id="d-1", title="EMS 구축", summary="한전 발주"),
            _make_db_item(item_id="d-2", title="스마트시티", summary="국토부 발주"),
        ]
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response(items)
            digest = projects.build_portfolio_digest()

        assert digest is not None
        assert "EMS 구축" in digest
        assert "스마트시티" in digest
        assert "총 2개" in digest

    def test_returns_none_when_no_active_projects(self, monkeypatch):
        """진행 중 프로젝트가 없으면 None을 반환한다."""
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-digest-empty")

        from services import projects

        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([])
            assert projects.build_portfolio_digest() is None

    def test_returns_none_when_db_id_unset(self, monkeypatch):
        """NOTION_PROJECTS_DB_ID 미설정 시 None 반환."""
        monkeypatch.delenv("NOTION_PROJECTS_DB_ID", raising=False)

        from services import projects

        assert projects.build_portfolio_digest() is None


class TestRunFridayCycle:

    def test_noop_when_digest_channel_unset(self, monkeypatch, caplog):
        """KIMBISEO_DIGEST_CHANNEL_ID 미설정 시 Slack 호출 없이 로그만 남긴다."""
        monkeypatch.delenv("KIMBISEO_DIGEST_CHANNEL_ID", raising=False)

        from services import projects

        mock_slack = MagicMock()
        with caplog.at_level(logging.INFO, logger="kimbiseo.projects"):
            projects.run_friday_cycle(mock_slack)

        mock_slack.chat_postMessage.assert_not_called()
        assert any("미설정" in m for m in caplog.messages)

    def test_skips_post_when_no_active_projects(self, monkeypatch):
        """진행 중 프로젝트가 없으면 채널이 설정돼 있어도 게시하지 않는다."""
        monkeypatch.setenv("KIMBISEO_DIGEST_CHANNEL_ID", "C123")
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-fri-empty")

        from services import projects

        mock_slack = MagicMock()
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response([])
            projects.run_friday_cycle(mock_slack)

        mock_slack.chat_postMessage.assert_not_called()

    def test_posts_digest_to_configured_channel(self, monkeypatch):
        """채널 설정 + 진행 중 프로젝트가 있으면 해당 채널에 다이제스트를 게시한다."""
        monkeypatch.setenv("KIMBISEO_DIGEST_CHANNEL_ID", "C-DIGEST")
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-fri")

        from services import projects

        items = [_make_db_item(item_id="f-1", title="금요일 사업")]
        mock_slack = MagicMock()
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response(items)
            projects.run_friday_cycle(mock_slack)

        mock_slack.chat_postMessage.assert_called_once()
        call_kwargs = mock_slack.chat_postMessage.call_args.kwargs
        assert call_kwargs["channel"] == "C-DIGEST"
        assert "금요일 사업" in call_kwargs["text"]

    def test_slack_error_does_not_propagate(self, monkeypatch):
        """Slack API 오류가 발생해도 예외가 밖으로 나오지 않는다."""
        monkeypatch.setenv("KIMBISEO_DIGEST_CHANNEL_ID", "C-ERR")
        monkeypatch.setenv("NOTION_PROJECTS_DB_ID", "db-fri-err")

        from services import projects

        items = [_make_db_item(item_id="e-1", title="오류 사업")]
        mock_slack = MagicMock()
        mock_slack.chat_postMessage.side_effect = RuntimeError("Slack 오류")
        with patch("services.projects._notion._client") as mock_client:
            mock_client.databases.query.return_value = _mock_db_query_response(items)
            try:
                projects.run_friday_cycle(mock_slack)
            except Exception as exc:
                pytest.fail(f"run_friday_cycle가 예외를 전파했습니다: {exc}")
