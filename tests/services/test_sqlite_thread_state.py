"""Tests for services.sqlite_thread_state — SQLite-backed ThreadStateStore.

Verifies behavioral parity with InMemoryThreadStateStore (the existing
test_thread_state.py covers the in-memory adapter against the same
Protocol). Plus persistence + Anthropic SDK Block serialization.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.sqlite_thread_state import SqliteThreadStateStore
from services.thread_state import MAX_HISTORY, ThreadStateStore


# ---------------------------------------------------------------------------
# Protocol conformance
# ---------------------------------------------------------------------------

def test_sqlite_satisfies_protocol():
    store: ThreadStateStore = SqliteThreadStateStore(":memory:")
    assert store.get_history("T1") == []
    store.set_history("T1", [{"role": "user", "content": "hi"}])
    assert store.get_cached_file("T1") is None
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "hwpx"})
    store.clear_thread("T1")


# ---------------------------------------------------------------------------
# History — parity with InMemoryThreadStateStore behaviors
# ---------------------------------------------------------------------------

def test_get_history_empty_for_unknown_thread():
    store = SqliteThreadStateStore(":memory:")
    assert store.get_history("nonexistent") == []


def test_set_then_get_history_round_trips():
    store = SqliteThreadStateStore(":memory:")
    msgs = [
        {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b"},
    ]
    store.set_history("T1", msgs)
    assert store.get_history("T1") == msgs


def test_set_history_trims_to_max_history():
    store = SqliteThreadStateStore(":memory:")
    msgs = [{"role": "user", "content": f"msg{i}"} for i in range(MAX_HISTORY + 50)]
    store.set_history("T1", msgs)
    retained = store.get_history("T1")
    assert len(retained) == MAX_HISTORY
    # Newest kept; oldest dropped
    assert retained[0]["content"] == f"msg{50}"
    assert retained[-1]["content"] == f"msg{MAX_HISTORY + 49}"


def test_get_history_returns_defensive_copy():
    """JSON deserialization gives a fresh list each call — mutation is safe."""
    store = SqliteThreadStateStore(":memory:")
    store.set_history("T1", [{"role": "user", "content": "original"}])
    returned = store.get_history("T1")
    returned.append({"role": "user", "content": "mutated"})
    assert len(store.get_history("T1")) == 1


def test_history_isolated_per_thread():
    store = SqliteThreadStateStore(":memory:")
    store.set_history("T1", [{"role": "user", "content": "a"}])
    store.set_history("T2", [{"role": "user", "content": "b"}])
    assert store.get_history("T1") != store.get_history("T2")


# ---------------------------------------------------------------------------
# Cached file
# ---------------------------------------------------------------------------

def test_get_cached_file_none_for_unknown_thread():
    store = SqliteThreadStateStore(":memory:")
    assert store.get_cached_file("nonexistent") is None


def test_set_then_get_cached_file_round_trips():
    store = SqliteThreadStateStore(":memory:")
    cached = {"path": "/tmp/r.hwpx", "kind": "hwpx", "size_kb": 100.0}
    store.set_cached_file("T1", cached)
    assert store.get_cached_file("T1") == cached


def test_set_cached_file_overwrites_previous():
    store = SqliteThreadStateStore(":memory:")
    store.set_cached_file("T1", {"path": "/tmp/a.hwpx", "kind": "hwpx", "size_kb": 1.0})
    store.set_cached_file("T1", {"path": "/tmp/b.hwpx", "kind": "hwpx", "size_kb": 2.0})
    assert store.get_cached_file("T1")["path"] == "/tmp/b.hwpx"


def test_cached_file_isolated_per_thread():
    store = SqliteThreadStateStore(":memory:")
    store.set_cached_file("T1", {"path": "/tmp/a.hwpx", "kind": "hwpx", "size_kb": 1.0})
    store.set_cached_file("T2", {"path": "/tmp/b.hwpx", "kind": "hwpx", "size_kb": 2.0})
    assert store.get_cached_file("T1")["path"] == "/tmp/a.hwpx"
    assert store.get_cached_file("T2")["path"] == "/tmp/b.hwpx"


# ---------------------------------------------------------------------------
# Set-history and set-cached-file coexist on the same row
# ---------------------------------------------------------------------------

def test_set_history_does_not_clobber_cached_file():
    store = SqliteThreadStateStore(":memory:")
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "pdf", "size_kb": 50.0})
    store.set_history("T1", [{"role": "user", "content": "hi"}])
    assert store.get_cached_file("T1")["path"] == "/tmp/x"
    assert store.get_history("T1")[0]["content"] == "hi"


def test_set_cached_file_does_not_clobber_history():
    store = SqliteThreadStateStore(":memory:")
    store.set_history("T1", [{"role": "user", "content": "hi"}])
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "pdf", "size_kb": 50.0})
    assert store.get_history("T1")[0]["content"] == "hi"
    assert store.get_cached_file("T1")["path"] == "/tmp/x"


# ---------------------------------------------------------------------------
# clear_thread
# ---------------------------------------------------------------------------

def test_clear_thread_drops_both_buckets():
    store = SqliteThreadStateStore(":memory:")
    store.set_history("T1", [{"role": "user", "content": "x"}])
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "hwpx", "size_kb": 1.0})

    store.clear_thread("T1")

    assert store.get_history("T1") == []
    assert store.get_cached_file("T1") is None


def test_clear_thread_is_idempotent():
    store = SqliteThreadStateStore(":memory:")
    store.clear_thread("never_existed")
    store.clear_thread("never_existed")


# ---------------------------------------------------------------------------
# Persistence — on-disk SQLite survives close/reopen
# ---------------------------------------------------------------------------

def test_persistence_survives_reopen(tmp_path):
    db = tmp_path / "kbs.db"
    store_a = SqliteThreadStateStore(db)
    store_a.set_history("T1", [{"role": "user", "content": "live"}])
    store_a.set_cached_file("T1", {"path": "/tmp/x", "kind": "pdf", "size_kb": 1.0})

    # New instance reads the same file — simulates a process restart.
    store_b = SqliteThreadStateStore(db)
    assert store_b.get_history("T1") == [{"role": "user", "content": "live"}]
    assert store_b.get_cached_file("T1") == {"path": "/tmp/x", "kind": "pdf", "size_kb": 1.0}


def test_creates_parent_directory(tmp_path):
    """Parent dir is created if it doesn't exist (Fly volume mount case)."""
    db = tmp_path / "nested" / "subdir" / "kbs.db"
    SqliteThreadStateStore(db)
    assert db.parent.is_dir()


