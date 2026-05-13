"""Per-thread state store for kimbiseo.

Consolidates the two former module-level dicts (THREAD_HISTORY in
services/agent.py and THREAD_FILE_CACHE in listeners/assistant.py)
behind a typed Protocol. The default adapter (InMemoryThreadStateStore)
keeps state in-process; a future SQLite or Redis adapter can swap in
without changing call sites.

Eviction policy lives at the store: set_history trims to MAX_HISTORY
internally so callers can't accidentally store unbounded history.
The file cache has no eviction — single-value-per-thread, overwrite
on new uploads.

Access pattern: hybrid. Production code imports the module-level
`STORE` singleton. Tests construct their own InMemoryThreadStateStore()
for isolation when needed; otherwise reset state via clear_thread().
"""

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


# Module-level singleton — production default. Tests may construct
# their own InMemoryThreadStateStore for isolation.
STORE: ThreadStateStore = InMemoryThreadStateStore()
