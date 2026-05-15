"""Tests for scripts/verify_kms_access.py."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def test_check_fails_when_db_id_missing(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.delenv("KIMBISEO_KMS_DB_ID", raising=False)
    result = verify_kms_access.check(client=MagicMock())

    assert result.ok is False
    assert "KIMBISEO_KMS_DB_ID" in result.reason


def test_check_fails_when_db_unreachable(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    client.databases.retrieve.side_effect = Exception("HTTP 404 - not found")

    result = verify_kms_access.check(client=client)
    assert result.ok is False
    reason_lower = result.reason.lower()
    assert "404" in result.reason or "unreachable" in reason_lower


def test_check_warns_on_missing_required_properties(monkeypatch):
    """KMS DB exists but is missing one of the required properties."""
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    client.databases.retrieve.return_value = {
        "id": "dbid-1234",
        "title": [{"plain_text": "Test KMS DB"}],
        "properties": {
            "Name": {"type": "title"},
            "Source": {"type": "select"},
            # Missing Original Link, Participants, Date, AI Summary, Tags
        },
    }

    result = verify_kms_access.check(client=client)
    assert result.ok is False
    assert "Original Link" in result.reason
    assert "Participants" in result.reason
    assert "Date" in result.reason


def test_check_passes_when_all_properties_present(monkeypatch):
    from scripts import verify_kms_access

    monkeypatch.setenv("KIMBISEO_KMS_DB_ID", "dbid-1234")
    client = MagicMock()
    client.databases.retrieve.return_value = {
        "id": "dbid-1234",
        "title": [{"plain_text": "TheKIE KMS"}],
        "properties": {
            "Name": {"type": "title"},
            "Source": {"type": "select"},
            "Original Link": {"type": "url"},
            "Participants": {"type": "multi_select"},
            "Date": {"type": "date"},
            "AI Summary": {"type": "rich_text"},
            "Tags": {"type": "multi_select"},
        },
    }

    result = verify_kms_access.check(client=client)
    assert result.ok is True
    assert result.db_title == "TheKIE KMS"