# ---------------------------------------------------------------------------
# Anthropic SDK Block serialization
# ---------------------------------------------------------------------------

def test_serializes_anthropic_block_objects():
    """Blocks have .model_dump(); we must call it before JSON-encoding.

    Without this, json.dumps would raise on a Pydantic model. We mimic the
    SDK contract with SimpleNamespace exposing model_dump().
    """
    class FakeTextBlock:
        def __init__(self, text: str):
            self.text = text
            self.type = "text"

        def model_dump(self):
            return {"type": self.type, "text": self.text}

    block = FakeTextBlock("hello")
    store = SqliteThreadStateStore(":memory:")
    store.set_history(
        "T1",
        [{"role": "assistant", "content": [block]}],
    )
    restored = store.get_history("T1")
    assert restored == [
        {"role": "assistant", "content": [{"type": "text", "text": "hello"}]}
    ]


def test_mixed_content_string_and_blocks():
    """User messages are strings; assistant messages are lists of blocks."""
    class FakeBlock:
        def model_dump(self):
            return {"type": "text", "text": "bot reply"}

    store = SqliteThreadStateStore(":memory:")
    store.set_history(
        "T1",
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": [FakeBlock()]},
        ],
    )
    restored = store.get_history("T1")
    assert restored[0] == {"role": "user", "content": "hi"}
    assert restored[1] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "bot reply"}],
    }


def test_unicode_korean_round_trips():
    """ensure_ascii=False keeps Korean readable in the JSON column."""
    store = SqliteThreadStateStore(":memory:")
    store.set_history("T1", [{"role": "user", "content": "안녕하세요 김비서"}])
    assert store.get_history("T1") == [{"role": "user", "content": "안녕하세요 김비서"}]
