"""SQLite-backed ThreadStateStore — durable across process restarts.

Same Protocol as :class:`services.thread_state.InMemoryThreadStateStore`,
but persists to a single-file SQLite database. Selected automatically by
:func:`services.thread_state._make_store` when
``KIMBISEO_THREAD_STATE_DB_PATH`` is set; otherwise the in-memory
adapter is used for local dev + tests.

Schema is one row per thread::

    thread_state(
      thread_ts    TEXT PRIMARY KEY,
      history      TEXT NOT NULL DEFAULT '[]',  -- JSON list of message dicts
      cached_file  TEXT,                        -- JSON dict, nullable
      updated_at   TEXT NOT NULL                -- ISO-8601 UTC
    )

Concurrency: WAL journal mode permits concurrent readers + serialized
writers, so additional processes (e.g. an out-of-process maintenance
script) can attach to the same db_path safely. The current production
deploy is single-process (app.py only).

Anthropic SDK serialization: assistant turns store Pydantic Block
objects (TextBlock / ToolUseBlock / ...) inside ``content``. They aren't
plain dicts, so direct ``json.dumps`` would raise. We walk each block
and call ``.model_dump()`` when present, otherwise pass through.
Anthropic accepts both objects and dicts on the request side, so the
deserialized dicts feed back into the next API call cleanly.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.thread_state import MAX_HISTORY


def _block_to_jsonable(block: Any) -> Any:
    """Convert a single content block to a JSON-serializable form.

    Pydantic-based Anthropic SDK Block objects → dict via ``.model_dump()``.
    Plain dicts pass through unchanged. Other primitives (strings, etc.)
    pass through unchanged.
    """
    if hasattr(block, "model_dump"):
        return block.model_dump()
    return block


def _serialize_messages(messages: list[dict]) -> str:
    """JSON-serialize a list of Anthropic-shaped messages.

    Each message is ``{"role": str, "content": str | list[block | dict]}``.
    String content passes through. List content has each item run through
    :func:`_block_to_jsonable` so Anthropic SDK objects become dicts.
    """
    materialized = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            content = [_block_to_jsonable(b) for b in content]
        materialized.append({**msg, "content": content})
    return json.dumps(materialized, ensure_ascii=False)


class SqliteThreadStateStore:
    """SQLite adapter for :class:`ThreadStateStore`.

    Args:
        db_path: Filesystem path to the SQLite database. ``":memory:"`` is
            supported for tests. Parent directory is created if absent.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        # In-memory databases must keep one connection alive for the row
        # set to survive between calls; on-disk databases get a fresh
        # connection per call (cheap, ~1ms) for clean WAL behavior.
        self._persistent_conn: sqlite3.Connection | None = None
        if self.db_path == ":memory:":
            self._persistent_conn = sqlite3.connect(self.db_path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self._persistent_conn is not None:
            return self._persistent_conn
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS thread_state (
                    thread_ts   TEXT PRIMARY KEY,
                    history     TEXT NOT NULL DEFAULT '[]',
                    cached_file TEXT,
                    updated_at  TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def get_history(self, thread_ts: str) -> list[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT history FROM thread_state WHERE thread_ts = ?",
                (thread_ts,),
            ).fetchone()
        if not row:
            return []
        return json.loads(row[0])

    def set_history(self, thread_ts: str, messages: list[dict]) -> None:
        trimmed = list(messages[-MAX_HISTORY:])
        payload = _serialize_messages(trimmed)
        now = self._now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO thread_state (thread_ts, history, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(thread_ts) DO UPDATE SET
                    history    = excluded.history,
                    updated_at = excluded.updated_at
                """,
                (thread_ts, payload, now),
            )

    def get_cached_file(self, thread_ts: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cached_file FROM thread_state WHERE thread_ts = ?",
                (thread_ts,),
            ).fetchone()
        if not row or row[0] is None:
            return None
        return json.loads(row[0])

    def set_cached_file(self, thread_ts: str, cached: dict) -> None:
        payload = json.dumps(cached, ensure_ascii=False)
        now = self._now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO thread_state (thread_ts, cached_file, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(thread_ts) DO UPDATE SET
                    cached_file = excluded.cached_file,
                    updated_at  = excluded.updated_at
                """,
                (thread_ts, payload, now),
            )

    def clear_thread(self, thread_ts: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM thread_state WHERE thread_ts = ?",
                (thread_ts,),
            )
