"""SQLite-backed job queue for kimbiseo's handler ↔ worker split.

Foundation primitive for the deferred worker-queue architecture. The
Slack handler will eventually call ``JobQueue.enqueue`` from the
``@assistant.user_message`` flow (so the 3-second ack window is honoured
even for 30-minute compose jobs), and a separate ``worker.py`` process
will poll ``JobQueue.claim_next`` to execute the work.

Today this module is foundation-only — no caller is wired up. The
contract it ships is what those callers will consume; building it
in isolation means the schema, atomicity, and recovery semantics
are decided before the integration introduces pressure to cut
corners.

Schema:

    jobs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        idempotency_key TEXT UNIQUE,            -- Slack event_id, optional
        status          TEXT NOT NULL,          -- pending|claimed|completed|failed
        payload_json    TEXT NOT NULL,
        created_at      TEXT NOT NULL,
        claimed_at      TEXT,
        completed_at    TEXT,
        result_json     TEXT,
        error           TEXT
    )

States and transitions:

    pending --claim_next-->  claimed
    claimed --complete-->    completed
    claimed --fail-->        failed
    claimed --recover_stale->pending   (when claimed past TTL)

Atomicity: ``claim_next`` uses ``UPDATE ... RETURNING`` (SQLite 3.35+)
so the pending→claimed transition is a single statement. Two concurrent
workers cannot claim the same row.

Idempotency: when an ``idempotency_key`` is provided to ``enqueue``,
a re-enqueue of the same key is a no-op (Slack event re-delivery
during a long ack is safe). The original job_id is returned.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional


_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT UNIQUE,
    status          TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    claimed_at      TEXT,
    completed_at    TEXT,
    result_json     TEXT,
    error           TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_created
    ON jobs(status, created_at);
"""


STATUS_PENDING = "pending"
STATUS_CLAIMED = "claimed"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"


@dataclass(frozen=True)
class Job:
    """Snapshot of a job row at the moment it was read.

    Frozen — mutations require a fresh read from the queue.
    """

    id: int
    idempotency_key: str | None
    status: str
    payload: dict
    created_at: str
    claimed_at: str | None
    completed_at: str | None
    result: dict | None
    error: str | None


