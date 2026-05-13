"""Tests for services.thread_state — in-memory adapter behavior."""

import pytest

from services.thread_state import (
    InMemoryThreadStateStore,
    MAX_HISTORY,
    STORE,
    ThreadStateStore,
)


# ---------------------------------------------------------------------------
# Protocol conformance
# ---------------------------------------------------------------------------

def test_in_memory_satisfies_protocol():
    """Structural typing: InMemoryThreadStateStore must satisfy ThreadStateStore."""
    store: ThreadStateStore = InMemoryThreadStateStore()
    # Touch every Protocol method so we know the signature matches at runtime
    assert store.get_history("T1") == []
    store.set_history("T1", [{"role": "user", "content": "hi"}])
    assert store.get_cached_file("T1") is None
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "hwpx"})
    store.clear_thread("T1")


def test_module_level_store_is_in_memory_adapter():
    assert isinstance(STORE, InMemoryThreadStateStore)


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

def test_get_history_returns_empty_list_for_unknown_thread():
    store = InMemoryThreadStateStore()
    assert store.get_history("nonexistent") == []


def test_set_then_get_history_round_trips():
    store = InMemoryThreadStateStore()
    msgs = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    store.set_history("T1", msgs)
    assert store.get_history("T1") == msgs


def test_set_history_trims_to_max_history():
    store = InMemoryThreadStateStore()
    msgs = [{"role": "user", "content": f"msg{i}"} for i in range(MAX_HISTORY + 50)]
    store.set_history("T1", msgs)
    retained = store.get_history("T1")
    assert len(retained) == MAX_HISTORY
    # Last N kept (newest messages, oldest dropped)
    assert retained[0]["content"] == f"msg{50}"
    assert retained[-1]["content"] == f"msg{MAX_HISTORY + 49}"


def test_get_history_returns_defensive_copy():
    """Mutating the returned list must NOT affect store state."""
    store = InMemoryThreadStateStore()
    store.set_history("T1", [{"role": "user", "content": "original"}])
    returned = store.get_history("T1")
    returned.append({"role": "user", "content": "mutated"})
    assert len(store.get_history("T1")) == 1


def test_set_history_stores_defensive_copy():
    """Mutating the input list after set_history must NOT affect store state."""
    store = InMemoryThreadStateStore()
    msgs = [{"role": "user", "content": "x"}]
    store.set_history("T1", msgs)
    msgs.append({"role": "assistant", "content": "y"})  # mutate caller's list
    assert len(store.get_history("T1")) == 1


def test_history_isolated_per_thread():
    store = InMemoryThreadStateStore()
    store.set_history("T1", [{"role": "user", "content": "a"}])
    store.set_history("T2", [{"role": "user", "content": "b"}])
    assert store.get_history("T1") != store.get_history("T2")


# ---------------------------------------------------------------------------
# Cached file
# ---------------------------------------------------------------------------

def test_get_cached_file_returns_none_for_unknown_thread():
    store = InMemoryThreadStateStore()
    assert store.get_cached_file("nonexistent") is None


def test_set_then_get_cached_file_round_trips():
    store = InMemoryThreadStateStore()
    cached = {"path": "/tmp/r.hwpx", "kind": "hwpx", "size_kb": 100.0}
    store.set_cached_file("T1", cached)
    assert store.get_cached_file("T1") == cached


def test_set_cached_file_overwrites_previous():
    store = InMemoryThreadStateStore()
    store.set_cached_file("T1", {"path": "/tmp/a.hwpx", "kind": "hwpx", "size_kb": 1.0})
    store.set_cached_file("T1", {"path": "/tmp/b.hwpx", "kind": "hwpx", "size_kb": 2.0})
    assert store.get_cached_file("T1")["path"] == "/tmp/b.hwpx"


def test_get_cached_file_returns_defensive_copy():
    store = InMemoryThreadStateStore()
    store.set_cached_file("T1", {"path": "/tmp/r.hwpx", "kind": "hwpx", "size_kb": 1.0})
    returned = store.get_cached_file("T1")
    returned["path"] = "MUTATED"
    assert store.get_cached_file("T1")["path"] == "/tmp/r.hwpx"


def test_cached_file_isolated_per_thread():
    store = InMemoryThreadStateStore()
    store.set_cached_file("T1", {"path": "/tmp/a.hwpx", "kind": "hwpx", "size_kb": 1.0})
    store.set_cached_file("T2", {"path": "/tmp/b.hwpx", "kind": "hwpx", "size_kb": 2.0})
    assert store.get_cached_file("T1")["path"] == "/tmp/a.hwpx"
    assert store.get_cached_file("T2")["path"] == "/tmp/b.hwpx"


# ---------------------------------------------------------------------------
# clear_thread
# ---------------------------------------------------------------------------

def test_clear_thread_drops_both_buckets():
    store = InMemoryThreadStateStore()
    store.set_history("T1", [{"role": "user", "content": "x"}])
    store.set_cached_file("T1", {"path": "/tmp/x", "kind": "hwpx", "size_kb": 1.0})

    store.clear_thread("T1")

    assert store.get_history("T1") == []
    assert store.get_cached_file("T1") is None


def test_clear_thread_is_idempotent():
    store = InMemoryThreadStateStore()
    store.clear_thread("never_existed")  # must not raise
    store.clear_thread("never_existed")  # still must not raise
