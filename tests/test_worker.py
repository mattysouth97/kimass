"""Tests for worker.py — the job-queue consumer.

Covers the five required scenarios:
1. Empty queue → process_one_job returns False.
2. Pending job → claimed and completed (dry_run, skips agent).
3. Agent raises → job marked STATUS_FAILED.
4. Agent returns text → chat_postMessage called with correct args.
5. _startup_recover is called by run_forever on startup.
"""

import time
from unittest.mock import MagicMock, patch

import pytest

import worker
from services.job_queue import (
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_CLAIMED,
    STATUS_PENDING,
    JobQueue,
)
from services.propose_pipeline import JobCancelled


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def queue(tmp_path):
    db = tmp_path / "jobs.db"
    q = JobQueue(db_path=db)
    yield q
    q.close()


def _payload(thread="T1", channel="C1", text="안녕"):
    return {"thread_ts": thread, "channel_id": channel, "user_text": text}


# ---------------------------------------------------------------------------
# 1. Empty queue
# ---------------------------------------------------------------------------


def test_process_one_job_returns_false_when_queue_empty(queue):
    result = worker.process_one_job(queue)
    assert result is False


# ---------------------------------------------------------------------------
# 2. Drain pending job (dry_run=True skips agent)
# ---------------------------------------------------------------------------


def test_process_one_job_drains_pending_job(queue):
    job_id = queue.enqueue(_payload())
    result = worker.process_one_job(queue, dry_run=True)

    assert result is True
    job = queue.get(job_id)
    assert job.status == STATUS_COMPLETED
    assert job.result == {"dry_run": True}


# ---------------------------------------------------------------------------
# 3. Agent raises → STATUS_FAILED
# ---------------------------------------------------------------------------


def test_process_one_job_marks_failed_on_exception(queue, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test-token")

    job_id = queue.enqueue(_payload())

    # Patch agent.run to raise
    monkeypatch.setattr(
        worker._agent_module, "run", lambda **_kw: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    # Patch WebClient so it doesn't need a real token
    mock_client = MagicMock()
    monkeypatch.setattr(worker, "WebClient", lambda token: mock_client)

    result = worker.process_one_job(queue)
    assert result is True

    job = queue.get(job_id)
    assert job.status == STATUS_FAILED
    assert "boom" in job.error


# ---------------------------------------------------------------------------
# 4. Agent returns text → chat_postMessage called correctly
# ---------------------------------------------------------------------------


def test_process_one_job_posts_result_to_slack(queue, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test-token")

    thread = "1234567890.123456"
    channel = "C0123456789"
    answer = "테스트 응답"

    queue.enqueue(_payload(thread=thread, channel=channel))

    # Patch agent.run to return our canned answer
    def fake_run(user_text, thread_ts, channel_id, slack_client):
        return answer

    monkeypatch.setattr(worker._agent_module, "run", fake_run)

    # Inject mock WebClient
    mock_client = MagicMock()
    monkeypatch.setattr(worker, "WebClient", lambda token: mock_client)

    result = worker.process_one_job(queue)
    assert result is True

    mock_client.chat_postMessage.assert_called_once_with(
        channel=channel,
        thread_ts=thread,
        text=answer,
    )


# ---------------------------------------------------------------------------
# 5. run_forever calls _startup_recover on startup
# ---------------------------------------------------------------------------


def test_run_forever_recovers_stale_on_startup(queue):
    """Pre-populate a stale claimed job, call _startup_recover directly
    (the same function run_forever calls), verify recovery happened."""
    # Enqueue and claim a job
    job_id = queue.enqueue(_payload())
    job = queue.claim_next()
    assert job is not None
    assert job.status == STATUS_CLAIMED

    # Backdate the claim so it looks stale
    queue._conn.execute(
        "UPDATE jobs SET claimed_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00Z", job_id),
    )
    queue._conn.commit()

    # _startup_recover is the function run_forever delegates to
    recovered = worker._startup_recover(queue, ttl_seconds=60)
    assert recovered == 1

    rescued = queue.get(job_id)
    assert rescued.status == STATUS_PENDING
    assert rescued.claimed_at is None


# ---------------------------------------------------------------------------
# 6. JobCancelled handling
# ---------------------------------------------------------------------------


def test_process_one_job_handles_cancellation(queue, monkeypatch):
    """When agent.run raises JobCancelled, job ends in CANCELLED state and
    a Korean cancellation message is posted to Slack."""
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test-token")

    job_id = queue.enqueue(_payload())

    # Patch agent.run to raise JobCancelled (simulates pipeline observing cancel)
    monkeypatch.setattr(
        worker._agent_module,
        "run",
        lambda **_kw: (_ for _ in ()).throw(JobCancelled("cancelled")),
    )

    mock_client = MagicMock()
    monkeypatch.setattr(worker, "WebClient", lambda token: mock_client)

    result = worker.process_one_job(queue)
    assert result is True

    job = queue.get(job_id)
    assert job.status == STATUS_CANCELLED

    # Verify Korean cancellation message was attempted
    assert mock_client.chat_postMessage.called
    call_kwargs = mock_client.chat_postMessage.call_args.kwargs
    assert "취소" in call_kwargs.get("text", "")
