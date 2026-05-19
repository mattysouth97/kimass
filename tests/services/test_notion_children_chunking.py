"""Tests for Notion children-block pagination.

Regression for the production failure surfaced 2026-05-19:
  APIErrorCode.ValidationError: body.children.length should be <= 100,
  instead was 118.
The Notion API rejects pages.create / blocks.children.append payloads
with more than 100 children per request. Long agent outputs hit this
cap and the entire write fails. Fix: split the children list and
paginate the overflow via blocks.children.append.
"""

from unittest.mock import MagicMock

from services import notion as notion_mod


def test_constant_matches_notion_api_cap():
    """If Notion ever raises the cap, change this constant in one place."""
    assert notion_mod._NOTION_CHILDREN_LIMIT == 100


def test_append_paginated_below_cap_sends_one_call():
    client = MagicMock()
    client.blocks.children.append.return_value = {"results": [1, 2, 3]}
    notion_mod._append_children_paginated(
        client, page_id="p1", children=[{"x": i} for i in range(50)],
    )
    assert client.blocks.children.append.call_count == 1
    call = client.blocks.children.append.call_args
    assert call.kwargs["block_id"] == "p1"
    assert len(call.kwargs["children"]) == 50


def test_append_paginated_at_cap_sends_one_call():
    """Exactly 100 children should still be a single call."""
    client = MagicMock()
    notion_mod._append_children_paginated(
        client, page_id="p", children=[{"x": i} for i in range(100)],
    )
    assert client.blocks.children.append.call_count == 1


def test_append_paginated_above_cap_splits_into_batches():
    """118 children → 100 + 18 across two calls. Mirrors the bot-log failure."""
    client = MagicMock()
    notion_mod._append_children_paginated(
        client, page_id="p", children=[{"x": i} for i in range(118)],
    )
    assert client.blocks.children.append.call_count == 2
    sizes = [
        len(c.kwargs["children"])
        for c in client.blocks.children.append.call_args_list
    ]
    assert sizes == [100, 18]


def test_append_paginated_multi_batch_preserves_order():
    """Order must be preserved across batches; out-of-order writes would
    scramble the document. 250 children → 100/100/50 in that order."""
    client = MagicMock()
    children = [{"i": i} for i in range(250)]
    notion_mod._append_children_paginated(
        client, page_id="p", children=children,
    )
    sent = []
    for call in client.blocks.children.append.call_args_list:
        sent.extend(call.kwargs["children"])
    assert [c["i"] for c in sent] == list(range(250))


def test_append_paginated_empty_is_noop():
    client = MagicMock()
    notion_mod._append_children_paginated(
        client, page_id="p", children=[],
    )
    assert client.blocks.children.append.call_count == 0


def test_create_page_below_cap_single_create_call(monkeypatch):
    """Small pages should not trigger any extra append calls."""
    fake_client = MagicMock()
    fake_client.pages.create.return_value = {"id": "newpage", "url": "https://n/p"}
    monkeypatch.setattr(notion_mod, "_client", fake_client)
    monkeypatch.setattr(
        notion_mod, "_markdown_to_blocks",
        lambda md: [{"object": "block", "type": "paragraph"} for _ in range(30)],
    )
    notion_mod.create_page("parent", "title", "body")
    assert fake_client.pages.create.call_count == 1
    assert fake_client.blocks.children.append.call_count == 0


def test_create_page_above_cap_paginates_overflow(monkeypatch):
    """118 children → 1 pages.create with 100 + 1 blocks.children.append with 18."""
    fake_client = MagicMock()
    fake_client.pages.create.return_value = {"id": "newpage", "url": "https://n/p"}
    monkeypatch.setattr(notion_mod, "_client", fake_client)
    monkeypatch.setattr(
        notion_mod, "_markdown_to_blocks",
        lambda md: [{"object": "block", "type": "paragraph", "i": i} for i in range(118)],
    )
    out = notion_mod.create_page("parent", "title", "body")
    assert fake_client.pages.create.call_count == 1
    assert len(fake_client.pages.create.call_args.kwargs["children"]) == 100
    assert fake_client.blocks.children.append.call_count == 1
    assert len(fake_client.blocks.children.append.call_args.kwargs["children"]) == 18
    assert out["id"] == "newpage"


def test_append_blocks_above_cap_paginates(monkeypatch):
    """append_blocks should also chunk large markdown bodies."""
    fake_client = MagicMock()
    fake_client.blocks.children.append.return_value = {"results": []}
    monkeypatch.setattr(notion_mod, "_client", fake_client)
    monkeypatch.setattr(
        notion_mod, "_markdown_to_blocks",
        lambda md: [{"object": "block", "type": "paragraph"} for _ in range(250)],
    )
    notion_mod.append_blocks("pgid", "long markdown")
    assert fake_client.blocks.children.append.call_count == 3


def test_partial_write_logs_progress_and_reraises(caplog):
    """If batch 2 of 3 raises, the partial write must be visible in logs so
    an operator can recognize the page as half-written. The exception is
    re-raised so callers don't silently treat partial as success."""
    client = MagicMock()
    calls = {"n": 0}

    def _append(block_id, children):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated 500")

    client.blocks.children.append.side_effect = _append

    import logging
    with caplog.at_level(logging.WARNING, logger="services.notion"):
        try:
            notion_mod._append_children_paginated(
                client, page_id="abc",
                children=[{"i": i} for i in range(250)],
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected RuntimeError to propagate")

    msgs = [r.getMessage() for r in caplog.records]
    assert any("partial write" in m and "100/250" in m for m in msgs), msgs
