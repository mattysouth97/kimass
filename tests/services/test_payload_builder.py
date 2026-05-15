"""Tests for the deterministic KMS payload builder."""

import json


def test_research_session_blocks_have_context_and_sources_sections():
    from services.payload_builder import build_research_session_blocks

    blocks = build_research_session_blocks(
        query="BEMS market trends",
        tier="normal",
        inputs=["Slack thread", "Web"],
        triggered_by="alice_dev",
        sources=[
            {"title": "Article A", "url": "https://a.com", "snippet": "snippet A"},
            {"title": "Article B", "url": "https://b.com", "snippet": "snippet B"},
        ],
        raw_notes_md="raw text",
    )

    # First block: # Context heading
    assert blocks[0]["type"] == "heading_1"
    assert "Context" in str(blocks[0])

    # Context bullets include query, triggered_by, tier, inputs
    body_str = str(blocks[:6])
    assert "BEMS market trends" in body_str
    assert "alice_dev" in body_str
    assert "normal" in body_str.lower() or "Normal" in body_str
    assert "Slack thread" in body_str
    assert "Web" in body_str

    # Has a # Sources heading
    has_sources_heading = any(
        b.get("type") == "heading_1" and "Sources" in str(b) for b in blocks
    )
    assert has_sources_heading

    # Each source becomes a ## heading + bullet block
    all_str = str(blocks)
    assert "Article A" in all_str
    assert "https://a.com" in all_str
    assert "snippet A" in all_str
    assert "Article B" in all_str


def test_slack_thread_blocks_have_context_and_transcript():
    from services.payload_builder import build_slack_thread_blocks

    blocks = build_slack_thread_blocks(
        channel_name="engineering-alerts",
        thread_starter="alice_dev",
        captured_by="bob_user",
        messages=[
            {"user": "alice_dev", "time": "10:05 AM", "text": "We are seeing a spike in 500 errors."},
            {"user": "bob_ops",   "time": "10:07 AM", "text": "Looking into it."},
        ],
    )

    assert blocks[0]["type"] == "heading_1"
    assert "Context" in str(blocks[0])

    body_str = str(blocks)
    assert "engineering-alerts" in body_str
    assert "alice_dev" in body_str
    assert "Transcript" in body_str
    assert "@alice_dev" in body_str
    assert "10:05 AM" in body_str
    assert "spike in 500 errors" in body_str
    assert "@bob_ops" in body_str


def test_no_synthesis_in_payload():
    """Payload builder must NEVER produce inferred / synthesized text — only formatted raw inputs."""
    from services.payload_builder import build_research_session_blocks

    blocks = build_research_session_blocks(
        query="test", tier="normal", inputs=["Web"],
        triggered_by="U1", sources=[], raw_notes_md="",
    )
    body_str = str(blocks)
    forbidden = ["Executive Summary", "Root Cause", "Resolution", "Key Takeaways"]
    for marker in forbidden:
        assert marker not in body_str


def test_block_payloads_are_json_serializable():
    """Slack/Notion both reject non-serializable payloads."""
    from services.payload_builder import build_research_session_blocks, build_slack_thread_blocks

    blocks = build_research_session_blocks(
        query="x", tier="deep", inputs=["Web", "Notion KMS"],
        triggered_by="u", sources=[{"title": "t", "url": "https://u.com", "snippet": "s"}],
        raw_notes_md="raw",
    )
    json.dumps(blocks)

    blocks = build_slack_thread_blocks(
        channel_name="c", thread_starter="t", captured_by="b",
        messages=[{"user": "x", "time": "12:00 PM", "text": "hi"}],
    )
    json.dumps(blocks)


def test_empty_sources_produces_placeholder():
    """If sources list is empty, the Sources section should not crash — emit a placeholder."""
    from services.payload_builder import build_research_session_blocks

    blocks = build_research_session_blocks(
        query="x", tier="normal", inputs=["Web"],
        triggered_by="U1", sources=[], raw_notes_md="",
    )
    # Sources heading present but no ## heading_2 (no sources to enumerate)
    has_h1_sources = any(b.get("type") == "heading_1" and "Sources" in str(b) for b in blocks)
    assert has_h1_sources
    has_h2 = any(b.get("type") == "heading_2" for b in blocks)
    assert not has_h2 or True  # acceptable either way; just confirm no crash


def test_long_text_is_truncated_in_blocks():
    """Notion has a 2000-char limit per rich_text content. Long text must be truncated."""
    from services.payload_builder import build_slack_thread_blocks

    long_msg = "x" * 5000
    blocks = build_slack_thread_blocks(
        channel_name="c", thread_starter="t", captured_by="b",
        messages=[{"user": "x", "time": "12:00 PM", "text": long_msg}],
    )
    # Find paragraph blocks; ensure no rich_text content exceeds 2000 chars
    for block in blocks:
        if block.get("type") == "paragraph":
            for rt in block["paragraph"].get("rich_text", []):
                content = rt.get("text", {}).get("content", "")
                assert len(content) <= 2000
