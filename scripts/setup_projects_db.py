"""Phase 0: create the 프로젝트 Notion database with the spec's schema.

Usage:
    .venv/Scripts/python.exe scripts/setup_projects_db.py

Reads NOTION_API_KEY and NOTION_PROJECTS_PARENT_PAGE_ID from .env. Prints
the new database UUID to stdout; user copies it into .env as
NOTION_PROJECTS_DB_ID.

Two-step database creation: 의존 프로젝트 is a self-referencing relation, but
Notion's API does not allow specifying a self-reference at create time. The
script (1) creates the DB without that property, (2) patches it in afterward.
"""

import os
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from notion_client import Client


API_KEY = os.environ.get("NOTION_API_KEY")
PARENT_ID = os.environ.get("NOTION_PROJECTS_PARENT_PAGE_ID")
assert API_KEY, "NOTION_API_KEY missing in .env"
assert PARENT_ID, "NOTION_PROJECTS_PARENT_PAGE_ID missing in .env"

client = Client(auth=API_KEY)


# Properties WITHOUT the self-referencing 의존 프로젝트 relation.
INITIAL_PROPERTIES = {
    "제목":            {"title": {}},
    "한 줄 설명":      {"rich_text": {}},
    "담당자":          {"people": {}},
    "부서":            {"select": {"options": [
        {"name": "디지털플랫폼센터", "color": "blue"},
        {"name": "사업개발",         "color": "green"},
        {"name": "영업",             "color": "orange"},
        {"name": "경영지원",         "color": "purple"},
        {"name": "R&D",              "color": "red"},
    ]}},
    "시작일":          {"date": {}},
    "목표 완료일":     {"date": {}},
    "마일스톤":        {"rich_text": {}},
    "단계":            {"select": {"options": [
        {"name": "🟢 진행 중", "color": "green"},
        {"name": "🟡 보류",    "color": "yellow"},
        {"name": "✅ 완료",    "color": "blue"},
        {"name": "❌ 중단",    "color": "red"},
    ]}},
    "진행상황":        {"select": {"options": [
        {"name": "🟢 정상", "color": "green"},
        {"name": "🟡 지연", "color": "yellow"},
        {"name": "🔴 위험", "color": "red"},
    ]}},
    "마지막 업데이트": {"date": {}},
    "기여자":          {"people": {}},
}


def main():
    print(f"부모 페이지 아래 '프로젝트' 데이터베이스를 생성합니다 (parent: {PARENT_ID})")
    db = client.databases.create(
        parent={"type": "page_id", "page_id": PARENT_ID},
        title=[{"type": "text", "text": {"content": "프로젝트"}}],
        properties=INITIAL_PROPERTIES,
    )
    db_id = db["id"]
    print(f"  ✓ 데이터베이스 생성됨: {db_id}")
    print(f"  ✓ URL: {db.get('url', '(unknown)')}")

    # Step 2: patch in the self-referencing 의존 프로젝트 relation
    print("의존 프로젝트 관계 속성을 추가합니다 (self-reference)...")
    client.databases.update(
        database_id=db_id,
        properties={
            "의존 프로젝트": {
                "relation": {
                    "database_id": db_id,
                    "single_property": {},
                },
            },
        },
    )
    print("  ✓ 의존 프로젝트 속성 추가됨")

    print()
    print("=" * 60)
    print(f"완료. 아래 줄을 .env에 추가하세요:")
    print()
    print(f"NOTION_PROJECTS_DB_ID={db_id}")
    print()
    print("다음 단계:")
    print("  1. Notion에서 '프로젝트' 데이터베이스 페이지를 열고")
    print("     ••• → Connections → 'kimbiseo' 통합 추가")
    print("  2. .env에 위 NOTION_PROJECTS_DB_ID 줄 추가 후 봇 재시작")
    print("  3. 6개 뷰 (현재 진행 / 부서별 / 타임라인 / 주의 필요 / 오래된 / 내 프로젝트)는")
    print("     수동으로 Notion UI에서 추가하세요 (스펙 §3.5 참고).")


if __name__ == "__main__":
    main()
