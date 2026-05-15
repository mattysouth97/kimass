"""Tests for scripts/queue_status.py — the ops CLI for the kimbiseo job queue."""

from __future__ import annotations

import pytest

from scripts.queue_status import main
from services.job_queue import (
    STATUS_CANCELLED,
    STATUS_CLAIMED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PENDING,
    JobQueue,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sample_payload(n: int = 1) -> dict:
    return {"thread_ts": f"T{n}", "channel_id": "C1", "user_text": "test"}


def _make_queue(tmp_path, name: str = "jobs.db") -> tuple[JobQueue, str]:
    db = tmp_path / name
    q = JobQueue(db_path=db)
    return q, str(db)


# ---------------------------------------------------------------------------
# status subcommand
# ---------------------------------------------------------------------------


class TestStatusSubcommand:
    def test_status_shows_zero_for_empty_queue(self, tmp_path, capsys):
        _, db = _make_queue(tmp_path)
        rc = main(["status", "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out
        assert "pending" in out
        assert "0" in out

    def test_status_shows_real_counts(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)

        # enqueue 3
        id1 = q.enqueue(_sample_payload(1))
        id2 = q.enqueue(_sample_payload(2))
        id3 = q.enqueue(_sample_payload(3))

        # claim + complete id1
        j = q.claim_next()
        q.complete(j.id, result={"ok": True})

        # claim + fail id2
        j = q.claim_next()
        q.fail(j.id, error="boom")

        # id3 still pending
        q.close()

        rc = main(["status", "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out

        assert "pending" in out
        assert "completed" in out
        assert "failed" in out
        # Verify numeric counts appear somewhere in the output
        assert "1" in out  # completed=1, failed=1, claimed=0, pending=1


# ---------------------------------------------------------------------------
# recent subcommand
# ---------------------------------------------------------------------------


class TestRecentSubcommand:
    def test_recent_default_limit(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        for i in range(15):
            q.enqueue(_sample_payload(i))
        q.close()

        rc = main(["recent", "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out
        # header + separator + 10 job lines
        lines = [l for l in out.splitlines() if l.strip()]
        # At least 10 job data lines (excluding header/separator)
        data_lines = [l for l in lines if l[0].isdigit()]
        assert len(data_lines) == 10

    def test_recent_custom_limit(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        for i in range(15):
            q.enqueue(_sample_payload(i))
        q.close()

        rc = main(["recent", "5", "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out
        data_lines = [l for l in out.splitlines() if l.strip() and l[0].isdigit()]
        assert len(data_lines) == 5


# ---------------------------------------------------------------------------
# recover-stale subcommand
# ---------------------------------------------------------------------------


class TestRecoverStaleSubcommand:
    def test_recover_stale_invokes_queue_method(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        job_id = q.enqueue(_sample_payload(1))
        q.claim_next()

        # Backdate claimed_at so it looks stale
        q._conn.execute(
            "UPDATE jobs SET claimed_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00Z", job_id),
        )
        q._conn.commit()
        q.close()

        rc = main(["recover-stale", "--ttl-seconds", "60", "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Recovered 1 stale claim(s)" in out

        # Verify the job is back to pending
        q2 = JobQueue(db_path=db)
        job = q2.get(job_id)
        q2.close()
        assert job.status == STATUS_PENDING


# ---------------------------------------------------------------------------
# Missing database
# ---------------------------------------------------------------------------


class TestMissingDb:
    def test_missing_db_exits_nonzero(self, tmp_path, capsys):
        rc = main(["status", "--db-path", "/nonexistent/path.db"])
        assert rc == 1
        out = capsys.readouterr().out
        assert "not found" in out
        assert "/nonexistent/path.db" in out


# ---------------------------------------------------------------------------
# cancel subcommand
# ---------------------------------------------------------------------------


class TestCancelSubcommand:
    def test_cancel_pending_job_succeeds_and_prints_ok(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        job_id = q.enqueue(_sample_payload(1))
        q.close()

        rc = main(["cancel", str(job_id), "--db-path", db])
        assert rc == 0
        out = capsys.readouterr().out
        assert "marked cancelled" in out.lower() or str(job_id) in out

        q2 = JobQueue(db_path=db)
        assert q2.get(job_id).status == STATUS_CANCELLED
        q2.close()

    def test_cancel_claimed_job_succeeds(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        job_id = q.enqueue(_sample_payload(1))
        q.claim_next()
        q.close()

        rc = main(["cancel", str(job_id), "--db-path", db])
        assert rc == 0

        q2 = JobQueue(db_path=db)
        assert q2.get(job_id).status == STATUS_CANCELLED
        q2.close()

    def test_cancel_completed_job_exits_nonzero(self, tmp_path, capsys):
        q, db = _make_queue(tmp_path)
        job_id = q.enqueue(_sample_payload(1))
        q.claim_next()
        q.complete(job_id, result={"ok": True})
        q.close()

        rc = main(["cancel", str(job_id), "--db-path", db])
        assert rc == 1
        out = capsys.readouterr().out
        assert "terminal" in out or "cannot cancel" in out

    def test_cancel_unknown_job_exits_nonzero(self, tmp_path, capsys):
        _, db = _make_queue(tmp_path)
        # Create the db by enqueuing then closing
        q = JobQueue(db_path=db)
        q.enqueue(_sample_payload(1))
        q.close()

        rc = main(["cancel", "99999", "--db-path", db])
        assert rc == 1
        out = capsys.readouterr().out
        assert "not found" in out.lower() or "99999" in out
