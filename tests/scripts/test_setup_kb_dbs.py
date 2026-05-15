"""Tests for scripts/setup_kb_dbs.py bootstrap script."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def test_creates_two_databases_with_expected_properties():
    """Bootstrap creates Capture Log + Topic Dossiers DBs with correct schemas."""
    from scripts import setup_kb_dbs

    mock_client = MagicMock()
    mock_client.databases.create.side_effect = [
        {"id": "capture-log-uuid-1234"},
        {"id": "dossiers-uuid-5678"},
    ]

    capture_id, dossiers_id = setup_kb_dbs.bootstrap(
        client=mock_client,
        parent_page_id="parent-page-uuid",
    )

    assert capture_id == "capture-log-uuid-1234"
    assert dossiers_id == "dossiers-uuid-5678"
    assert mock_client.databases.create.call_count == 2

    # First call: Capture Log
    first_kwargs = mock_client.databases.create.call_args_list[0].kwargs
    props = first_kwargs["properties"]
    # Title property uses 제목 or has a title key
    assert "제목" in props
    assert "타입" in props
    assert "키워드" in props
    assert "출처 URL" in props
    assert "created_by" in props

    # Second call: Topic Dossiers
    second_kwargs = mock_client.databases.create.call_args_list[1].kwargs
    props = second_kwargs["properties"]
    assert "토픽명" in props
    assert "분류" in props
    assert "신선도" in props
    assert "누적 캡처 수" in props
    assert "created_by" in props


def test_fails_fast_without_parent_page_id():
    from scripts import setup_kb_dbs

    mock_client = MagicMock()
    with pytest.raises(ValueError, match="parent_page_id"):
        setup_kb_dbs.bootstrap(client=mock_client, parent_page_id="")


def test_second_pass_adds_relation_from_log_to_dossiers():
    """After both DBs exist, the script must patch Capture Log with relation → Dossiers."""
    from scripts import setup_kb_dbs

    mock_client = MagicMock()
    mock_client.databases.create.side_effect = [
        {"id": "log-id"},
        {"id": "doss-id"},
    ]

    setup_kb_dbs.bootstrap(client=mock_client, parent_page_id="parent")

    # databases.update should be called once on the log DB with relation to dossiers
    update_calls = mock_client.databases.update.call_args_list
    assert len(update_calls) == 1
    update_kwargs = update_calls[0].kwargs
    assert update_kwargs["database_id"] == "log-id"
    rel_prop = update_kwargs["properties"].get("관련 도시어", {}).get("relation", {})
    assert rel_prop.get("database_id") == "doss-id"
