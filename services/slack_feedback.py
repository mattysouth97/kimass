"""Liveness feedback for long-running Slack handler work.

agent.run() is synchronous and can block the Bolt handler thread for 30s to
several minutes — a multi-tool planning turn, a Claude Code delegation
(1-3 min), or the 30-min RFP pipeline. Bolt's set_status shows a single
static string; nothing updates while Claude churns. Without a heartbeat the
Slack user cannot tell "still working" from "the bot crashed".

run_with_heartbeat wraps the blocking call: it posts ONE reassurance message
if the call is still running after `heartbeat_seconds`, and cancels cleanly
the instant the call returns or raises. The RFP pipeline's own _post_progress
signals and the cc_delegate pre-flight message still fire on top — this is
the floor-level "is it alive?" signal for every path, including the ones
with no bespoke progress reporting.
"""

import logging
import threading
from typing import Callable, TypeVar

_log = logging.getLogger("kimbiseo.slack_feedback")

# Most simple turns finish well under 15s; 25s only trips for genuinely slow
# work, so the heartbeat is reassurance, not noise.
HEARTBEAT_SECONDS = 25
_HEARTBEAT_TEXT = "⏳ 아직 처리 중입니다… 복잡한 요청은 몇 분 정도 걸릴 수 있어요."

T = TypeVar("T")


def run_with_heartbeat(
    say: Callable[[str], object],
    run_fn: Callable[[], T],
    *,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> T:
    """Run *run_fn*, posting a heartbeat via *say* if it exceeds the interval.

    Args:
        say: Slack post callable (Bolt's `say`, or any `str -> None`).
        run_fn: The blocking work to run. Its return value propagates
            unchanged; an exception it raises also propagates unchanged.
        heartbeat_seconds: Seconds to wait before posting the heartbeat.

    A failure inside the heartbeat post is swallowed and logged — the
    heartbeat must never break or mask the actual work.
    """
    done = threading.Event()

    def _beat() -> None:
        # wait() returns False on timeout (run_fn still going) → post.
        # Returns True if done.set() fired first → run finished, stay quiet.
        if not done.wait(heartbeat_seconds):
            try:
                say(_HEARTBEAT_TEXT)
            except Exception as exc:  # noqa: BLE001
                _log.warning("heartbeat post failed: %s: %s", type(exc).__name__, exc)

    beat_thread = threading.Thread(target=_beat, daemon=True, name="kimbiseo-heartbeat")
    beat_thread.start()
    try:
        return run_fn()
    finally:
        done.set()
