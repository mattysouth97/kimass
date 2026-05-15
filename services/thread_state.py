"""Per-thread state store for kimbiseo.

Consolidates the two former module-level dicts (THREAD_HISTORY in
services/agent.py and THREAD_FILE_CACHE in listeners/assistant.py)
behind a typed Protocol. Two adapters ship:

- InMemoryThreadStateStore — volatile, in-process. Default for local
  dev + tests. Fast; loses state on restart.
- SqliteThreadStateStore (in services/sqlite_thread_state.py) —
  durable, file-backed. Selected at import time when
  KIMBISEO_THREAD_STATE_DB_PATH is set (production / Fly.io).

Eviction policy lives at the store: set_history trims to MAX_HISTORY
internally so callers can't accidentally store unbounded history.
The file cache has no eviction — single-value-per-thread, overwrite
on new uploads.

Access pattern: hybrid. Production code imports the module-level
`STORE` singleton. Tests construct their own InMemoryThreadStateStore()
(or SqliteThreadStateStore(":memory:")) for isolation when needed;
otherwise reset state via clear_thread().
"""

import os
from typing import Protocol


MAX_HISTORY = 100


class ThreadStateStore(Protocol):
    """Interface for per-thread state persistence.

    Two buckets:
    - history: list of Anthropic API message dicts, capped at MAX_HISTORY.
    - cached_file: single file metadata dict per thread (overwrites on upload).
    """

    def get_history(self, thread_ts: str) -> list[dict]:
        """Return a copy of the message history for the thread.

        Empty list if the thread has no history. Callers may mutate
        the returned list without affecting store state.
        """
        ...

    def set_history(self, thread_ts: str, messages: list[dict]) -> None:
        """Replace the history for the thread.

        The store trims to MAX_HISTORY internally; callers do NOT
        need to slice. Stores a copy of the input list.
        """
        ...

    def get_cached_file(self, thread_ts: str) -> dict | None:
        """Return a copy of the cached file metadata, or None if none."""
        ...

    def set_cached_file(self, thread_ts: str, cached: dict) -> None:
        """Replace the cached file metadata for the thread."""
        ...

    def clear_thread(self, thread_ts: str) -> None:
        """Drop all state for the thread (history + cached_file).

        Idempotent — no error if the thread has no state.
        """
        ...


class InMemoryThreadStateStore:
    """Default in-process adapter. Volatile across process restarts.

    Implements the ThreadStateStore Protocol. Thread-safety relies on
    the Python GIL for single-statement dict access; no explicit lock
    because Slack Bolt processes messages serially per app instance.
    """

    def __init__(self) -> None:
        self._history: dict[str, list[dict]] = {}
        self._files: dict[str, dict] = {}

    def get_history(self, thread_ts: str) -> list[dict]:
        return list(self._history.get(thread_ts, []))

    def set_history(self, thread_ts: str, messages: list[dict]) -> None:
        self._history[thread_ts] = list(messages[-MAX_HISTORY:])

    def get_cached_file(self, thread_ts: str) -> dict | None:
        cached = self._files.get(thread_ts)
        return dict(cached) if cached else None

    def set_cached_file(self, thread_ts: str, cached: dict) -> None:
        self._files[thread_ts] = dict(cached)

    def clear_thread(self, thread_ts: str) -> None:
        self._history.pop(thread_ts, None)
        self._files.pop(thread_ts, None)


def _make_store() -> ThreadStateStore:
    """Pick the adapter at import time.

    Production (Fly): KIMBISEO_THREAD_STATE_DB_PATH is set →
    SqliteThreadStateStore, persists to that file across deploys.

    Local dev + tests: env var unset → InMemoryThreadStateStore, fast
    and isolated per process.

    Lazy-import the SQLite adapter so the module-import path stays
    clean for callers that never need it (e.g. unit tests that don't
    touch the filesystem).
    """
    db_path = os.environ.get("KIMBISEO_THREAD_STATE_DB_PATH", "").strip()
    if db_path:
        from services.sqlite_thread_state import SqliteThreadStateStore
        return SqliteThreadStateStore(db_path=db_path)
    return InMemoryThreadStateStore()


# Module-level singleton — adapter selected by _make_store() at import.
# Tests may construct their own InMemoryThreadStateStore() or
# SqliteThreadStateStore(":memory:") for isolation.
STORE: ThreadStateStore = _make_store()
