"""Notion API wrapper. Each function corresponds to one tool exposed to Claude."""

import logging
import os
from datetime import datetime, timezone

from notion_client import Client

log = logging.getLogger(__name__)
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


def _render_property_value(prop: dict) -> str:
    """Render one Notion property as plain text. Returns "" for empty/skipped.

    Notion has 20+ property types — this handles the ones that carry textual
    content useful to a knowledge-base bot. Lower-value or complex types
    (rollup, relation IDs, file blobs) are summarised or skipped, not raised.
    """
    ptype = prop.get("type", "")
    payload = prop.get(ptype)
    if payload is None:
        return ""

    # Title is already extracted via _extract_title; we skip here so it's not duplicated.
    if ptype == "title":
        return ""
    if ptype == "rich_text":
        return _rich_text_to_plain(payload)
    if ptype in ("select", "status"):
        return payload.get("name", "") if isinstance(payload, dict) else ""
    if ptype == "multi_select":
        return ", ".join(opt.get("name", "") for opt in payload or [])
    if ptype == "date":
        if not isinstance(payload, dict):
            return ""
        start = payload.get("start", "")
        end = payload.get("end")
        return f"{start} ~ {end}" if end else start
    if ptype == "number":
        return str(payload) if payload is not None else ""
    if ptype in ("url", "email", "phone_number"):
        return str(payload or "")
    if ptype == "checkbox":
        return "✓" if payload else "✗"
    if ptype == "people":
        return ", ".join(p.get("name", p.get("id", "")) for p in payload or [])
    if ptype == "files":
        return ", ".join(f.get("name", "") for f in payload or [])
    if ptype in ("created_time", "last_edited_time"):
        return payload[:10] if isinstance(payload, str) else ""
    if ptype in ("created_by", "last_edited_by"):
        return payload.get("name", payload.get("id", "")) if isinstance(payload, dict) else ""
    if ptype == "formula":
        # formula payload shape: {"type": "string|number|boolean|date", "<type>": value}
        ftype = payload.get("type", "") if isinstance(payload, dict) else ""
        return str(payload.get(ftype, "")) if ftype else ""
    if ptype == "unique_id":
        if not isinstance(payload, dict):
            return ""
        prefix = payload.get("prefix") or ""
        num = payload.get("number", "")
        return f"{prefix}-{num}" if prefix else str(num)
    if ptype == "verification":
        return payload.get("state", "") if isinstance(payload, dict) else ""
    if ptype == "relation":
        # Just count related items; resolving titles would need another API call per item.
        return f"({len(payload)} 관련 항목)" if isinstance(payload, list) and payload else ""
    if ptype == "rollup":
        # Rollups can wrap any aggregated type; for PoC we summarise rather than recurse.
        if not isinstance(payload, dict):
            return ""
        rtype = payload.get("type", "")
        if rtype == "number":
            return str(payload.get("number", ""))
        if rtype == "string":
            return str(payload.get("string", ""))
        return ""
    # Unknown property type — skip silently rather than emit a placeholder.
    return ""


def _properties_to_markdown(properties: dict) -> str:
    """Render all non-title properties that have values as a markdown bullet list.

    Empty properties are omitted. Title is skipped (already in result["title"]).
    Returns "" if no property has a renderable value.
    """
    if not properties:
        return ""
    lines: list[str] = []
    for name, prop in properties.items():
        value = _render_property_value(prop)
        if not value:
            continue
        # Inline short values; for long rich_text dump on its own line for readability.
        if "\n" in value or len(value) > 80:
            lines.append(f"- **{name}:**\n  {value}")
        else:
            lines.append(f"- **{name}:** {value}")
    if not lines:
        return ""
    return "## 페이지 속성\n" + "\n".join(lines)


def read_page(page_id: str) -> dict:
    """Return page metadata + body markdown.

    Returns {title, url, markdown, last_edited_time, freshness_note}.

    The markdown combines TWO sources of content:
    1. The page's *properties* (title, rich_text, status, date, tags, etc.).
       Database rows store most of their content here, not in blocks.
    2. The page's *child blocks* (paragraphs, headings, columns, tables, etc.).
       Standalone pages store most of their content here.

    For pages that are database rows, (2) is often empty and (1) carries the
    real text. For standalone pages, the reverse. Combining both ensures we
    surface whatever content actually exists.
    """
    page = _client.pages.retrieve(page_id=page_id)
    blocks = _fetch_children_paginated(page_id)
    body_md = _blocks_to_markdown(blocks, fetch_children=_fetch_children_paginated)
    props_md = _properties_to_markdown(page.get("properties", {}))

    parts: list[str] = []
    if props_md:
        parts.append(props_md)
    if body_md:
        # Add a "## 본문" header only when properties precede the body, so the
        # two sections are visually distinct. A standalone page (no properties)
        # gets its body as the entire markdown with no extra heading.
        parts.append("## 본문\n" + body_md if props_md else body_md)
    md = "\n\n".join(parts)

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


