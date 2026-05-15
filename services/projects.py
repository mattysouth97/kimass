"""프로젝트 KB 서비스 — Notion 프로젝트 데이터베이스 CRUD.

세 가지 공개 함수:
  create_project_page  — RFP intake dict로부터 프로젝트 페이지 생성
  query_projects       — 제목/요약 텍스트로 프로젝트 검색
  update_project_status — 기존 프로젝트의 단계(status) 업데이트

모든 함수는 베스트에포트(best-effort) 방식으로 동작합니다.
Notion API 오류가 발생해도 예외를 밖으로 전파하지 않으며,
경고 로그를 남기고 None 또는 [] 를 반환합니다.
"""

import logging
import os
from datetime import datetime

from services import notion as _notion

_log = logging.getLogger("kimbiseo.projects")

# 단계 속성의 유효한 옵션 목록
_VALID_STAGES = frozenset({
    "🟢 진행 중",
    "🟡 보류",
    "✅ 완료",
    "❌ 중단",
})

# 기본값
_DEFAULT_STAGE = "🟢 진행 중"
_DEFAULT_DEPARTMENT = "디지털플랫폼센터"


def _get_db_id() -> str | None:
    """NOTION_PROJECTS_DB_ID 환경 변수 값을 반환. 미설정이면 None."""
    return os.environ.get("NOTION_PROJECTS_DB_ID") or None


def _parse_project_row(item: dict) -> dict:
    """Notion DB 쿼리 결과 한 행을 경량 요약 dict로 변환합니다.

    형식: {"id", "url", "title", "summary", "status"}
    query_projects와 _query_active_projects가 공유합니다.
    """
    props = item.get("properties", {})

    title_prop = props.get("제목", {})
    title_parts = title_prop.get("title", [])
    title = "".join(p.get("plain_text", "") for p in title_parts) or "(제목 없음)"

    summary_prop = props.get("한 줄 설명", {})
    summary_parts = summary_prop.get("rich_text", [])
    summary = "".join(p.get("plain_text", "") for p in summary_parts)

    stage_prop = props.get("단계", {})
    stage_sel = stage_prop.get("select") or {}
    status = stage_sel.get("name", "")

    return {
        "id": item.get("id", ""),
        "url": item.get("url", ""),
        "title": title,
        "summary": summary,
        "status": status,
    }


def create_project_page(intake: dict) -> str | None:
    """RFP intake 데이터로부터 프로젝트 DB에 새 페이지를 생성합니다.

    intake는 services.rfp_extract.extract_rfp 가 반환하는 dict.
    - project_name → 제목
    - 발주처 → 한 줄 설명
    - detected_fields.deadline → 시작일
    - 단계 기본값: '🟢 진행 중'
    - 부서 기본값: '디지털플랫폼센터'

    NOTION_PROJECTS_DB_ID 미설정이면 None을 반환합니다.
    Notion API 오류 발생 시 로그 경고 후 None을 반환합니다.
    """
    db_id = _get_db_id()
    if not db_id:
        _log.warning(
            "NOTION_PROJECTS_DB_ID 미설정 — 프로젝트 페이지 생성을 건너뜁니다."
        )
        return None

    try:
        # 제목 추출
        project_name = (
            intake.get("project_name")
            or intake.get("과업명")
            or "제목 미상"
        )

        # 한 줄 설명 (발주처 기반)
        summary = intake.get("발주처") or intake.get("client") or ""

        # 날짜 추출
        detected = intake.get("detected_fields") or {}
        deadline = detected.get("deadline") or intake.get("deadline") or ""
        start_date = intake.get("시작일") or deadline or ""
        target_date = intake.get("목표 완료일") or intake.get("제출 기한") or ""

        # 단계·부서 (intake에 명시된 경우 우선, 없으면 기본값)
        stage = intake.get("단계") or _DEFAULT_STAGE
        department = intake.get("부서") or _DEFAULT_DEPARTMENT

        # 속성 payload 구성
        properties: dict = {
            "제목": {
                "title": [{"type": "text", "text": {"content": project_name}}]
            },
            "한 줄 설명": {
                "rich_text": [{"type": "text", "text": {"content": summary}}]
            },
            "단계": {"select": {"name": stage}},
            "부서": {"select": {"name": department}},
            "마지막 업데이트": {
                "date": {"start": datetime.now().strftime("%Y-%m-%d")}
            },
        }
        if start_date:
            properties["시작일"] = {"date": {"start": start_date}}
        if target_date:
            properties["목표 완료일"] = {"date": {"start": target_date}}

        resp = _notion._client.pages.create(
            parent={"database_id": db_id},
            properties=properties,
        )
        return resp.get("url") or None

    except Exception as exc:
        _log.warning(
            "프로젝트 페이지 생성 실패: %s: %s", type(exc).__name__, exc
        )
        return None


