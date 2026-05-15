"""Bootstrap the two kimbiseo KB Notion databases.

Run once after initial deploy:
    .venv/Scripts/python.exe scripts/setup_kb_dbs.py

Requires env: NOTION_API_KEY, NOTION_KB_PARENT_PAGE_ID.
Outputs: UUIDs of the two created databases. Paste them into .env as
KIMBISEO_KB_CAPTURE_LOG_DB_ID and KIMBISEO_KB_DOSSIERS_DB_ID.
"""
from __future__ import annotations

import os
import sys
from typing import Tuple


def _capture_log_schema() -> dict:
    return {
        "제목": {"title": {}},
        "타입": {"select": {"options": [
            {"name": "web_research", "color": "blue"},
            {"name": "dossier_seed", "color": "green"},
            {"name": "user_capture", "color": "orange"},
            {"name": "g2b_query", "color": "purple"},
        ]}},
        "키워드": {"multi_select": {}},
        "출처 URL": {"url": {}},
        "created_by": {"rich_text": {}},
        # 관련 도시어 (relation) added in a second pass after dossiers DB exists
    }


def _dossiers_schema() -> dict:
    return {
        "토픽명": {"title": {}},
        "분류": {"select": {"options": [
            {"name": "시장 동향",  "color": "blue"},
            {"name": "경쟁사",     "color": "red"},
            {"name": "정책·규제",  "color": "purple"},
            {"name": "기술",       "color": "green"},
            {"name": "사내 역량",  "color": "orange"},
            {"name": "기타",       "color": "gray"},
        ]}},
        "키워드": {"multi_select": {}},
        "신선도": {"date": {}},
        "누적 캡처 수": {"number": {"format": "number"}},
        "created_by": {"rich_text": {}},
    }


def bootstrap(*, client, parent_page_id: str) -> Tuple[str, str]:
    """Create Capture Log + Topic Dossiers DBs under parent_page_id.

    Returns (capture_log_db_id, dossiers_db_id).
    """
    if not parent_page_id:
        raise ValueError("parent_page_id is required")

    capture_log = client.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": "김비서 Capture Log"}}],
        properties=_capture_log_schema(),
    )
    dossiers = client.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": "김비서 Topic Dossiers"}}],
        properties=_dossiers_schema(),
    )

    # Second pass: add the relation from Capture Log → Dossiers
    client.databases.update(
        database_id=capture_log["id"],
        properties={
            "관련 도시어": {
                "relation": {
                    "database_id": dossiers["id"],
                    "single_property": {},
                }
            },
        },
    )

    return capture_log["id"], dossiers["id"]


def main() -> int:
    from notion_client import Client
    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.environ.get("NOTION_API_KEY")
    parent = os.environ.get("NOTION_KB_PARENT_PAGE_ID")
    if not api_key:
        print("ERROR: NOTION_API_KEY not set", file=sys.stderr)
        return 1
    if not parent:
        print("ERROR: NOTION_KB_PARENT_PAGE_ID not set", file=sys.stderr)
        return 1

    client = Client(auth=api_key)
    capture_id, dossiers_id = bootstrap(client=client, parent_page_id=parent)

    print()
    print("Bootstrap complete. Add these to .env:")
    print(f"KIMBISEO_KB_CAPTURE_LOG_DB_ID={capture_id}")
    print(f"KIMBISEO_KB_DOSSIERS_DB_ID={dossiers_id}")
    print()
    print("Next manual step: in Notion, open each new DB -> ... ->")
    print("   Connections -> add the 'kimbiseo' integration (Read+Update+Insert).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
