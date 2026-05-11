"""Notion API wrapper. Each function corresponds to one tool exposed to Claude."""

import os
from notion_client import Client

_client = Client(auth=os.environ.get("NOTION_API_KEY"))


def _extract_title(page: dict) -> str:
    """Notion pages can have the title under any property of type 'title'.
    Database items use the database's title property name; standalone pages
    use 'title'. This helper handles both."""
    props = page.get("properties", {})
    for prop in props.values():
        if prop.get("type") == "title":
            title_parts = prop.get("title", [])
            return "".join(p.get("plain_text", "") for p in title_parts) or "(제목 없음)"
    return "(제목 없음)"


def search(query: str, page_size: int = 10) -> list[dict]:
    """Search pages/databases. Returns a list of {id, title, url, last_edited_time}."""
    page_size = max(1, min(page_size, 20))
    raw = _client.search(query=query, page_size=page_size)
    out = []
    for item in raw.get("results", []):
        out.append({
            "id": item.get("id"),
            "title": _extract_title(item),
            "url": item.get("url", ""),
            "last_edited_time": item.get("last_edited_time", ""),
        })
    return out
