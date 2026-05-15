"""Tests for services.scheduler — APScheduler Friday cron wrapper.

APScheduler is fully mocked so no real background thread ever starts.
Mock pattern mirrors tests/services/test_notion_archive.py:
  patch the class/module-level name inside the services.scheduler namespace.
"""

from unittest.mock import MagicMock, call, patch

import pytest

from apscheduler.schedulers.base import SchedulerNotRunningError
from apscheduler.triggers.cron import CronTrigger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _noop() -> None:
    """A friday_job that does nothing."""


def _raising_job() -> None:
    """A friday_job that always raises."""
    raise RuntimeError("job exploded")


# ---------------------------------------------------------------------------
# start_scheduler — job registration
# ---------------------------------------------------------------------------


class TestStartSchedulerJobRegistration:
    def test_registers_exactly_one_job(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            assert mock_instance.add_job.call_count == 1

    def test_job_trigger_is_cron_trigger(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            _, kwargs = mock_instance.add_job.call_args
            trigger_arg = mock_instance.add_job.call_args[0][1]
            assert isinstance(trigger_arg, CronTrigger)

    def test_default_trigger_day_of_week_is_fri(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            trigger: CronTrigger = mock_instance.add_job.call_args[0][1]
            # CronTrigger stores fields; find the day_of_week field
            dow_field = next(
                f for f in trigger.fields if f.name == "day_of_week"
            )
            assert str(dow_field) == "fri"

    def test_default_trigger_hour_is_9(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            trigger: CronTrigger = mock_instance.add_job.call_args[0][1]
            hour_field = next(f for f in trigger.fields if f.name == "hour")
            assert str(hour_field) == "9"

    def test_default_trigger_minute_is_0(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            trigger: CronTrigger = mock_instance.add_job.call_args[0][1]
            minute_field = next(f for f in trigger.fields if f.name == "minute")
            assert str(minute_field) == "0"


# ---------------------------------------------------------------------------
# start_scheduler — custom params flow through
# ---------------------------------------------------------------------------


class TestStartSchedulerCustomParams:
    def test_custom_hour_flows_to_trigger(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 08:30:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop, hour=8, minute=30)

            trigger: CronTrigger = mock_instance.add_job.call_args[0][1]
            hour_field = next(f for f in trigger.fields if f.name == "hour")
            minute_field = next(f for f in trigger.fields if f.name == "minute")
            assert str(hour_field) == "8"
            assert str(minute_field) == "30"

    def test_custom_timezone_flows_to_trigger(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+00:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop, timezone="UTC")

            trigger: CronTrigger = mock_instance.add_job.call_args[0][1]
            import datetime
            assert trigger.timezone == datetime.timezone.utc


# ---------------------------------------------------------------------------
# start_scheduler — safe job wrapper swallows exceptions
# ---------------------------------------------------------------------------


class TestSafeJobWrapper:
    def test_wrapped_job_swallows_exception(self):
        """The _safe_job wrapper must not let exceptions escape."""
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_raising_job)

            # Extract the wrapped callable passed to add_job
            wrapped = mock_instance.add_job.call_args[0][0]

            # Calling the wrapper must NOT raise even though _raising_job raises
            wrapped()  # no exception should propagate

    def test_wrapped_job_calls_friday_job(self):
        """The wrapper must actually invoke the original friday_job."""
        call_log: list[int] = []

        def counting_job() -> None:
            call_log.append(1)

        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(counting_job)

            wrapped = mock_instance.add_job.call_args[0][0]
            wrapped()

            assert call_log == [1]

    def test_scheduler_unaffected_after_job_crash(self):
        """Scheduler object is still live after a job crash (mock confirms
        no shutdown was called as a side-effect)."""
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_raising_job)

            wrapped = mock_instance.add_job.call_args[0][0]
            wrapped()

            mock_instance.shutdown.assert_not_called()


# ---------------------------------------------------------------------------
# start_scheduler — return value and .start() called
# ---------------------------------------------------------------------------


class TestStartSchedulerReturnAndStart:
    def test_returns_scheduler_instance(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            result = scheduler.start_scheduler(_noop)

            assert result is mock_instance

    def test_start_is_called_on_scheduler(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_job = MagicMock()
            mock_job.next_run_time = "2025-01-10 09:00:00+09:00"
            mock_instance.get_jobs.return_value = [mock_job]

            from services import scheduler
            scheduler.start_scheduler(_noop)

            mock_instance.start.assert_called_once()


# ---------------------------------------------------------------------------
# shutdown_scheduler
# ---------------------------------------------------------------------------


class TestShutdownScheduler:
    def test_calls_shutdown_with_wait_false(self):
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value

            from services import scheduler
            scheduler.shutdown_scheduler(mock_instance)

            mock_instance.shutdown.assert_called_once_with(wait=False)

    def test_idempotent_when_already_stopped(self):
        """Calling shutdown on an already-stopped scheduler must not raise."""
        with patch("services.scheduler.BackgroundScheduler") as MockSched:
            mock_instance = MockSched.return_value
            mock_instance.shutdown.side_effect = SchedulerNotRunningError()

            from services import scheduler
            # Must complete without raising
            scheduler.shutdown_scheduler(mock_instance)

    def test_shutdown_called_with_mock_scheduler_directly(self):
        """Pass a plain MagicMock (not via BackgroundScheduler patch) — same contract."""
        mock_sched = MagicMock()

        from services import scheduler
        scheduler.shutdown_scheduler(mock_sched)

        mock_sched.shutdown.assert_called_once_with(wait=False)
