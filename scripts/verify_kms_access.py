"""Verify that kimbiseo can reach the configured Notion KMS database.

Run as a smoke test after setting KIMBISEO_KMS_DB_ID:
    .venv/Scripts/python.exe scripts/verify_kms_access.py

Exits 0 on success, 1 on failure with a message describing what's wrong.

To find your KMS DB ID:
1. Open the KMS database in Notion as a full page.
2. Copy the URL -- it looks like:
   https://www.notion.so/your-workspace/abcdef1234567890abcdef1234567890?v=...
3. The 32-character hex string between the workspace slug and ?v= is the DB ID.
4. Paste into .env as: KIMBISEO_KMS_DB_ID=abcdef1234567890abcdef1234567890
5. In Notion: open the DB -> "..." menu -> Connections -> add the 'kimbiseo'
   integration with Read+Update+Insert permissions.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Optional


REQUIRED_PROPERTIES = [
    "Name",
    "Source",
    "Original Link",
    "Participants",
    "Date",
    "AI Summary",
    "Tags",
]


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""
    db_title: Optional[str] = None


def check(*, client) -> CheckResult:
    """Verify KMS DB is configured, reachable, and has expected properties."""
    db_id = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not db_id:
        return CheckResult(
            ok=False,
            reason="KIMBISEO_KMS_DB_ID env var not set. See module docstring for how to find it.",
        )

    try:
        db = client.databases.retrieve(database_id=db_id)
    except Exception as e:
        return CheckResult(
            ok=False,
            reason=f"KMS database unreachable ({type(e).__name__}): {e}",
        )

    props = db.get("properties", {})
    missing = [name for name in REQUIRED_PROPERTIES if name not in props]
    if missing:
        return CheckResult(
            ok=False,
            reason=f"KMS database is missing required properties: {', '.join(missing)}",
        )

    title_arr = db.get("title", [])
    title = title_arr[0].get("plain_text", "Untitled") if title_arr else "Untitled"
    return CheckResult(ok=True, db_title=title)


def main() -> int:
    from notion_client import Client
    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.environ.get("NOTION_API_KEY")
    if not api_key:
        print("ERROR: NOTION_API_KEY not set in .env", file=sys.stderr)
        return 1

    client = Client(auth=api_key)
    result = check(client=client)

    if result.ok:
        print(f"KMS access verified. Database: '{result.db_title}'")
        print(f"   Required properties present: {', '.join(REQUIRED_PROPERTIES)}")
        print(f"   AI Summary + Tags will be populated asynchronously by KMSLinter.")
        return 0

    print(f"KMS access check failed: {result.reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
