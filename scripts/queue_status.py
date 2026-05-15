"""Operational CLI for inspecting the kimbiseo job queue.

Subcommands
-----------
status          Print a one-screen count summary (default).
recent [N]      Print the N most recent jobs (default 10).
recover-stale   Reset stale claimed jobs back to pending.

Global flags
------------
--db-path PATH  Override the database path (env: KIMBISEO_JOBS_DB_PATH).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_DEFAULT_DB_ENV = "KIMBISEO_JOBS_DB_PATH"
_DEFAULT_DB_FALLBACK = ".omc/state/kimbiseo_jobs.db"


def _resolve_db_path(cli_override: str | None) -> str:
    if cli_override:
        return cli_override
    return os.environ.get(_DEFAULT_DB_ENV, _DEFAULT_DB_FALLBACK)


def _check_db_exists(db_path: str) -> bool:
    return Path(db_path).exists()


def _cmd_status(queue, db_path: str) -> None:
    counts = queue.count_by_status()
    statuses = ["pending", "claimed", "completed", "failed"]
    print(f"kimbiseo job queue -- {db_path}")
    print()
    for s in statuses:
        count = counts.get(s, 0)
        print(f"  {s:<12}{count:>6}")


def _cmd_recent(queue, limit: int) -> None:
    jobs = queue.recent(limit)
    if not jobs:
        print("No jobs found.")
        return
    header = f"{'id':<6}  {'status':<10}  {'created_at':<22}  idempotency_key"
    print(header)
    print("-" * len(header))
    for job in jobs:
        key = job.idempotency_key or ""
        print(f"{job.id:<6}  {job.status:<10}  {job.created_at:<22}  {key}")


def _cmd_recover_stale(queue, ttl_seconds: int) -> None:
    recovered = queue.recover_stale_claims(ttl_seconds=ttl_seconds)
    print(f"Recovered {recovered} stale claim(s).")


def _cmd_cancel(queue, job_id: int) -> int:
    """Cancel a pending or claimed job. Returns 0 on success, 1 on failure."""
    job = queue.get(job_id)
    if job is None:
        print(f"Error: Job {job_id} not found.")
        return 1
    cancelled = queue.cancel(job_id)
    if cancelled:
        print(f"Job {job_id} marked cancelled.")
        return 0
    print(f"Job {job_id} is in terminal state ({job.status}) — cannot cancel.")
    return 1


def _build_parser() -> argparse.ArgumentParser:
    # Shared parent carries --db-path so it is accepted by every subcommand.
    db_parent = argparse.ArgumentParser(add_help=False)
    db_parent.add_argument(
        "--db-path",
        default=None,
        help="Path to the SQLite jobs database.",
    )

    parser = argparse.ArgumentParser(
        description="Inspect the kimbiseo job queue.",
        parents=[db_parent],
    )
    sub = parser.add_subparsers(dest="subcommand")

    sub.add_parser("status", parents=[db_parent], help="Print queue counts (default).")

    recent_p = sub.add_parser("recent", parents=[db_parent], help="Print recent jobs.")
    recent_p.add_argument(
        "n",
        nargs="?",
        type=int,
        default=10,
        help="Number of jobs to show (default 10).",
    )

    recover_p = sub.add_parser(
        "recover-stale", parents=[db_parent], help="Reset stale claimed jobs to pending."
    )
    recover_p.add_argument(
        "--ttl-seconds",
        type=int,
        default=3600,
        help="Claims older than this many seconds are considered stale (default 3600).",
    )

    cancel_p = sub.add_parser(
        "cancel", parents=[db_parent], help="Cancel a pending or claimed job."
    )
    cancel_p.add_argument(
        "job_id",
        type=int,
        help="ID of the job to cancel.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    db_path = _resolve_db_path(args.db_path)

    if not _check_db_exists(db_path):
        print(
            f"Queue database not found at {db_path}."
            " Has any job been enqueued yet?"
        )
        return 1

    # Import here to keep startup fast and avoid ImportError when db absent.
    from services.job_queue import JobQueue  # noqa: PLC0415

    with JobQueue(db_path) as queue:
        subcommand = args.subcommand or "status"

        if subcommand == "status":
            _cmd_status(queue, db_path)
        elif subcommand == "recent":
            _cmd_recent(queue, args.n)
        elif subcommand == "recover-stale":
            _cmd_recover_stale(queue, args.ttl_seconds)
        elif subcommand == "cancel":
            return _cmd_cancel(queue, args.job_id)
        else:
            parser.print_help()
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