# Notion's pages.create and blocks.children.append both reject payloads
# whose children array exceeds 100 items. Long agent outputs hit this cap
# (118 was the production failure on 2026-05-19). Split before sending.
_NOTION_CHILDREN_LIMIT = 100


def _append_children_paginated(client, page_id: str, children: list) -> None:
    """Append `children` to a page in ≤_NOTION_CHILDREN_LIMIT-sized batches.

    Order is preserved across batches. Empty input is a no-op. If a batch
    raises mid-pagination, the page is left in a partial-write state — we
    surface the partial count to logs so an operator can recognize the
    page as half-written instead of fully-failed, then re-raise.
    """
    written = 0
    try:
        for start in range(0, len(children), _NOTION_CHILDREN_LIMIT):
            batch = children[start : start + _NOTION_CHILDREN_LIMIT]
            client.blocks.children.append(block_id=page_id, children=batch)
            written += len(batch)
    except Exception:
        if written > 0:
            log.warning(
                "notion partial write: %d/%d blocks appended to %s before error",
                written, len(children), page_id,
            )
        raise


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
        children=children[:_NOTION_CHILDREN_LIMIT],
    )
    if len(children) > _NOTION_CHILDREN_LIMIT:
        _append_children_paginated(
            _client, page["id"], children[_NOTION_CHILDREN_LIMIT:],
        )
    return {"id": page["id"], "url": page.get("url", "")}


def append_blocks(page_id: str, markdown_body: str) -> dict:
    """Append markdown content to the bottom of an existing page.

    Returns {appended_block_count: int}."""
    children = _markdown_to_blocks(markdown_body)
    if not children:
        return {"appended_block_count": 0}
    _append_children_paginated(_client, page_id, children)
    return {"appended_block_count": len(children)}


# ---------------------------------------------------------------------------
# Schema-agnostic database operations.
# These adapt to whatever Notion schema exists — no fixed property assumptions.
# ---------------------------------------------------------------------------


def _resolve_data_source_id(maybe_db_or_ds_id: str) -> str:
    """Accept either a database_id or data_source_id. Return the data_source_id.

    If the argument is a database_id, looks up the first data source's id via
    databases.retrieve. If it's already a data_source_id, returns it unchanged
    (verified by trying data_sources.retrieve).
    """
    # Try data_sources.retrieve first — cheaper, no extra fields to fetch.
    try:
        _client.data_sources.retrieve(data_source_id=maybe_db_or_ds_id)
        return maybe_db_or_ds_id
    except Exception:
        pass
    # Fall back to treating it as a database_id.
    db = _client.databases.retrieve(database_id=maybe_db_or_ds_id)
    sources = db.get("data_sources", [])
    if not sources:
        raise RuntimeError(
            f"데이터베이스 {maybe_db_or_ds_id}에 data_source가 없습니다."
        )
    return sources[0]["id"]


def query_database(
    data_source_id: str,
    filter: dict | None = None,
    sorts: list | None = None,
    limit: int = 20,
) -> list[dict]:
    """Query any Notion data source generically. No schema assumptions.

    Accepts either a `data_source_id` or a `database_id` and resolves transparently.
    Returns up to `limit` rows. Each row is:
        {id, url, last_edited_time, properties: {name: rendered_value, ...}}

    Uses the existing `_render_property_value` so all 20+ Notion property types
    are handled (title, rich_text, number, select, status, multi_select, date,
    people, relation, checkbox, url, email, formula, rollup, unique_id, etc.).
    Empty/null values render to "".

    Pagination is drained automatically; `limit` is a soft cap.
    """
    target = _resolve_data_source_id(data_source_id)
    out: list[dict] = []
    cursor: str | None = None
    while True:
        kwargs: dict = {"data_source_id": target, "page_size": min(max(limit, 1), 100)}
        if filter:
            kwargs["filter"] = filter
        if sorts:
            kwargs["sorts"] = sorts
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = _client.data_sources.query(**kwargs)
        for item in resp.get("results", []):
            props_raw = item.get("properties", {})
            title = _extract_title(item)
            properties: dict[str, str] = {}
            for name, prop in props_raw.items():
                value = _render_property_value(prop)
                if value:
                    properties[name] = value
            # Title is also surfaced as a top-level convenience.
            out.append({
                "id":               item.get("id", ""),
                "url":              item.get("url", ""),
                "title":            title,
                "last_edited_time": item.get("last_edited_time", ""),
                "properties":       properties,
            })
            if len(out) >= limit:
                return out
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return out


