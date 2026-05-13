"""Unit tests for the APScheduler setup."""

from unittest.mock import MagicMock, patch


def test_register_jobs_adds_two_cron_jobs():
    from services.scheduler import register_jobs

    sched = MagicMock()
    fake_app_client = MagicMock()

    register_jobs(sched, fake_app_client, digest_channel="#projects-weekly")

    assert sched.add_job.call_count == 2
    cycle_call = sched.add_job.call_args_list[0]
    cycle_kwargs = cycle_call.kwargs
    assert cycle_kwargs.get("id") == "friday_cycle"

    digest_call = sched.add_job.call_args_list[1]
    digest_kwargs = digest_call.kwargs
    assert digest_kwargs.get("id") == "friday_digest"


def test_register_jobs_skips_digest_when_channel_unset():
    from services.scheduler import register_jobs

    sched = MagicMock()
    register_jobs(sched, MagicMock(), digest_channel=None)

    assert sched.add_job.call_count == 1
    assert sched.add_job.call_args_list[0].kwargs.get("id") == "friday_cycle"
