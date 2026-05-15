"""Tests for the F-C hybrid Block Kit + mrkdwn response composer."""

import json


def test_research_result_card_has_header_and_sources():
    from services import response_blocks

    blocks = response_blocks.research_result_card(
        query="BEMS 시장 동향",
        synthesis="## 핵심 결론\n시장 성장세 유지...",
        kms_page_url="https://notion.so/k1",
        sources=[
            type("S", (), {"url": "https://a.com", "title": "Source A"}),
            type("S", (), {"url": "https://b.com", "title": "Source B"}),
        ],
    )
    # First block is a header with the query
    assert blocks[0]["type"] == "header"
    assert "BEMS 시장 동향" in blocks[0]["text"]["text"]
    # Synthesis appears in a section block
    section_blocks = [b for b in blocks if b["type"] == "section"]
    assert any("핵심 결론" in str(b) for b in section_blocks)
    # KMS page link is in an action block
    action_blocks = [b for b in blocks if b["type"] == "actions"]
    assert len(action_blocks) >= 1
    assert any("notion.so/k1" in str(b) for b in blocks)
    # Sources appear in a context block
    context_blocks = [b for b in blocks if b["type"] == "context"]
    assert len(context_blocks) >= 1
    assert "Source A" in str(context_blocks[0])


def test_progress_update_card_shows_round_and_total():
    from services import response_blocks

    blocks = response_blocks.progress_update_card(round_num=2, total=4, status="핵심 소스 심층 조사")
    text = str(blocks)
    assert "2/4" in text or "2 / 4" in text
    assert "핵심 소스 심층 조사" in text


def test_capture_ack_is_compact():
    from services import response_blocks

    blocks = response_blocks.capture_ack(
        log_title="2026-05-16 14:22 — BEMS 동향",
        log_url="https://notion.so/log-1",
    )
    assert len(blocks) <= 3
    assert blocks[0]["type"] == "section"
    assert "📓" in str(blocks)


def test_kms_update_card_shows_change_summary():
    from services import response_blocks

    blocks = response_blocks.kms_update_card(
        page_name="[Research] BEMS 시장 동향",
        page_url="https://notion.so/k1",
        change_summary="2026-05-16 신규 정보 추가",
    )
    assert any("BEMS" in str(b) for b in blocks)
    assert any("notion.so/k1" in str(b) for b in blocks)
    assert any("2026-05-16" in str(b) for b in blocks)


def test_conversational_returns_mrkdwn_string():
    from services import response_blocks

    result = response_blocks.conversational("네, 알겠습니다.")
    assert isinstance(result, str)
    assert "네, 알겠습니다." in result


def test_block_kit_payloads_are_valid_json_serializable():
    """Slack rejects payloads with non-JSON-serializable content."""
    from services import response_blocks

    blocks = response_blocks.research_result_card(
        query="x", synthesis="y", kms_page_url="https://z.com", sources=[],
    )
    json.dumps(blocks)

    blocks = response_blocks.progress_update_card(round_num=1, total=4, status="x")
    json.dumps(blocks)

    blocks = response_blocks.capture_ack(log_title="x", log_url="https://y.com")
    json.dumps(blocks)

    blocks = response_blocks.kms_update_card(
        page_name="x", page_url="https://y.com", change_summary="x",
    )
    json.dumps(blocks)


def test_research_result_truncates_long_synthesis():
    """Section block has 3000-char limit; long synthesis must be safely truncated."""
    from services import response_blocks

    long_synthesis = "x" * 5000
    blocks = response_blocks.research_result_card(
        query="q", synthesis=long_synthesis, kms_page_url="", sources=[],
    )
    # Find section blocks and verify each text payload is <= 3000 chars
    for b in blocks:
        if b.get("type") == "section":
            text = b.get("text", {}).get("text", "")
            assert len(text) <= 3000


def test_research_result_card_works_with_dict_sources():
    """Sources may be dicts (from web_search) or objects (from tests). Both should work."""
    from services import response_blocks

    blocks = response_blocks.research_result_card(
        query="q", synthesis="s", kms_page_url="",
        sources=[
            {"title": "Source A", "url": "https://a.com"},
            {"title": "Source B", "url": "https://b.com"},
        ],
    )
    blocks_str = str(blocks)
    assert "Source A" in blocks_str
    assert "Source B" in blocks_str
    import json
    json.dumps(blocks)
