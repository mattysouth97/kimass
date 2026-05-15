"""프로젝트 DB 부트스트랩 스크립트 (일회성, 멱등).

Notion에 '프로젝트' 데이터베이스가 없으면 생성하고,
이미 있으면 기존 ID를 출력하고 종료합니다.

종료 코드:
  0 — 성공 (새로 생성 또는 기존 DB 발견)
  1 — 필수 환경 변수 누락 (NOTION_API_KEY 또는 NOTION_PROJECTS_PARENT_PAGE_ID)
  2 — Notion API 오류

사용법:
  python scripts/setup_projects_db.py

출력 (stdout):
  NOTION_PROJECTS_DB_ID=<uuid>   # 이 값을 .env에 추가하세요
"""

import os
import sys

from dotenv import load_dotenv

load_dotenv()

# NOTION_API_KEY 확인
if not os.environ.get("NOTION_API_KEY"):
    print(
        "오류: NOTION_API_KEY 환경 변수가 설정되지 않았습니다.",
        file=sys.stderr,
    )
    sys.exit(1)

# NOTION_PROJECTS_PARENT_PAGE_ID 확인
PARENT_PAGE_ID = os.environ.get("NOTION_PROJECTS_PARENT_PAGE_ID", "")
if not PARENT_PAGE_ID:
    print(
        "오류: NOTION_PROJECTS_PARENT_PAGE_ID 환경 변수가 설정되지 않았습니다.",
        file=sys.stderr,
    )
    sys.exit(1)

# notion_client는 NOTION_API_KEY 가 이미 로드된 후에 import해야 합니다.
from notion_client import Client  # noqa: E402

_client = Client(auth=os.environ["NOTION_API_KEY"])

_DB_TITLE = "프로젝트"

# 12개 속성 스키마
_PROPERTIES = {
    "제목": {"title": {}},
    "한 줄 설명": {"rich_text": {}},
    "담당자": {"people": {}},
    "부서": {
        "select": {
            "options": [
                {"name": "디지털플랫폼센터", "color": "blue"},
                {"name": "사업개발", "color": "green"},
                {"name": "영업", "color": "yellow"},
                {"name": "경영지원", "color": "purple"},
                {"name": "R&D", "color": "red"},
            ]
        }
    },
    "시작일": {"date": {}},
    "목표 완료일": {"date": {}},
    "마일스톤": {"rich_text": {}},
    "단계": {
        "select": {
            "options": [
                {"name": "🟢 진행 중", "color": "green"},
                {"name": "🟡 보류", "color": "yellow"},
                {"name": "✅ 완료", "color": "blue"},
                {"name": "❌ 중단", "color": "red"},
            ]
        }
    },
    "진행상황": {
        "select": {
            "options": [
                {"name": "🟢 정상", "color": "green"},
                {"name": "🟡 지연", "color": "yellow"},
                {"name": "🔴 위험", "color": "red"},
            ]
        }
    },
    "마지막 업데이트": {"date": {}},
    "기여자": {"people": {}},
    # 의존 프로젝트는 DB 생성 후에 self-relation을 설정해야 하므로 플레이스홀더로 추가
    "의존 프로젝트": {"rich_text": {}},
}


def _find_existing_db() -> str | None:
    """부모 페이지 하위에서 '프로젝트' 이름의 DB를 검색. 없으면 None."""
    try:
        resp = _client.search(
            query=_DB_TITLE,
            filter={"property": "object", "value": "database"},
            page_size=20,
        )
        for item in resp.get("results", []):
            if item.get("object") != "database":
                continue
            # 제목 추출
            title_parts = item.get("title", [])
            title = "".join(p.get("plain_text", "") for p in title_parts)
            if title == _DB_TITLE:
                # 부모 확인
                parent = item.get("parent", {})
                page_id = (
                    parent.get("page_id", "")
                    .replace("-", "")
                )
                parent_clean = PARENT_PAGE_ID.replace("-", "")
                if page_id == parent_clean:
                    return item["id"]
    except Exception as exc:
        raise RuntimeError(f"Notion 검색 오류: {exc}") from exc
    return None


def main() -> None:
    """DB 존재 여부 확인 후 없으면 생성."""
    try:
        existing_id = _find_existing_db()
    except RuntimeError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        sys.exit(2)

    if existing_id:
        print(
            f"기존 '프로젝트' DB를 발견했습니다 (멱등 실행).",
            file=sys.stderr,
        )
        print(f"NOTION_PROJECTS_DB_ID={existing_id}")
        sys.exit(0)

    # DB 새로 생성
    try:
        result = _client.databases.create(
            parent={"type": "page_id", "page_id": PARENT_PAGE_ID},
            title=[{"type": "text", "text": {"content": _DB_TITLE}}],
            properties=_PROPERTIES,
        )
    except Exception as exc:
        print(
            f"오류: Notion API 호출 실패 — {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        sys.exit(2)

    db_id = result.get("id", "")
    print(
        f"'프로젝트' 데이터베이스가 성공적으로 생성되었습니다.",
        file=sys.stderr,
    )
    print(f"NOTION_PROJECTS_DB_ID={db_id}")
    sys.exit(0)


if __name__ == "__main__":
    main()