def query_projects(filter_text: str, *, limit: int = 5) -> list[dict]:
    """제목 또는 한 줄 설명에서 filter_text와 일치하는 프로젝트를 검색합니다.

    Notion의 rich_text contains 필터를 제목과 한 줄 설명에 각각 적용하고
    OR 조건으로 결합합니다.

    NOTION_PROJECTS_DB_ID 미설정이면 [] 를 반환합니다.
    Notion API 오류 발생 시 로그 경고 후 [] 를 반환합니다.

    반환 형식:
        [{"id": ..., "url": ..., "title": ..., "summary": ..., "status": ...}, ...]
    """
    db_id = _get_db_id()
    if not db_id:
        _log.warning(
            "NOTION_PROJECTS_DB_ID 미설정 — 프로젝트 검색을 건너뜁니다."
        )
        return []

    try:
        notion_filter = {
            "or": [
                {
                    "property": "제목",
                    "title": {"contains": filter_text},
                },
                {
                    "property": "한 줄 설명",
                    "rich_text": {"contains": filter_text},
                },
            ]
        }

        resp = _notion._client.databases.query(
            database_id=db_id,
            filter=notion_filter,
            page_size=min(max(limit, 1), 100),
        )

        return [_parse_project_row(item) for item in resp.get("results", [])]

    except Exception as exc:
        _log.warning(
            "프로젝트 검색 실패: %s: %s", type(exc).__name__, exc
        )
        return []


def update_project_status(page_id: str, status: str) -> None:
    """기존 프로젝트 페이지의 단계(단계) 속성을 업데이트합니다.

    status는 다음 중 하나여야 합니다:
        '🟢 진행 중', '🟡 보류', '✅ 완료', '❌ 중단'
    알 수 없는 상태 값이면 경고 로그 후 아무것도 하지 않습니다.
    Notion API 오류 발생 시 로그 경고 후 반환합니다.
    """
    if status not in _VALID_STAGES:
        _log.warning(
            "알 수 없는 프로젝트 단계 '%s' — 업데이트를 건너뜁니다. "
            "유효한 값: %s",
            status,
            sorted(_VALID_STAGES),
        )
        return

    try:
        _notion._client.pages.update(
            page_id=page_id,
            properties={
                "단계": {"select": {"name": status}},
                "마지막 업데이트": {
                    "date": {"start": datetime.now().strftime("%Y-%m-%d")}
                },
            },
        )
    except Exception as exc:
        _log.warning(
            "프로젝트 상태 업데이트 실패 (page_id=%s): %s: %s",
            page_id, type(exc).__name__, exc,
        )


# ---------------------------------------------------------------------------
# Friday cycle — weekly portfolio digest (Item 2)
#
# services.scheduler fires run_friday_cycle every Friday 09:00 KST. app.py
# wraps it in a lambda that closes over the Slack client, so scheduler.py
# stays Slack-agnostic and projects.py stays APScheduler-agnostic — the two
# only meet in app.py's __main__ block.
# ---------------------------------------------------------------------------

def _query_active_projects(limit: int = 50) -> list[dict]:
    """진행 중(🟢) 단계의 모든 프로젝트를 조회합니다.

    query_projects와 동일한 요약 dict 형식을 반환합니다.
    NOTION_PROJECTS_DB_ID 미설정 시 [] 반환. API 오류 시 경고 후 [] 반환.
    """
    db_id = _get_db_id()
    if not db_id:
        return []
    try:
        resp = _notion._client.databases.query(
            database_id=db_id,
            filter={"property": "단계", "select": {"equals": _DEFAULT_STAGE}},
            page_size=min(max(limit, 1), 100),
        )
        return [_parse_project_row(item) for item in resp.get("results", [])]
    except Exception as exc:
        _log.warning(
            "진행 중 프로젝트 조회 실패: %s: %s", type(exc).__name__, exc
        )
        return []


def build_portfolio_digest() -> str | None:
    """진행 중인 프로젝트 현황을 한국어 Slack mrkdwn 다이제스트로 만듭니다.

    진행 중 프로젝트가 없거나 NOTION_PROJECTS_DB_ID 미설정이면 None을 반환합니다.
    """
    active = _query_active_projects()
    if not active:
        return None
    lines = ["*📊 진행 중인 프로젝트 현황*", ""]
    for proj in active:
        desc = proj["summary"] or "설명 없음"
        lines.append(f"• *{proj['title']}* — {desc}")
    lines.append("")
    lines.append(f"_총 {len(active)}개 프로젝트_")
    return "\n".join(lines)


def run_friday_cycle(slack_client) -> None:
    """매주 금요일 09:00(KST) 실행 작업: 포트폴리오 다이제스트 게시.

    services.scheduler가 호출합니다 (app.py에서 Slack 클라이언트 클로저로
    래핑). KIMBISEO_DIGEST_CHANNEL_ID 미설정 시 로그 후 no-op — 다이제스트
    채널은 옵트인입니다. 진행 중 프로젝트가 없으면 게시를 생략합니다.
    베스트에포트: Slack API 오류는 로그로 남기고 예외를 전파하지 않습니다.
    """
    channel_id = os.environ.get("KIMBISEO_DIGEST_CHANNEL_ID")
    if not channel_id:
        _log.info(
            "KIMBISEO_DIGEST_CHANNEL_ID 미설정 — 금요일 다이제스트를 건너뜁니다."
        )
        return
    digest = build_portfolio_digest()
    if not digest:
        _log.info("진행 중인 프로젝트가 없습니다 — 금요일 다이제스트를 건너뜁니다.")
        return
    try:
        slack_client.chat_postMessage(channel=channel_id, text=digest)
        _log.info("금요일 다이제스트를 %s 채널에 게시했습니다.", channel_id)
    except Exception as exc:
        _log.warning(
            "금요일 다이제스트 게시 실패: %s: %s", type(exc).__name__, exc
        )
