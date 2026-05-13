"""APScheduler setup for the Friday cycle and weekly digest.

The scheduler runs in a BackgroundScheduler started from app.py at boot.
Both jobs are passed the Bolt `app.client` (slack_sdk.WebClient) so they
can post DMs and channel messages without re-authenticating.

Known limitation: if the bot process is offline at the trigger time, the
job is silently missed. No catch-up. Documented in the spec; production
migration to a server with systemd resolves this.
"""

from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services import projects


def register_jobs(
    scheduler: BackgroundScheduler,
    app_client: Any,
    digest_channel: str | None,
) -> None:
    """Register the Friday cycle and (optional) digest jobs.

    The digest job is skipped entirely if `digest_channel` is None / empty.
    """
    scheduler.add_job(
        func=lambda: projects.run_friday_cycle(client=app_client),
        trigger=CronTrigger(day_of_week="fri", hour=16, minute=0, timezone="Asia/Seoul"),
        id="friday_cycle",
        replace_existing=True,
    )

    if digest_channel:
        scheduler.add_job(
            func=lambda: projects.post_weekly_digest(client=app_client, channel=digest_channel),
            trigger=CronTrigger(day_of_week="fri", hour=17, minute=0, timezone="Asia/Seoul"),
            id="friday_digest",
            replace_existing=True,
        )