def _build_typed_property_payload(prop_type: str, value):
    """Given a Notion property type and a Python value, build the API update payload.

    Handles the common property types. Unknown types raise ValueError so the caller
    knows to skip them. Strings vs lists are validated where it matters.
    """
    if prop_type == "title":
        if not isinstance(value, str):
            raise TypeError(f"title은 문자열이어야 합니다. 받은 값: {type(value).__name__}")
        return {"title": [{"type": "text", "text": {"content": value}}]}
    if prop_type == "rich_text":
        if not isinstance(value, str):
            raise TypeError(f"rich_text는 문자열이어야 합니다.")
        return {"rich_text": [{"type": "text", "text": {"content": value}}]}
    if prop_type == "number":
        if not isinstance(value, (int, float)):
            raise TypeError(f"number는 숫자여야 합니다.")
        return {"number": value}
    if prop_type == "select":
        if not isinstance(value, str):
            raise TypeError(f"select는 문자열(옵션 이름)이어야 합니다.")
        return {"select": {"name": value}}
    if prop_type == "status":
        if not isinstance(value, str):
            raise TypeError(f"status는 문자열(옵션 이름)이어야 합니다.")
        return {"status": {"name": value}}
    if prop_type == "multi_select":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"multi_select는 옵션 이름 리스트여야 합니다.")
        return {"multi_select": [{"name": v} for v in value]}
    if prop_type == "date":
        # value can be a string (start only) or dict {start, end}
        if isinstance(value, str):
            return {"date": {"start": value}}
        if isinstance(value, dict):
            payload = {"start": value["start"]}
            if value.get("end"):
                payload["end"] = value["end"]
            return {"date": payload}
        raise TypeError(f"date는 문자열(start) 또는 {{start, end}} dict여야 합니다.")
    if prop_type == "people":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"people은 사용자 ID 리스트여야 합니다.")
        return {"people": [{"id": uid} for uid in value]}
    if prop_type == "relation":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"relation은 페이지 ID 리스트여야 합니다.")
        return {"relation": [{"id": pid} for pid in value]}
    if prop_type == "checkbox":
        if not isinstance(value, bool):
            raise TypeError(f"checkbox는 boolean이어야 합니다.")
        return {"checkbox": value}
    if prop_type in ("url", "email", "phone_number"):
        if not isinstance(value, str):
            raise TypeError(f"{prop_type}은 문자열이어야 합니다.")
        return {prop_type: value}
    raise ValueError(f"지원하지 않는 속성 타입: {prop_type!r}")


def update_page_properties(page_id: str, props: dict) -> dict:
    """Update any properties on any Notion page generically.

    Discovers each property's TYPE by reading the page's parent data source schema,
    then builds the payload accordingly. No allowlist — Claude decides what to set.

    Returns {"updated": [names...], "skipped": [{"name": ..., "reason": "..."}]}.
    Properties that don't exist on the data source are skipped (not errors).
    Type-mismatch errors raise — caller should see a clean message.
    """
    # First, discover the schema. The page is parented either by a data_source
    # (modern) or a database_id (legacy). We try to find the data source either way.
    page = _client.pages.retrieve(page_id=page_id)
    parent = page.get("parent", {})
    ds_id = parent.get("data_source_id") or _resolve_data_source_id(
        parent.get("database_id", "")
    )
    ds = _client.data_sources.retrieve(data_source_id=ds_id)
    schema = ds.get("properties", {})

    payload: dict = {}
    skipped: list[dict] = []
    for name, value in props.items():
        spec = schema.get(name)
        if not spec:
            skipped.append({"name": name, "reason": "존재하지 않는 속성"})
            continue
        ptype = spec.get("type", "")
        try:
            payload[name] = _build_typed_property_payload(ptype, value)
        except (TypeError, ValueError) as e:
            skipped.append({"name": name, "reason": str(e)})

    if payload:
        _client.pages.update(page_id=page_id, properties=payload)

    return {"updated": list(payload.keys()), "skipped": skipped}


def archive_page(page_id: str) -> dict:
    """Archive (soft-delete) a Notion page.

    Notion treats archival as a property update with archived=True. The
    page is hidden from views but recoverable via the Notion UI for 30
    days. There is no hard-delete API.

    Args:
        page_id: The Notion page ID (UUID or hyphen-free 32-char).

    Returns:
        Dict with id, archived (always True on success), and url
        (may be empty if Notion omits it in the response).
    """
    resp = _client.pages.update(page_id=page_id, archived=True)
    return {
        "id": resp["id"],
        "archived": True,
        "url": resp.get("url", ""),
    }
