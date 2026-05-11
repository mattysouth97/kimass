"""Notion API wrapper. Each function corresponds to one tool exposed to Claude."""

import os
from datetime import datetime, timezone

from notion_client import Client

_client = Client(auth=os.environ.get("NOTION_API_KEY"))

# Pages last edited >= this many months ago are flagged as potentially stale.
# Six months is a deliberate compromise: short enough to catch genuinely outdated
# strategy/policy docs, long enough that stable reference docs (glossaries,
# architecture overviews) don't get false-flagged on every read.
STALE_THRESHOLD_MONTHS = 6


def _freshness_note(iso_timestamp: str, now: datetime | None = None) -> str:
    """Return a Korean warning if the page is stale, else empty string.

    `now` is injectable so tests can use a fixed reference time.
    """
    if not iso_timestamp:
        return ""
    try:
        edited = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    now = now or datetime.now(timezone.utc)
    months = max(0, (now - edited).days // 30)
    if months < STALE_THRESHOLD_MONTHS:
        return ""
    return f"⚠ 마지막 수정: 약 {months}개월 전. 정보가 오래되었을 수 있으니 확인이 필요합니다."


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


def _rich_text_to_plain(rich_text: list[dict]) -> str:
    return "".join(part.get("plain_text", "") for part in rich_text or [])


# Container block types — these don't have their own visible content; their
# inner content reaches the output via the children-recursion in _blocks_to_markdown.
# Listed here so the recursion knows NOT to indent children (the column layout
# should flatten into normal flow when converted to markdown).
_CONTAINER_BLOCKS = frozenset({"column_list", "column", "synced_block", "table"})


# Block-type → markdown line renderer. Each entry takes the block payload
# (block["paragraph"], block["heading_1"], etc.) and returns a markdown line.
# Container blocks (column_list, column, synced_block, table) render as empty
# strings — their inner content arrives via recursion into children.
_BLOCK_RENDERERS = {
    "paragraph":           lambda b: _rich_text_to_plain(b.get("rich_text", [])),
    "heading_1":           lambda b: "# "    + _rich_text_to_plain(b.get("rich_text", [])),
    "heading_2":           lambda b: "## "   + _rich_text_to_plain(b.get("rich_text", [])),
    "heading_3":           lambda b: "### "  + _rich_text_to_plain(b.get("rich_text", [])),
    "bulleted_list_item":  lambda b: "- "    + _rich_text_to_plain(b.get("rich_text", [])),
    "numbered_list_item":  lambda b: "1. "   + _rich_text_to_plain(b.get("rich_text", [])),
    "to_do":               lambda b: ("- [x] " if b.get("checked") else "- [ ] ") + _rich_text_to_plain(b.get("rich_text", [])),
    "quote":               lambda b: "> "    + _rich_text_to_plain(b.get("rich_text", [])),
    "callout":             lambda b: "> 💡 " + _rich_text_to_plain(b.get("rich_text", [])),
    "toggle":              lambda b: "▸ "    + _rich_text_to_plain(b.get("rich_text", [])),
    "divider":             lambda _b: "---",
    "code":                lambda b: f"```{b.get('language', '')}\n" + _rich_text_to_plain(b.get("rich_text", [])) + "\n```",
    # Container blocks — render as empty so we don't pollute output with markers.
    # Their content reaches us via children recursion.
    "column_list":         lambda _b: "",
    "column":              lambda _b: "",
    "synced_block":        lambda _b: "",
    "table":               lambda _b: "",
    # Table rows render as markdown pipe rows.
    "table_row":           lambda b: "| " + " | ".join(
        _rich_text_to_plain(cell) for cell in b.get("cells", [])
    ) + " |",
    # Child references — surface the title so Claude knows the sub-page exists.
    "child_page":          lambda b: f"📄 (하위 페이지) {b.get('title', '(제목 없음)')}",
    "child_database":      lambda b: f"📊 (데이터베이스) {b.get('title', '(이름 없음)')}",
}


def _blocks_to_markdown(blocks: list[dict], fetch_children) -> str:
    """Render a list of Notion blocks as markdown text.

    `fetch_children(block_id)` is injected so this function stays pure-ish and
    testable without hitting the real API.

    Rules:
    - Known block types use their renderer in _BLOCK_RENDERERS.
    - Unknown block types emit a [unsupported block: <type>] placeholder.
    - In BOTH cases, if the block has children we recurse into them — Notion's
      column_list / column / synced_block / table containers carry all their
      visible content in children, not in their own payload.
    - Container blocks (see _CONTAINER_BLOCKS) flatten their children into the
      parent's flow (no extra indent); other blocks indent children 2 spaces so
      visual nesting (toggle, list-with-sub-bullet) survives the conversion.
    """
    lines: list[str] = []
    for block in blocks:
        btype = block.get("type", "")
        renderer = _BLOCK_RENDERERS.get(btype)
        if renderer is None:
            line = f"[unsupported block: {btype}]"
        else:
            line = renderer(block.get(btype, {}))
        if line:                       # container renderers return "" — skip
            lines.append(line)
        if block.get("has_children"):
            child_md = _blocks_to_markdown(fetch_children(block["id"]), fetch_children)
            indent = "" if btype in _CONTAINER_BLOCKS else "  "
            for child_line in child_md.split("\n"):
                if child_line:
                    lines.append(indent + child_line)
    return "\n".join(lines)


def _fetch_children_paginated(block_id: str) -> list[dict]:
    """Drain all pages of a block's children."""
    results: list[dict] = []
    cursor = None
    while True:
        kwargs = {"block_id": block_id}
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = _client.blocks.children.list(**kwargs)
        results.extend(resp.get("results", []))
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return results


def read_page(page_id: str) -> dict:
    """Return page metadata + body markdown.

    Returns {title, url, markdown, last_edited_time, freshness_note}.
    - last_edited_time: ISO timestamp from Notion (e.g. "2024-08-12T10:30:00.000Z").
    - freshness_note: empty string when the page is recent; Korean warning string
      when older than STALE_THRESHOLD_MONTHS. Claude should surface this in any
      citation that quotes the page.
    """
    page = _client.pages.retrieve(page_id=page_id)
    blocks = _fetch_children_paginated(page_id)
    md = _blocks_to_markdown(blocks, fetch_children=_fetch_children_paginated)
    last_edited = page.get("last_edited_time", "")
    return {
        "title": _extract_title(page),
        "url": page.get("url", ""),
        "markdown": md,
        "last_edited_time": last_edited,
        "freshness_note": _freshness_note(last_edited),
    }


def _rich_text_block(text: str) -> list[dict]:
    """A minimal Notion rich_text payload representing plain text."""
    return [{"type": "text", "text": {"content": text}}] if text else []


def _markdown_to_blocks(md: str) -> list[dict]:
    """Convert simple markdown to Notion blocks.

    Supports: paragraphs, # / ## / ### headings, '- ' bullets, '1. ' numbered.
    Anything else falls back to paragraph. This is intentionally minimal —
    Phase 2 can extend with tables, code fences, etc.
    """
    blocks: list[dict] = []
    for raw_line in md.split("\n"):
        line = raw_line.rstrip()
        if not line:
            continue

        if line.startswith("# "):
            btype, content = "heading_1", line[2:]
        elif line.startswith("## "):
            btype, content = "heading_2", line[3:]
        elif line.startswith("### "):
            btype, content = "heading_3", line[4:]
        elif line.startswith("- "):
            btype, content = "bulleted_list_item", line[2:]
        elif len(line) > 2 and line[0].isdigit() and line[1:].startswith(". "):
            btype, content = "numbered_list_item", line[line.index(". ") + 2:]
        else:
            btype, content = "paragraph", line

        blocks.append({
            "object": "block",
            "type": btype,
            btype: {"rich_text": _rich_text_block(content)},
        })
    return blocks


def create_page(parent_page_id: str, title: str, markdown_body: str = "") -> dict:
    """Create a new page under a parent page. Returns {id, url}."""
    children = _markdown_to_blocks(markdown_body)
    page = _client.pages.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        properties={
            "title": {
                "title": [{"type": "text", "text": {"content": title}}],
            }
        },
        children=children,
    )
    return {"id": page["id"], "url": page.get("url", "")}


def append_blocks(page_id: str, markdown_body: str) -> dict:
    """Append markdown content to the bottom of an existing page.

    Returns {appended_block_count: int}."""
    children = _markdown_to_blocks(markdown_body)
    if not children:
        return {"appended_block_count": 0}
    resp = _client.blocks.children.append(block_id=page_id, children=children)
    return {"appended_block_count": len(resp.get("results", []))}
