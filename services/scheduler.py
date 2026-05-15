"""services/scheduler.py — APScheduler wrapper for the Friday morning cron job.

매주 금요일 오전 9시(KST)에 프로젝트 업데이트 작업을 실행하는
BackgroundScheduler 래퍼 모듈.

Usage (in app.py __main__ block):
    from services import scheduler
    from services import projects

    friday_job = lambda: projects.run_friday_cycle()
    _scheduler = scheduler.start_scheduler(friday_job)
"""

import logging
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import SchedulerNotRunningError
from apscheduler.triggers.cron import CronTrigger

_log = logging.getLogger("kimbiseo.scheduler")


def start_scheduler(
    friday_job: Callable[[], None],
    *,
    hour: int = 9,
    minute: int = 0,
    timezone: str = "Asia/Seoul",
) -> BackgroundScheduler:
    """Start a BackgroundScheduler with one Friday cron job.

    friday_job: zero-arg callable invoked every Friday at hour:minute KST.
        Wrapped so any exception it raises is logged, NOT propagated —
        a crashing job must not kill the scheduler thread.
    Returns the started scheduler so the caller keeps a reference
    (APScheduler stops if the scheduler object is garbage-collected).
    """
    def _safe_job() -> None:
        try:
            friday_job()
        except Exception as exc:
            _log.exception("Friday job failed: %s", exc)

    trigger = CronTrigger(
        day_of_week="fri",
        hour=hour,
        minute=minute,
        timezone=timezone,
    )

    scheduler = BackgroundScheduler()
    scheduler.add_job(_safe_job, trigger)
    scheduler.start()

    next_run = scheduler.get_jobs()[0].next_run_time
    _log.info("Scheduler started. Next Friday run: %s", next_run)

    return scheduler


def shutdown_scheduler(scheduler: BackgroundScheduler) -> None:
    """Cleanly stop a scheduler.

    Idempotent — safe to call on an already-stopped scheduler. Never raises.
    """
    try:
        scheduler.shutdown(wait=False)
    except SchedulerNotRunningError:
        pass
    except Exception as exc:
        _log.warning("Unexpected error during scheduler shutdown: %s", exc)
