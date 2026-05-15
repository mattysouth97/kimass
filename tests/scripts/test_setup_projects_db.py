"""tests/scripts/test_setup_projects_db.py

scripts/setup_projects_db.py 부트스트랩 스크립트 테스트.
runpy.run_module 로 스크립트를 모듈로 실행하여 종료 코드를 검증합니다.
모든 Notion API 호출은 mock으로 처리합니다.
"""

import runpy
import sys
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 헬퍼: 스크립트 실행 및 SystemExit 코드 캡처
# ---------------------------------------------------------------------------

def _run_script(env: dict | None = None) -> int:
    """setup_projects_db 스크립트를 실행하고 종료 코드를 반환한다.

    env에 설정된 환경 변수를 monkeypatch 없이도 주입할 수 있도록
    os.environ을 패치합니다.
    """
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module(
            "scripts.setup_projects_db",
            run_name="__main__",
            alter_sys=True,
        )
    return exc_info.value.code


# ---------------------------------------------------------------------------
# 테스트 1: NOTION_API_KEY 누락 → 종료 코드 1
# ---------------------------------------------------------------------------

class TestMissingEnvVars:

    def test_exit_1_when_notion_api_key_missing(self, monkeypatch):
        """NOTION_API_KEY가 없으면 종료 코드 1."""
        monkeypatch.delenv("NOTION_API_KEY", raising=False)
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-page-123")

        # dotenv.load_dotenv 가 .env 파일을 읽지 않도록 패치
        with patch("dotenv.load_dotenv"):
            exit_code = _run_script()

        assert exit_code == 1

    def test_exit_1_when_parent_page_id_missing(self, monkeypatch):
        """NOTION_PROJECTS_PARENT_PAGE_ID가 없으면 종료 코드 1."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.delenv("NOTION_PROJECTS_PARENT_PAGE_ID", raising=False)

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client"):
                exit_code = _run_script()

        assert exit_code == 1


# ---------------------------------------------------------------------------
# 테스트 2: DB 이미 존재 → 멱등 실행, 종료 코드 0, create 미호출
# ---------------------------------------------------------------------------

class TestIdempotentWhenDbExists:

    def test_exit_0_when_db_already_exists(self, monkeypatch, capsys):
        """기존 '프로젝트' DB가 있으면 create 없이 종료 코드 0."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-abc-123")

        # parent_id를 하이픈 없이 표현 (스크립트 내부 비교와 일치하도록)
        parent_clean = "parentabc123"

        mock_client = MagicMock()
        mock_client.search.return_value = {
            "results": [
                {
                    "id": "existing-db-id",
                    "object": "database",
                    "title": [{"plain_text": "프로젝트"}],
                    "parent": {
                        "page_id": "parent-abc-123",
                    },
                }
            ]
        }

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                exit_code = _run_script()

        assert exit_code == 0
        mock_client.databases.create.assert_not_called()

    def test_existing_db_id_printed_to_stdout(self, monkeypatch, capsys):
        """기존 DB 발견 시 NOTION_PROJECTS_DB_ID=<id> 가 stdout에 출력된다."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-abc-123")

        mock_client = MagicMock()
        mock_client.search.return_value = {
            "results": [
                {
                    "id": "existing-db-id",
                    "object": "database",
                    "title": [{"plain_text": "프로젝트"}],
                    "parent": {"page_id": "parent-abc-123"},
                }
            ]
        }

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                with pytest.raises(SystemExit):
                    runpy.run_module(
                        "scripts.setup_projects_db",
                        run_name="__main__",
                        alter_sys=True,
                    )

        captured = capsys.readouterr()
        assert "NOTION_PROJECTS_DB_ID=existing-db-id" in captured.out


# ---------------------------------------------------------------------------
# 테스트 3: DB 없음 → 새로 생성, 종료 코드 0, stdout에 ID 출력
# ---------------------------------------------------------------------------

class TestDbCreatedSuccessfully:

    def test_exit_0_when_db_created(self, monkeypatch):
        """DB가 없을 때 새로 생성하면 종료 코드 0."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-new-123")

        mock_client = MagicMock()
        # 검색 결과 없음 (DB 미존재)
        mock_client.search.return_value = {"results": []}
        # DB 생성 성공
        mock_client.databases.create.return_value = {
            "id": "new-db-uuid-456",
            "url": "https://notion.so/new-db",
        }

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                exit_code = _run_script()

        assert exit_code == 0

    def test_new_db_id_printed_to_stdout(self, monkeypatch, capsys):
        """새 DB 생성 후 NOTION_PROJECTS_DB_ID=<id> 가 stdout에 출력된다."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-new-123")

        mock_client = MagicMock()
        mock_client.search.return_value = {"results": []}
        mock_client.databases.create.return_value = {
            "id": "new-db-uuid-456",
        }

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                with pytest.raises(SystemExit):
                    runpy.run_module(
                        "scripts.setup_projects_db",
                        run_name="__main__",
                        alter_sys=True,
                    )

        captured = capsys.readouterr()
        assert "NOTION_PROJECTS_DB_ID=new-db-uuid-456" in captured.out

    def test_databases_create_called_with_parent_and_title(self, monkeypatch):
        """databases.create 호출 시 올바른 parent와 title이 전달된다."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-check-789")

        mock_client = MagicMock()
        mock_client.search.return_value = {"results": []}
        mock_client.databases.create.return_value = {"id": "check-db-id"}

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                with pytest.raises(SystemExit):
                    runpy.run_module(
                        "scripts.setup_projects_db",
                        run_name="__main__",
                        alter_sys=True,
                    )

        call_kwargs = mock_client.databases.create.call_args.kwargs
        assert call_kwargs["parent"] == {
            "type": "page_id",
            "page_id": "parent-check-789",
        }
        # 제목 확인
        title_content = call_kwargs["title"][0]["text"]["content"]
        assert title_content == "프로젝트"

    def test_databases_create_includes_12_properties(self, monkeypatch):
        """databases.create 에 12개 속성이 포함된다."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-props-123")

        mock_client = MagicMock()
        mock_client.search.return_value = {"results": []}
        mock_client.databases.create.return_value = {"id": "props-db-id"}

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                with pytest.raises(SystemExit):
                    runpy.run_module(
                        "scripts.setup_projects_db",
                        run_name="__main__",
                        alter_sys=True,
                    )

        call_kwargs = mock_client.databases.create.call_args.kwargs
        properties = call_kwargs["properties"]
        expected_props = {
            "제목", "한 줄 설명", "담당자", "부서", "시작일",
            "목표 완료일", "마일스톤", "단계", "진행상황",
            "마지막 업데이트", "기여자", "의존 프로젝트",
        }
        assert set(properties.keys()) == expected_props


# ---------------------------------------------------------------------------
# 테스트 4: Notion API 오류 → 종료 코드 2
# ---------------------------------------------------------------------------

class TestNotionApiError:

    def test_exit_2_on_search_api_error(self, monkeypatch):
        """search API 오류 발생 시 종료 코드 2."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-err-123")

        mock_client = MagicMock()
        mock_client.search.side_effect = Exception("Notion 연결 오류")

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                exit_code = _run_script()

        assert exit_code == 2

    def test_exit_2_on_databases_create_api_error(self, monkeypatch):
        """databases.create API 오류 발생 시 종료 코드 2."""
        monkeypatch.setenv("NOTION_API_KEY", "secret_test_key")
        monkeypatch.setenv("NOTION_PROJECTS_PARENT_PAGE_ID", "parent-create-err")

        mock_client = MagicMock()
        mock_client.search.return_value = {"results": []}
        mock_client.databases.create.side_effect = Exception("DB 생성 실패")

        with patch("dotenv.load_dotenv"):
            with patch("notion_client.Client", return_value=mock_client):
                exit_code = _run_script()

        assert exit_code == 2
