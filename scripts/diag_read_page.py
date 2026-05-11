"""One-off diagnostic: dump the raw block tree + rendered markdown for one page.

Run from project root with the venv:
    .\.venv\Scripts\python.exe scripts\diag_read_page.py <page-id-or-url>

Reports:
- The page metadata (title, last_edited_time, url)
- The full block tree (every block type encountered, with has_children)
- The rendered markdown that would be sent to Claude

Useful when a page Claude thinks is "empty" actually has content in the UI —
shows whether the gap is at the API layer or our rendering layer.
"""

import json
import os
import re
import sys

# Force UTF-8 stdout so Korean / en-dashes / smart quotes don't crash on cp949 Windows consoles.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

# Allow `from services import notion` when run as a script from scripts/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from services import notion


def extract_page_id(arg: str) -> str:
    """Accept either a 32-char hex ID or a Notion URL and return the 32-char ID."""
    arg = arg.strip()
    # 32 hex chars at the end of any URL path
    m = re.search(r"([0-9a-f]{32})$", arg.lower())
    if m:
        return m.group(1)
    # Already a UUID?
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", arg.lower())
    if m:
        return m.group(1)
    return arg


def walk_tree(block_id: str, depth: int = 0, max_depth: int = 6) -> None:
    """Print one line per block with type + a snippet of content."""
    if depth > max_depth:
        print("  " * depth + "... (max depth)")
        return
    children = notion._fetch_children_paginated(block_id)
    if not children:
        print("  " * depth + "(no children)")
        return
    for b in children:
        btype = b.get("type", "?")
        payload = b.get(btype, {})
        text_snippet = ""
        if isinstance(payload, dict):
            rt = payload.get("rich_text", [])
            if rt:
                text_snippet = "".join(p.get("plain_text", "") for p in rt)[:60]
        flag = " 🌿(has_children)" if b.get("has_children") else ""
        snippet_part = f"  | {text_snippet!r}" if text_snippet else ""
        print(f"{'  ' * depth}- {btype}{flag}{snippet_part}")
        if b.get("has_children"):
            walk_tree(b["id"], depth + 1, max_depth)


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts\\diag_read_page.py <page-id-or-url>")
        sys.exit(1)

    page_id = extract_page_id(sys.argv[1])
    print(f"=== Page ID: {page_id} ===\n")

    print("=== Page metadata ===")
    try:
        page = notion._client.pages.retrieve(page_id=page_id)
        print(json.dumps({
            "id": page.get("id"),
            "url": page.get("url"),
            "last_edited_time": page.get("last_edited_time"),
            "created_time": page.get("created_time"),
            "archived": page.get("archived"),
            "in_trash": page.get("in_trash"),
        }, indent=2, ensure_ascii=False))
        title = notion._extract_title(page)
        print(f"Title: {title!r}")
    except Exception as e:
        print(f"pages.retrieve failed: {e}")
        sys.exit(2)

    print("\n=== Full block tree ===")
    walk_tree(page_id)

    print("\n=== Rendered markdown (what Claude sees) ===")
    try:
        result = notion.read_page(page_id)
        print(f"title:             {result['title']!r}")
        print(f"url:               {result['url']!r}")
        print(f"last_edited_time:  {result['last_edited_time']!r}")
        print(f"freshness_note:    {result['freshness_note']!r}")
        print(f"markdown length:   {len(result['markdown'])} chars")
        print("--- markdown body ---")
        print(result["markdown"] if result["markdown"] else "(EMPTY)")
        print("--- end markdown ---")
    except Exception as e:
        print(f"read_page failed: {e}")
        sys.exit(3)


if __name__ == "__main__":
    main()
