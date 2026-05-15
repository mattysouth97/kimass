"""Tests for services.job_queue — the worker-queue foundation primitive.

The queue is foundation-only today (no consumer wired up), so these
tests assert the *contract* the future handler + worker will rely on:
atomic claim, idempotent enqueue, stale-claim recovery, and clean
state transitions.
"""

import json
import sqlite3
import time

import pytest

from services.job_queue import (
    STATUS_CANCELLED,
    STATUS_CLAIMED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PENDING,
    Job,
    JobQueue,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def queue(tmp_path):
    db = tmp_path / "jobs.db"
    q = JobQueue(db_path=db)
    yield q
    q.close()


def _sample_payload(thread="T1", channel="C1"):
    return {"thread_ts": thread, "channel_id": channel, "user_text": "test"}


# ---------------------------------------------------------------------------
# Enqueue
# ---------------------------------------------------------------------------


class TestEnqueue:
    def test_returns_job_id(self, queue):
        job_id = queue.enqueue(_sample_payload())
        assert isinstance(job_id, int)
        assert job_id > 0

    def test_starts_in_pending_state(self, queue):
        job_id = queue.enqueue(_sample_payload())
        job = queue.get(job_id)
        assert job is not None
        assert job.status == STATUS_PENDING
        assert job.claimed_at is None
        assert job.completed_at is None

    def test_payload_round_trips_as_dict(self, queue):
        payload = {"thread_ts": "T1", "channel_id": "C1", "extra": [1, 2, 3]}
        job_id = queue.enqueue(payload)
        job = queue.get(job_id)
        assert job.payload == payload

    def test_korean_payload_preserves_via_ensure_ascii_false(self, queue):
        """The handler payload includes Korean user_text; ensure it round-trips."""
        payload = {"thread_ts": "T1", "user_text": "제안서 초안 작성해주세요"}
        job_id = queue.enqueue(payload)
        job = queue.get(job_id)
        assert job.payload["user_text"] == "제안서 초안 작성해주세요"


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


class TestIdempotency:
    def test_re_enqueue_with_same_key_returns_original_id(self, queue):
        """Slack event re-delivery must not produce duplicate jobs."""
        key = "T123-evt456"
        first = queue.enqueue(_sample_payload(), idempotency_key=key)
        second = queue.enqueue(_sample_payload(thread="T2"), idempotency_key=key)
        assert first == second

    def test_re_enqueue_does_not_overwrite_original_payload(self, queue):
        key = "T123-evt456"
        original = _sample_payload(thread="T-original")
        job_id = queue.enqueue(original, idempotency_key=key)
        queue.enqueue(_sample_payload(thread="T-second"), idempotency_key=key)
        assert queue.get(job_id).payload == original

    def test_distinct_keys_create_distinct_jobs(self, queue):
        a = queue.enqueue(_sample_payload(), idempotency_key="key-a")
        b = queue.enqueue(_sample_payload(), idempotency_key="key-b")
        assert a != b

    def test_no_key_always_creates_new_job(self, queue):
        a = queue.enqueue(_sample_payload())
        b = queue.enqueue(_sample_payload())
        assert a != b


# ---------------------------------------------------------------------------
# Claim — the atomicity story
# ---------------------------------------------------------------------------


class TestClaimNext:
    def test_returns_none_when_empty(self, queue):
        assert queue.claim_next() is None

    def test_returns_job_when_pending_exists(self, queue):
        queue.enqueue(_sample_payload())
        job = queue.claim_next()
        assert job is not None
        assert job.status == STATUS_CLAIMED

    def test_claim_sets_claimed_at_timestamp(self, queue):
        queue.enqueue(_sample_payload())
        job = queue.claim_next()
        assert job.claimed_at is not None
        # ISO-8601 UTC with second precision, ends in Z
        assert job.claimed_at.endswith("Z")

    def test_claim_is_fifo_by_created_at(self, queue):
        first_id = queue.enqueue(_sample_payload(thread="T-first"))
        # Small ordering gate — same-millisecond rows still resolve via id ASC
        second_id = queue.enqueue(_sample_payload(thread="T-second"))

        first_claim = queue.claim_next()
        second_claim = queue.claim_next()
        assert first_claim.id == first_id
        assert second_claim.id == second_id

    def test_claim_skips_already_claimed(self, queue):
        queue.enqueue(_sample_payload())
        first = queue.claim_next()
        # The same job must not be re-claimed
        second = queue.claim_next()
        assert first is not None
        assert second is None

    def test_two_queues_on_same_db_do_not_double_claim(self, tmp_path):
        """Atomicity story: two worker processes can't both claim row 1."""
        db = tmp_path / "shared.db"
        a = JobQueue(db_path=db)
        b = JobQueue(db_path=db)
        try:
            a.enqueue(_sample_payload())
            claim_a = a.claim_next()
            claim_b = b.claim_next()
            assert claim_a is not None
            assert claim_b is None
            # Only one queue saw the job
        finally:
            a.close()
            b.close()


# ---------------------------------------------------------------------------
# Complete / fail
# ---------------------------------------------------------------------------


class TestComplete:
    def test_marks_job_completed(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.complete(job_id, result={"hwpx_path": "/tmp/x.hwpx"})

        job = queue.get(job_id)
        assert job.status == STATUS_COMPLETED
        assert job.completed_at is not None
        assert job.result == {"hwpx_path": "/tmp/x.hwpx"}

    def test_complete_is_noop_for_non_claimed(self, queue):
        """Cannot complete a pending or already-completed job — the WHERE
        clause prevents a confused worker from overwriting state."""
        job_id = queue.enqueue(_sample_payload())
        # not claimed
        queue.complete(job_id, result={"k": "v"})
        job = queue.get(job_id)
        assert job.status == STATUS_PENDING
        assert job.result is None


class TestFail:
    def test_marks_job_failed_with_error(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.fail(job_id, error="compose pipeline raised RuntimeError")

        job = queue.get(job_id)
        assert job.status == STATUS_FAILED
        assert job.error == "compose pipeline raised RuntimeError"
        assert job.completed_at is not None  # populated on terminal transition

    def test_fail_is_noop_for_non_claimed(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.fail(job_id, error="should not apply")
        job = queue.get(job_id)
        assert job.status == STATUS_PENDING
        assert job.error is None


# ---------------------------------------------------------------------------
# Stale-claim recovery
# ---------------------------------------------------------------------------


class TestRecoverStaleClaims:
    def test_returns_zero_when_no_stale(self, queue):
        queue.enqueue(_sample_payload())
        queue.claim_next()
        # claimed just now, ttl 60s — nothing stale yet
        assert queue.recover_stale_claims(ttl_seconds=60) == 0

    def test_resets_old_claims_to_pending(self, queue):
        queue.enqueue(_sample_payload())
        job = queue.claim_next()

        # Backdate the claim manually so it looks stale.
        # We touch the conn directly here only because the queue
        # exposes no time-travel hook — this is the test-only escape.
        queue._conn.execute(
            "UPDATE jobs SET claimed_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", job.id),
        )
        queue._conn.commit()

        recovered = queue.recover_stale_claims(ttl_seconds=60)
        assert recovered == 1

        rescued = queue.get(job.id)
        assert rescued.status == STATUS_PENDING
        assert rescued.claimed_at is None

    def test_does_not_touch_completed_or_failed(self, queue):
        c_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.complete(c_id, result={"k": "v"})

        f_id = queue.enqueue(_sample_payload(thread="T-fail"))
        queue.claim_next()
        queue.fail(f_id, error="x")

        # Backdate both terminal rows
        queue._conn.execute(
            "UPDATE jobs SET claimed_at = ? WHERE id IN (?, ?)",
            ("2000-01-01T00:00:00Z", c_id, f_id),
        )
        queue._conn.commit()

        recovered = queue.recover_stale_claims(ttl_seconds=60)
        assert recovered == 0
        assert queue.get(c_id).status == STATUS_COMPLETED
        assert queue.get(f_id).status == STATUS_FAILED


# ---------------------------------------------------------------------------
# Persistence + helpers
# ---------------------------------------------------------------------------


class TestPersistence:
    def test_jobs_survive_new_instance_on_same_file(self, tmp_path):
        db = tmp_path / "persist.db"
        a = JobQueue(db_path=db)
        a.enqueue(_sample_payload())
        a.close()

        b = JobQueue(db_path=db)
        try:
            job = b.claim_next()
            assert job is not None
            assert job.status == STATUS_CLAIMED
        finally:
            b.close()


class TestCountByStatus:
    def test_counts_all_four_states(self, queue):
        # 2 pending
        queue.enqueue(_sample_payload(thread="T1"))
        queue.enqueue(_sample_payload(thread="T2"))
        # 1 claimed
        claimed_id = queue.enqueue(_sample_payload(thread="T3"))
        queue.claim_next()  # claims T1 (oldest)
        # 1 completed
        completed_id = queue.enqueue(_sample_payload(thread="T4"))
        # claim T2 then complete it
        j = queue.claim_next()
        queue.complete(j.id, result={"k": "v"})
        # 1 failed
        failed_id = queue.enqueue(_sample_payload(thread="T5"))
        j = queue.claim_next()
        queue.fail(j.id, error="boom")

        counts = queue.count_by_status()
        # T4 + T5 still pending, T1 claimed, T2 completed, T3 failed
        assert counts.get(STATUS_PENDING, 0) == 2
        assert counts.get(STATUS_CLAIMED, 0) == 1
        assert counts.get(STATUS_COMPLETED, 0) == 1
        assert counts.get(STATUS_FAILED, 0) == 1


class TestGet:
    def test_returns_none_for_unknown_id(self, queue):
        assert queue.get(99999) is None

    def test_returns_job_with_expected_shape(self, queue):
        job_id = queue.enqueue(_sample_payload())
        job = queue.get(job_id)
        assert isinstance(job, Job)
        assert job.id == job_id


class TestRecent:
    def test_recent_returns_newest_first(self, queue):
        ids = [queue.enqueue(_sample_payload(thread=f"T{i}")) for i in range(5)]
        results = queue.recent(3)
        assert len(results) == 3
        # Ordered newest (highest id) first
        assert results[0].id == ids[4]
        assert results[1].id == ids[3]
        assert results[2].id == ids[2]


# ---------------------------------------------------------------------------
# Cancel / is_cancelled
# ---------------------------------------------------------------------------


class TestCancel:
    def test_cancel_pending_job_succeeds(self, queue):
        job_id = queue.enqueue(_sample_payload())
        result = queue.cancel(job_id)
        assert result is True
        assert queue.get(job_id).status == STATUS_CANCELLED

    def test_cancel_claimed_job_succeeds(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        result = queue.cancel(job_id)
        assert result is True
        assert queue.get(job_id).status == STATUS_CANCELLED

    def test_cancel_completed_job_returns_false(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.complete(job_id, result={"ok": True})
        result = queue.cancel(job_id)
        assert result is False
        assert queue.get(job_id).status == STATUS_COMPLETED

    def test_cancel_failed_job_returns_false(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.fail(job_id, error="boom")
        result = queue.cancel(job_id)
        assert result is False
        assert queue.get(job_id).status == STATUS_FAILED

    def test_cancel_unknown_id_returns_false(self, queue):
        result = queue.cancel(99999)
        assert result is False

    def test_is_cancelled_returns_true_for_cancelled(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.cancel(job_id)
        assert queue.is_cancelled(job_id) is True

    def test_is_cancelled_returns_false_for_pending(self, queue):
        job_id = queue.enqueue(_sample_payload())
        assert queue.is_cancelled(job_id) is False

    def test_is_cancelled_returns_false_for_claimed(self, queue):
        queue.enqueue(_sample_payload())
        job = queue.claim_next()
        assert queue.is_cancelled(job.id) is False

    def test_is_cancelled_returns_false_for_completed(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.complete(job_id, result={})
        assert queue.is_cancelled(job_id) is False

    def test_is_cancelled_returns_false_for_failed(self, queue):
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.fail(job_id, error="x")
        assert queue.is_cancelled(job_id) is False

    def test_is_cancelled_returns_false_for_unknown_id(self, queue):
        assert queue.is_cancelled(99999) is False

    def test_recover_stale_claims_does_not_touch_cancelled(self, queue):
        """A cancelled job with a backdated claimed_at must stay cancelled."""
        job_id = queue.enqueue(_sample_payload())
        queue.claim_next()
        queue.cancel(job_id)

        # Backdate the row as if it were a stale claim
        queue._conn.execute(
            "UPDATE jobs SET claimed_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", job_id),
        )
        queue._conn.commit()

        recovered = queue.recover_stale_claims(ttl_seconds=60)
        assert recovered == 0
        assert queue.get(job_id).status == STATUS_CANCELLED
