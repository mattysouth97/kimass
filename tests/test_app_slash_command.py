"""Tests for the /김비서 slash command handler.

Tests call ``handle_slash_command`` directly (the pure helper extracted from
the Bolt decorator) with a real JobQueue backed by a tmp_path SQLite db.
This avoids standing up a full Bolt app while exercising the real queue logic.
"""

import pytest

from app import handle_slash_command
from services.job_queue import JobQueue


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_command(text: str = "", channel_id: str = "C123") -> dict:
    return {
        "command": "/김비서",
        "text": text,
        "user_id": "U001",
        "channel_id": channel_id,
        "response_url": "https://hooks.slack.com/commands/test",
    }


def _make_queue(tmp_path) -> JobQueue:
    return JobQueue(db_path=str(tmp_path / "jobs.db"))


# ---------------------------------------------------------------------------
# Test 1: status with empty queue shows zero counts
# ---------------------------------------------------------------------------

def test_status_command_with_empty_queue_responds_with_zero_counts(tmp_path):
    with _make_queue(tmp_path) as queue:
        response = handle_slash_command(_make_command("status"), queue)

    assert response["response_type"] == "ephemeral"
    # The blocks text or fallback text must mention the word pending
    content = str(response)
    assert "pending" in content
    # All counts are 0 in an empty queue
    assert "0" in content


# ---------------------------------------------------------------------------
# Test 2: default (no subcommand) falls through to status
# ---------------------------------------------------------------------------

def test_status_command_default_when_no_subcommand(tmp_path):
    with _make_queue(tmp_path) as queue:
        response_default = handle_slash_command(_make_command(""), queue)
        response_status = handle_slash_command(_make_command("status"), queue)

    assert response_default["response_type"] == "ephemeral"
    # Both should produce the same structure (blocks key present)
    assert response_default.get("blocks") is not None
    assert response_status.get("blocks") is not None
    # Both mention pending
    assert "pending" in str(response_default)
    assert "pending" in str(response_status)


# ---------------------------------------------------------------------------
# Test 3: recent command lists pre-populated jobs
# ---------------------------------------------------------------------------

def test_recent_command_lists_jobs(tmp_path):
    with _make_queue(tmp_path) as queue:
        id1 = queue.enqueue({"user_text": "첫 번째 작업 내용입니다"})
        id2 = queue.enqueue({"user_text": "두 번째 작업 내용입니다"})
        id3 = queue.enqueue({"user_text": "세 번째 작업 내용입니다"})
        response = handle_slash_command(_make_command("recent"), queue)

    assert response["response_type"] == "ephemeral"
    content = str(response)
    assert str(id1) in content
    assert str(id2) in content
    assert str(id3) in content


# ---------------------------------------------------------------------------
# Test 4: help command lists all subcommands
# ---------------------------------------------------------------------------

def test_help_command_lists_subcommands(tmp_path):
    with _make_queue(tmp_path) as queue:
        response = handle_slash_command(_make_command("help"), queue)

    assert response["response_type"] == "ephemeral"
    content = response.get("text", "") + str(response.get("blocks", ""))
    assert "status" in content
    assert "recent" in content
    assert "help" in content


# ---------------------------------------------------------------------------
# Test 5: unknown subcommand shows help text
# ---------------------------------------------------------------------------

def test_unknown_subcommand_shows_help(tmp_path):
    with _make_queue(tmp_path) as queue:
        response_unknown = handle_slash_command(_make_command("garbage"), queue)
        response_help = handle_slash_command(_make_command("help"), queue)

    # Unknown should return the same payload as help
    assert response_unknown["response_type"] == "ephemeral"
    assert response_unknown.get("text") == response_help.get("text")
    assert "status" in response_unknown.get("text", "")
    assert "recent" in response_unknown.get("text", "")
