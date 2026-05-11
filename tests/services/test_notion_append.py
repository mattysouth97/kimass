"""Tests for services.notion.append_blocks()."""

from unittest.mock import patch

from services.notion import append_blocks


@patch("services.notion._client")
def test_append_blocks_returns_count(mock_client):
    mock_client.blocks.children.append.return_value = {"results": [{"id": "b1"}, {"id": "b2"}]}

    result = append_blocks(page_id="page-1", markdown_body="- one\n- two")

    assert result == {"appended_block_count": 2}


@patch("services.notion._client")
def test_append_blocks_passes_correct_payload(mock_client):
    mock_client.blocks.children.append.return_value = {"results": [{}, {}, {}]}

    append_blocks(page_id="page-1", markdown_body="# Title\nbody line")

    kwargs = mock_client.blocks.children.append.call_args.kwargs
    assert kwargs["block_id"] == "page-1"
    assert len(kwargs["children"]) == 2
    assert kwargs["children"][0]["type"] == "heading_1"
    assert kwargs["children"][1]["type"] == "paragraph"


@patch("services.notion._client")
def test_append_blocks_empty_body_is_a_noop(mock_client):
    result = append_blocks(page_id="page-1", markdown_body="")

    mock_client.blocks.children.append.assert_not_called()
    assert result == {"appended_block_count": 0}