def _now_iso() -> str:
    """UTC ISO-8601 timestamp with second precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_job(row: tuple) -> Job:
    return Job(
        id=row[0],
        idempotency_key=row[1],
        status=row[2],
        payload=json.loads(row[3]),
        created_at=row[4],
        claimed_at=row[5],
        completed_at=row[6],
        result=json.loads(row[7]) if row[7] is not None else None,
        error=row[8],
    )


_ROW_COLUMNS = (
    "id, idempotency_key, status, payload_json, "
    "created_at, claimed_at, completed_at, result_json, error"
)


class JobQueue:
    """SQLite-backed job queue.

    Construct with a database path. WAL mode is enabled so multiple
    processes (handler enqueuing, worker claiming) can share the file
    without whole-database locks.

    Concurrency: each process should construct its own ``JobQueue``
    instance pointing at the same db_path. The ``claim_next`` operation
    is atomic at the row level via ``UPDATE ... RETURNING``.
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.commit()

    def __enter__(self) -> "JobQueue":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._conn.close()
        except sqlite3.Error:
            pass

    def enqueue(
        self,
        payload: dict,
        *,
        idempotency_key: str | None = None,
    ) -> int:
        """Add a job to the queue. Returns the job id.

        When ``idempotency_key`` is provided and a job with the same key
        already exists, the existing job's id is returned and no new
        row is created — safe to call from Slack event handlers where
        the event may be re-delivered if the 3-second ack is missed.
        """
        payload_json = json.dumps(payload, ensure_ascii=False)
        now = _now_iso()

        if idempotency_key is not None:
            existing = self._conn.execute(
                "SELECT id FROM jobs WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return existing[0]

        cur = self._conn.execute(
            "INSERT INTO jobs (idempotency_key, status, payload_json, created_at) "
            "VALUES (?, ?, ?, ?)",
            (idempotency_key, STATUS_PENDING, payload_json, now),
        )
        self._conn.commit()
        return cur.lastrowid

    def claim_next(self) -> Optional[Job]:
        """Atomically claim the oldest pending job. Returns None if empty.

        Uses ``UPDATE ... RETURNING`` so the read-and-mark-claimed is one
        statement; two concurrent workers cannot claim the same row.
        """
        now = _now_iso()
        cur = self._conn.execute(
            f"""
            UPDATE jobs
               SET status = ?, claimed_at = ?
             WHERE id = (
                 SELECT id FROM jobs
                  WHERE status = ?
                  ORDER BY created_at ASC, id ASC
                  LIMIT 1
             )
         RETURNING {_ROW_COLUMNS}
            """,
            (STATUS_CLAIMED, now, STATUS_PENDING),
        )
        row = cur.fetchone()
        self._conn.commit()
        if row is None:
            return None
        return _row_to_job(row)

    def complete(self, job_id: int, result: dict) -> None:
        """Mark a claimed job complete and store its result payload."""
        result_json = json.dumps(result, ensure_ascii=False)
        self._conn.execute(
            "UPDATE jobs "
            "   SET status = ?, completed_at = ?, result_json = ? "
            " WHERE id = ? AND status = ?",
            (STATUS_COMPLETED, _now_iso(), result_json, job_id, STATUS_CLAIMED),
        )
        self._conn.commit()

    def fail(self, job_id: int, error: str) -> None:
        """Mark a claimed job failed. ``error`` is a free-form string."""
        self._conn.execute(
            "UPDATE jobs "
            "   SET status = ?, completed_at = ?, error = ? "
            " WHERE id = ? AND status = ?",
            (STATUS_FAILED, _now_iso(), error, job_id, STATUS_CLAIMED),
        )
        self._conn.commit()

    def recover_stale_claims(self, *, ttl_seconds: int) -> int:
        """Reset jobs claimed longer than ``ttl_seconds`` ago to pending.

        Returns the count of jobs recovered. Call this on worker startup
        and periodically — covers worker crashes that leave jobs stranded
        in the claimed state.
        """
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=ttl_seconds)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        cur = self._conn.execute(
            "UPDATE jobs "
            "   SET status = ?, claimed_at = NULL "
            " WHERE status = ? AND claimed_at < ?",
            (STATUS_PENDING, STATUS_CLAIMED, cutoff),
        )
        self._conn.commit()
        return cur.rowcount

    def cancel(self, job_id: int) -> bool:
        """Atomically transition pending→cancelled or claimed→cancelled.

        Returns True if the transition happened, False if the job was already
        in a terminal state (completed, failed, cancelled) or does not exist.
        Uses a single UPDATE with a conditional WHERE so two concurrent callers
        cannot both see rowcount=1 for the same job.
        """
        cur = self._conn.execute(
            "UPDATE jobs "
            "   SET status = ?, completed_at = ? "
            " WHERE id = ? AND status IN (?, ?)",
            (STATUS_CANCELLED, _now_iso(), job_id, STATUS_PENDING, STATUS_CLAIMED),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def is_cancelled(self, job_id: int) -> bool:
        """Return True iff the job exists and has status == STATUS_CANCELLED.

        Designed as a fast poll from a worker between pipeline phases.
        """
        row = self._conn.execute(
            "SELECT status FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        return row is not None and row[0] == STATUS_CANCELLED

    def get(self, job_id: int) -> Optional[Job]:
        """Return the current state of a job, or None if absent."""
        row = self._conn.execute(
            f"SELECT {_ROW_COLUMNS} FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        return _row_to_job(row)

    def count_by_status(self) -> dict[str, int]:
        """Return {status: count} across all jobs. Useful for ops dashboards."""
        rows = self._conn.execute(
            "SELECT status, COUNT(*) FROM jobs GROUP BY status"
        ).fetchall()
        return {status: count for status, count in rows}

    def recent(self, limit: int = 10) -> list[Job]:
        """Return the most recent ``limit`` jobs ordered by id DESC."""
        rows = self._conn.execute(
            f"SELECT {_ROW_COLUMNS} FROM jobs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_job(row) for row in rows]
