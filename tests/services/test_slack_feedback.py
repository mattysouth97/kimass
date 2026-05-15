"""Tests for services.slack_feedback.run_with_heartbeat."""

import threading
import time

import pytest

from services.slack_feedback import _HEARTBEAT_TEXT, run_with_heartbeat


def test_fast_run_posts_no_heartbeat():
    """A run that finishes before the interval must not post anything."""
    posted = []
    result = run_with_heartbeat(
        posted.append,
        lambda: "done",
        heartbeat_seconds=0.5,
    )
    assert result == "done"
    assert posted == []


def test_slow_run_posts_one_heartbeat():
    """A run that exceeds the interval gets exactly one heartbeat message."""
    posted = []

    def _slow():
        time.sleep(0.25)
        return "eventually"

    result = run_with_heartbeat(posted.append, _slow, heartbeat_seconds=0.05)
    assert result == "eventually"
    assert posted == [_HEARTBEAT_TEXT]


def test_return_value_propagates_unchanged():
    sentinel = {"k": "v"}
    assert run_with_heartbeat(lambda _t: None, lambda: sentinel, heartbeat_seconds=10) is sentinel


def test_run_fn_exception_propagates():
    """An exception from run_fn is not swallowed by the heartbeat wrapper."""
    def _boom():
        raise ValueError("kaboom")

    with pytest.raises(ValueError, match="kaboom"):
        run_with_heartbeat(lambda _t: None, _boom, heartbeat_seconds=10)


def test_say_failure_in_heartbeat_does_not_break_run():
    """If the heartbeat post raises, run_fn still completes and returns."""
    def _failing_say(_text):
        raise RuntimeError("slack down")

    def _slow():
        time.sleep(0.2)
        return "survived"

    result = run_with_heartbeat(_failing_say, _slow, heartbeat_seconds=0.05)
    assert result == "survived"


def test_heartbeat_thread_does_not_outlive_run():
    """The heartbeat thread must terminate promptly once run_fn returns."""
    before = threading.active_count()
    run_with_heartbeat(lambda _t: None, lambda: "x", heartbeat_seconds=0.05)
    # Give the daemon thread a beat to unwind after done.set().
    time.sleep(0.1)
    assert threading.active_count() <= before
