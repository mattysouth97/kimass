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


# ---------------------------------------------------------------------------
# KB-capture: 프로젝트 DB query
# ---------------------------------------------------------------------------

def _projects_db_id() -> str:
    db_id = os.environ.get("NOTION_PROJECTS_DB_ID", "")
    if not db_id:
        raise RuntimeError(
            "NOTION_PROJECTS_DB_ID is not set in .env. "
            "Run scripts/setup_projects_db.py first."
        )
    return db_id


_PROJECT_PROPERTY_RENDERERS = {
    "title":     lambda p: "".join(part.get("plain_text", "") for part in p.get("title", [])),
    "rich_text": lambda p: "".join(part.get("plain_text", "") for part in p.get("rich_text", [])),
    "select":    lambda p: (p.get("select") or {}).get("name", ""),
    "date":      lambda p: ((p.get("date") or {}).get("start") or ""),
    "people":    lambda p: (
        {"id": p["people"][0].get("id", ""), "name": p["people"][0].get("name", "")}
        if p.get("people") else None
    ),
}


def _render_project_property(prop: dict):
    """Render one property dict to a normalized Python value."""
    ptype = prop.get("type", "")
    renderer = _PROJECT_PROPERTY_RENDERERS.get(ptype)
    if renderer is None:
        return ""
    return renderer(prop)


# Cached after first lookup. Resolved once per process from
# databases.retrieve(database_id).data_sources[0].id.
_PROJECTS_DATA_SOURCE_ID: str | None = None


def _projects_data_source_id() -> str:
    """Resolve the data source ID for the 프로젝트 database. Cached for the process.

    Modern Notion API (2024+) routes queries through data_sources, not databases
    directly; each database has one or more data sources. We use the first.
    """
    global _PROJECTS_DATA_SOURCE_ID
    if _PROJECTS_DATA_SOURCE_ID is not None:
        return _PROJECTS_DATA_SOURCE_ID
    db = _client.databases.retrieve(database_id=_projects_db_id())
    sources = db.get("data_sources", [])
    if not sources:
        raise RuntimeError(
            "프로젝트 데이터베이스에 data_source가 없습니다. "
            f"DB ID: {_projects_db_id()}"
        )
    _PROJECTS_DATA_SOURCE_ID = sources[0]["id"]
    return _PROJECTS_DATA_SOURCE_ID


def db_query_projects(filter: dict, limit: int = 10, data_source_id: str | None = None) -> list[dict]:
    """Query the 프로젝트 database via the data_sources endpoint.

    Returns a list of normalized records with keys: id, url, 제목, 단계, 진행상황,
    담당자, 마지막 업데이트. Missing properties default to "" (or None for 담당자).
    Pagination drained automatically; limit is a soft cap.
    """
    target = data_source_id or _projects_data_source_id()
    out: list[dict] = []
    cursor = None
    while True:
        kwargs = {"data_source_id": target, "page_size": min(limit, 100)}
        if filter:
            kwargs["filter"] = filter
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = _client.data_sources.query(**kwargs)
        for item in resp.get("results", []):
            props = item.get("properties", {})
            record = {
                "id":              item.get("id", ""),
                "url":             item.get("url", ""),
                "제목":            _render_project_property(props.get("제목", {})),
                "단계":            _render_project_property(props.get("단계", {})),
                "진행상황":        _render_project_property(props.get("진행상황", {})),
                "담당자":          _render_project_property(props.get("담당자", {})),
                "마지막 업데이트": _render_project_property(props.get("마지막 업데이트", {})),
            }
            out.append(record)
            if len(out) >= limit:
                return out
        if not resp.get("has_more"):
            break
        cursor = resp.get("next_cursor")
    return out


# ---------------------------------------------------------------------------
# KB-capture: 프로젝트 DB property update
# ---------------------------------------------------------------------------

# Only these properties may be written by update_project_properties. The
# safety boundary from the May 11 spec is preserved for human-owned props
# (제목, 한 줄 설명, 담당자, 부서, 시작일, 목표 완료일, 마일스톤) — bot must
# never overwrite those.
_BOT_WRITABLE_PROJECT_PROPS = frozenset({
    "단계",
    "진행상황",
    "마지막 업데이트",
    "기여자",
    "의존 프로젝트",
})


