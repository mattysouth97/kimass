"""Deterministic KMS page-body block builder.

The KMS pipeline (KMSLinter/PageReviser) handles AI synthesis. This module
formats raw inputs (Slack thread messages, web research sources) into the
prescribed KMS body shape:

  # Context  (bulleted metadata)
  # Transcript  OR  # Sources + # Raw Notes  (raw structured content)

NO LLM calls. NO decisions. Just formatting.
"""
from __future__ import annotations
from typing import Iterable


# Notion rich_text content has a ~2000-char per-element limit. Truncate defensively.
_MAX_CONTENT_CHARS = 1900


def _heading_1(text: str) -> dict:
    return {
        "type": "heading_1",
        "heading_1": {"rich_text": [{"type": "text", "text": {"content": text[:_MAX_CONTENT_CHARS]}}]},
    }


def _heading_2(text: str) -> dict:
    return {
        "type": "heading_2",
        "heading_2": {"rich_text": [{"type": "text", "text": {"content": text[:_MAX_CONTENT_CHARS]}}]},
    }


def _bullet(text: str) -> dict:
    return {
        "type": "bulleted_list_item",
        "bulleted_list_item": {"rich_text": _rt(text)},
    }


def _paragraph(text: str) -> dict:
    return {
        "type": "paragraph",
        "paragraph": {"rich_text": _rt(text)},
    }


def _rt(text: str) -> list:
    """Build a rich_text array from a string, handling bold ** ** markers.

    Truncates each chunk to _MAX_CONTENT_CHARS.
    """
    if "**" not in text:
        return [{"type": "text", "text": {"content": text[:_MAX_CONTENT_CHARS]}}]

    parts = []
    chunks = text.split("**")
    for i, chunk in enumerate(chunks):
        if not chunk:
            continue
        parts.append({
            "type": "text",
            "text": {"content": chunk[:_MAX_CONTENT_CHARS]},
            "annotations": {"bold": i % 2 == 1},
        })
    return parts


def build_research_session_blocks(
    *,
    query: str,
    tier: str,
    inputs,           # Iterable[str]
    triggered_by: str,
    sources: list,
    raw_notes_md: str,
) -> list:
    """Build KMS body blocks for a research session page."""
    inputs_list = list(inputs)
    blocks: list = [
        _heading_1("Context"),
        _bullet(f"**Query:** {query}"),
        _bullet(f"**Triggered by:** @{triggered_by} via 김비서"),
        _bullet(f"**Research tier:** {tier.capitalize()}"),
        _bullet(f"**Inputs:** {', '.join(inputs_list)}"),
        _heading_1("Sources"),
    ]
    if not sources:
        blocks.append(_paragraph("_(No sources captured.)_"))
    else:
        for i, src in enumerate(sources, start=1):
            title = src.get("title", "(no title)")
            url = src.get("url", "")
            snippet = src.get("snippet", "")
            blocks.append(_heading_2(f"Source {i} — {title}"))
            if url:
                blocks.append(_bullet(f"**URL:** {url}"))
            if snippet:
                blocks.append(_paragraph(snippet[:1500]))
    if raw_notes_md:
        blocks.append(_heading_1("Raw Notes"))
        paragraphs = [p.strip() for p in raw_notes_md.split("\n\n") if p.strip()]
        for p in paragraphs[:20]:
            blocks.append(_paragraph(p[:_MAX_CONTENT_CHARS]))
    return blocks


def build_slack_thread_blocks(
    *,
    channel_name: str,
    thread_starter: str,
    captured_by: str,
    messages: list,
) -> list:
    """Build KMS body blocks for a Slack thread capture page."""
    blocks: list = [
        _heading_1("Context"),
        _bullet(f"**Channel:** #{channel_name}"),
        _bullet(f"**Thread Starter:** @{thread_starter}"),
        _bullet(f"**Captured by:** @{captured_by} via 김비서"),
        _heading_1("Transcript"),
    ]
    for msg in messages[:200]:
        user = msg.get("user", "unknown")
        time = msg.get("time", "")
        text = msg.get("text", "")
        line = f"**@{user} ({time}):** {text}"
        blocks.append(_paragraph(line))
    return blocks
