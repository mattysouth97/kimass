"""kimbiseo worker — consumes the job queue and runs the agent pipeline.

Start this process alongside (or instead of) app.py when you want the
handler to acknowledge Slack quickly and defer heavy agent work here.

Usage:
    .venv/Scripts/python.exe worker.py

Env vars:
    SLACK_BOT_TOKEN     required
    ANTHROPIC_API_KEY   required
    KIMBISEO_JOBS_DB_PATH  optional, defaults to .omc/state/kimbiseo_jobs.db
"""

import logging
import os
import sys
import time

# Korean Windows consoles default to cp949; force UTF-8 to match app.py.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

# CRITICAL: load_dotenv() must run BEFORE local service imports — mirrors app.py.
load_dotenv()

from slack_sdk import WebClient  # noqa: E402

from services.job_queue import JobQueue, Job  # noqa: E402
import services.agent as _agent_module  # noqa: E402
import services.propose_pipeline as _propose_pipeline  # noqa: E402
from services.propose_pipeline import JobCancelled  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
_log = logging.getLogger("kimbiseo.worker")

_KOREAN_ERROR_MSG = "⚠️ 처리 중 오류가 발생했습니다."
_KOREAN_CANCEL_MSG = "❌ 작업이 취소되었습니다."


def process_one_job(queue: JobQueue, *, dry_run: bool = False) -> bool:
    """Claim and process the next pending job from *queue*.

    Returns True if a job was processed, False if the queue was empty.
    When *dry_run* is True the agent pipeline is skipped and the job is
    completed immediately with ``{"dry_run": True}`` — useful in tests.

    Cancellation: before calling the agent pipeline, installs a module-level
    cancellation hook in services.propose_pipeline so that compose_hwp_draft
    can poll queue.is_cancelled() at each phase boundary. The hook is always
    cleared in a finally block. See propose_pipeline.set_cancellation_hook for
    the rationale behind this side-channel approach.
    """
    job: Job | None = queue.claim_next()
    if job is None:
        return False

    _log.info("job claimed id=%s thread=%s", job.id, job.payload.get("thread_ts"))

    thread_ts: str = job.payload["thread_ts"]
    channel_id: str = job.payload["channel_id"]
    user_text: str = job.payload["user_text"]

    if dry_run:
        queue.complete(job.id, result={"dry_run": True})
        _log.info("job completed (dry_run) id=%s", job.id)
        return True

    client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])

    # Install cancellation hook so the pipeline can check queue status at
    # phase boundaries without requiring changes to RunContext or agent.run.
    # The finally block guarantees the hook is cleared even on unexpected exits.
    _propose_pipeline.set_cancellation_hook(lambda: queue.is_cancelled(job.id))
    try:
        answer: str = _agent_module.run(
            user_text=user_text,
            thread_ts=thread_ts,
            channel_id=channel_id,
            slack_client=client,
        )
        queue.complete(job.id, result={"answer": answer})
        _log.info("job completed id=%s", job.id)
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=thread_ts,
            text=answer,
        )
    except JobCancelled:
        queue.cancel(job.id)  # ensure DB is in cancelled state (may already be)
        _log.info("job cancelled id=%s", job.id)
        try:
            client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text=_KOREAN_CANCEL_MSG,
            )
        except Exception:
            pass
    except Exception as exc:
        error_msg = str(exc)
        queue.fail(job.id, error=error_msg)
        _log.error("job failed id=%s error=%s", job.id, error_msg)
        try:
            client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts,
                text=_KOREAN_ERROR_MSG,
            )
        except Exception:
            pass
    finally:
        _propose_pipeline.set_cancellation_hook(None)

    return True


def _startup_recover(queue: JobQueue, ttl_seconds: int) -> int:
    """Recover stale claimed jobs on startup. Returns recovered count."""
    recovered = queue.recover_stale_claims(ttl_seconds=ttl_seconds)
    if recovered:
        _log.info("recovered %d stale job(s) to pending", recovered)
    else:
        _log.info("no stale jobs to recover")
    return recovered


def run_forever(
    queue: JobQueue,
    *,
    poll_interval_seconds: float = 2.0,
    stale_ttl_seconds: int = 3600,
) -> None:
    """Poll *queue* forever, processing jobs as they arrive.

    Calls ``_startup_recover`` once on entry, then loops:
    - If a job was processed, immediately try again (drain the queue).
    - If the queue was empty, sleep *poll_interval_seconds*.
    Exits cleanly on KeyboardInterrupt.
    """
    _startup_recover(queue, ttl_seconds=stale_ttl_seconds)
    _log.info("worker started — polling every %.1fs", poll_interval_seconds)

    try:
        while True:
            processed = process_one_job(queue)
            if not processed:
                time.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        _log.info("worker stopping…")


def main() -> None:
    """CLI entrypoint — validate env vars, build queue, start polling."""
    db_path = os.environ.get(
        "KIMBISEO_JOBS_DB_PATH", ".omc/state/kimbiseo_jobs.db"
    )

    missing = [
        key
        for key in ("SLACK_BOT_TOKEN", "ANTHROPIC_API_KEY")
        if not os.environ.get(key)
    ]
    if missing:
        raise SystemExit(
            f"필수 환경 변수가 설정되지 않았습니다: {', '.join(missing)}\n"
            ".env 파일을 확인하거나 환경 변수를 직접 설정해주세요."
        )

    queue = JobQueue(db_path=db_path)
    try:
        run_forever(queue)
    finally:
        queue.close()


if __name__ == "__main__":
    main()
