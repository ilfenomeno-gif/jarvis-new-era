import gc
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.memory_store import MemoryStore


@pytest.mark.parametrize("pooled", [False, True])
def test_memory_store_preserves_behavior_with_and_without_persistent_connection(
    tmp_path,
    monkeypatch,
    pooled,
):
    monkeypatch.setenv("JARVIS_MEMORY_POOL", "1" if pooled else "0")
    database = tmp_path / "memory.sqlite3"
    store = MemoryStore(database)
    try:
        store.remember("session", "state", {"step": 2})
        store.save_record("plan", "one", {"items": ["a", "b"]})
        store.record_event("session:1", "saved", {"ok": True})

        assert store.recall("session", "state") == {"step": 2}
        assert store.load_record("plan", "one") == {"items": ["a", "b"]}
        events = store.list_events("session:")
        assert len(events) == 1
        assert {key: events[0][key] for key in ("event_key", "event_type", "payload")} == {
            "event_key": "session:1",
            "event_type": "saved",
            "payload": {"ok": True},
        }
        checkpoint_id = store.checkpoint()
        assert store.resume(checkpoint_id) == {
            "memory": [{"scope": "session", "key": "state", "value": {"step": 2}}]
        }

        if pooled:
            entry = store._thread_connections.entry
            connection = entry.connection
            assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
            assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1
            store.recall("session", "state")
            assert store._thread_connections.entry is entry
        else:
            assert len(store._pool_connections) == 0
    finally:
        store.close()

    restarted = MemoryStore(database)
    try:
        assert restarted.recall("session", "state") == {"step": 2}
    finally:
        restarted.close()


@pytest.mark.parametrize("pooled", [False, True])
def test_memory_store_handles_concurrent_calls(tmp_path, monkeypatch, pooled):
    monkeypatch.setenv("JARVIS_MEMORY_POOL", "1" if pooled else "0")
    store = MemoryStore(tmp_path / "concurrent.sqlite3")
    try:
        def remember(index):
            key = f"parallel-{index}"
            store.remember("session", key, {"index": index})
            return store.recall("session", key)

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(remember, range(64)))

        assert results == [{"index": index} for index in range(64)]
    finally:
        store.close()


def test_memory_store_pool_uses_one_connection_per_thread_and_releases_dead_threads(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("JARVIS_MEMORY_POOL", "1")
    store = MemoryStore(tmp_path / "thread-local.sqlite3")
    active_ids = []
    pool_lock = threading.Lock()

    def worker():
        with store._connection() as c1:
            id1 = id(c1)
        with store._connection() as c2:
            id2 = id(c2)
        with pool_lock:
            active_ids.append((id1, id2))

    def _run_workers():
        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

    try:
        _run_workers()
        assert len(active_ids) == 4
        assert all(id1 == id2 for id1, id2 in active_ids)
        assert len({id1 for id1, _ in active_ids}) == 4

        deadline = time.monotonic() + 2.0
        while len(store._pool_connections) > 1 and time.monotonic() < deadline:
            gc.collect()
            time.sleep(0.01)
        assert len(store._pool_connections) <= 1
    finally:
        store.close()


def test_memory_store_pooled_close_checkpoints_wal_and_preserves_data(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_MEMORY_POOL", "1")
    db_path = tmp_path / "checkpoint.sqlite3"
    store = MemoryStore(db_path)
    store.remember("project", "wal_key", {"status": "persisted"})
    store.close()

    reopened = MemoryStore(db_path)
    try:
        assert reopened.recall("project", "wal_key") == {"status": "persisted"}
    finally:
        reopened.close()