def _build_property_payload(name: str, value):
    """Convert a Python value to a Notion property update payload.

    Property type is determined by name (the 프로젝트 DB schema is fixed).
    Raises TypeError on invalid input types — prevents silent data corruption
    when a string is passed where a list is expected (Python would otherwise
    iterate the string character-by-character).
    """
    if name in ("단계", "진행상황"):
        if not isinstance(value, str):
            raise TypeError(f"{name}은 문자열이어야 합니다. 받은 값: {type(value).__name__}")
        return {"select": {"name": value}}
    if name == "마지막 업데이트":
        if not isinstance(value, str):
            raise TypeError(f"{name}은 날짜 문자열(YYYY-MM-DD)이어야 합니다. 받은 값: {type(value).__name__}")
        return {"date": {"start": value}}
    if name == "기여자":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"{name}은 사용자 ID 리스트여야 합니다. 받은 값: {type(value).__name__}")
        return {"people": [{"id": uid} for uid in value]}
    if name == "의존 프로젝트":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"{name}은 페이지 ID 리스트여야 합니다. 받은 값: {type(value).__name__}")
        return {"relation": [{"id": pid} for pid in value]}
    raise ValueError(f"내부 오류: 알 수 없는 속성 이름 {name!r}")


def update_project_properties(page_id: str, props: dict) -> dict:
    """Update typed properties on a project page.

    Only bot-writable properties are allowed; raises ValueError on any other.
    Returns {"updated_props": [property names that were sent]}.
    """
    not_allowed = set(props.keys()) - _BOT_WRITABLE_PROJECT_PROPS
    if not_allowed:
        raise ValueError(
            f"허용되지 않는 속성: {sorted(not_allowed)}. "
            f"봇은 다음 속성만 쓸 수 있습니다: {sorted(_BOT_WRITABLE_PROJECT_PROPS)}"
        )

    payload = {name: _build_property_payload(name, value) for name, value in props.items()}
    _client.pages.update(page_id=page_id, properties=payload)
    return {"updated_props": list(props.keys())}


def _section_block_ids(page_id: str, heading_text: str) -> tuple:
    """Find the heading block matching heading_text and return (heading_id,
    child_block_ids, children_markdown) where children are all blocks between
    the heading and the next heading_2/heading_3 (or end of page).

    Heading match is plain-text equality after stripping. Emoji preserved.
    Raises RuntimeError if heading not found.
    """
    blocks = _fetch_children_paginated(page_id)
    heading_id = None
    children: list[str] = []
    children_md: list[str] = []
    in_section = False
    needle = heading_text.strip()

    for block in blocks:
        btype = block.get("type", "")
        if btype in ("heading_2", "heading_3"):
            text = _rich_text_to_plain(block.get(btype, {}).get("rich_text", [])).strip()
            if not in_section and text == needle:
                heading_id = block["id"]
                in_section = True
                continue
            if in_section:
                break    # next heading — section ends
        if in_section:
            children.append(block["id"])
            renderer = _BLOCK_RENDERERS.get(btype)
            if renderer:
                children_md.append(renderer(block.get(btype, {})))

    if heading_id is None:
        raise RuntimeError(f"섹션을 찾지 못했습니다: {heading_text!r}")

    return heading_id, children, children_md


def append_to_section(page_id: str, heading_text: str, markdown: str) -> dict:
    """Append markdown blocks immediately after the last block of the named section."""
    heading_id, children, _ = _section_block_ids(page_id, heading_text)
    new_blocks = _markdown_to_blocks(markdown)
    if not new_blocks:
        return {"appended_block_count": 0}

    after = children[-1] if children else heading_id
    resp = _client.blocks.children.append(
        block_id=page_id,
        children=new_blocks,
        after=after,
    )
    return {"appended_block_count": len(resp.get("results", []))}


def clear_section(page_id: str, heading_text: str) -> dict:
    """Delete every block between the heading and the next heading.

    Returns {cleared_block_count, snapshot} — snapshot is the markdown of the
    deleted blocks (one string per block) for paste-back recovery.
    """
    _heading_id, children, children_md = _section_block_ids(page_id, heading_text)
    for cid in children:
        _client.blocks.delete(block_id=cid)
    return {"cleared_block_count": len(children), "snapshot": children_md}


def replace_body_section(page_id: str, heading_text: str, new_markdown: str) -> dict:
    """Clear the named section and append the new markdown in its place.

    Returns {replaced_block_count, snapshot}. Composes clear_section + append_to_section
    so the snapshot-and-restore property of clear_section is preserved end-to-end.
    """
    clear_result = clear_section(page_id, heading_text)
    append_to_section(page_id, heading_text, new_markdown)
    return {
        "replaced_block_count": clear_result["cleared_block_count"],
        "snapshot":             clear_result["snapshot"],
    }
