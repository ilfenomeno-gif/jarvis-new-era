"""Private SQLite memory and checkpoints for Jarvis intellectual workflows."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import weakref
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.guardrails import redact_sensitive
from core.internal_workflow import default_database_path

MEMORY_SCOPES = frozenset({"session", "project", "long_term"})
_LIVE_STORES_LOCK = threading.Lock()
_LIVE_STORES: weakref.WeakSet[MemoryStore] = weakref.WeakSet()
_log = logging.getLogger(__name__)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, dict):
        return {
            (_sanitize_value(k) if isinstance(k, str) else k): _sanitize_value(v)
            for k, v in value.items()
        }
    return value


def close_all_memory_stores() -> None:
    """Close every live MemoryStore tracked in the current process."""
    with _LIVE_STORES_LOCK:
        stores = tuple(_LIVE_STORES)
    for store in stores:
        with suppress(Exception):
            store.close()


class _PooledConnection:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.lock = threading.RLock()
        self.closed = False


def _close_pooled_entry(entry: _PooledConnection) -> None:
    """Close a pooled SQLite connection deterministically when its owner thread exits."""
    with entry.lock:
        if not entry.closed:
            entry.closed = True
            with suppress(sqlite3.Error):
                entry.connection.close()


def _json_value(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ValueError("Memory values must be JSON serializable.") from exc


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class MemoryStore:
    """Transactional SQLite storage sharing Jarvis's private application database."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else default_database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pool_flag = os.environ.get(
            "JARVIS_MEMORY_POOL", os.environ.get("JARVIS_SQLITE_POOLED", "1")
        )
        self._pooled = pool_flag == "1"
        self._connection_lock = threading.RLock()
        self._thread_connections = threading.local()
        self._pool_connections: weakref.WeakKeyDictionary[
            threading.Thread, _PooledConnection
        ] = weakref.WeakKeyDictionary()
        self._initialize()
        with _LIVE_STORES_LOCK:
            _LIVE_STORES.add(self)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.path,
            timeout=5.0,
            check_same_thread=not self._pooled,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if not self._pooled:
            connection = self._connect()
            try:
                with connection:
                    yield connection
            finally:
                connection.close()
            return

        while True:
            current_thread = threading.current_thread()
            with self._connection_lock:
                entry = getattr(self._thread_connections, "entry", None)
                if entry is None or entry.closed:
                    connection = self._connect()
                    connection.execute("PRAGMA journal_mode = WAL")
                    connection.execute("PRAGMA synchronous = NORMAL")
                    entry = _PooledConnection(connection)
                    self._thread_connections.entry = entry
                    self._pool_connections[current_thread] = entry
                    weakref.finalize(current_thread, _close_pooled_entry, entry)
            with entry.lock:
                if entry.closed:
                    continue
                with entry.connection:
                    yield entry.connection
                return

    def close(self) -> None:
        """Close all optional per-thread connections after a best-effort WAL checkpoint."""
        if not self._pooled:
            return
        with self._connection_lock:
            entries = tuple(self._pool_connections.values())
            self._pool_connections.clear()
        for entry in reversed(entries):
            with entry.lock:
                if not entry.closed:
                    try:
                        entry.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except sqlite3.Error as exc:
                        _log.debug("MemoryStore WAL checkpoint skipped: %s", type(exc).__name__)
                    break
        for entry in entries:
            _close_pooled_entry(entry)

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS jarvis_memory (
                    scope TEXT NOT NULL,
                    memory_key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (scope, memory_key)
                );
                CREATE TABLE IF NOT EXISTS jarvis_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jarvis_records (
                    namespace TEXT NOT NULL,
                    record_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (namespace, record_key)
                );
                CREATE TABLE IF NOT EXISTS jarvis_intellectual_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_key TEXT NOT NULL UNIQUE,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kg_nodes (
                    entity_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    label TEXT NOT NULL,
                    properties_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kg_edges (
                    src_id TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    dst_id TEXT NOT NULL,
                    properties_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (src_id, relation, dst_id)
                );
                """
            )

    @staticmethod
    def _validate_scope(scope: str) -> str:
        if scope not in MEMORY_SCOPES:
            raise ValueError(f"scope must be one of {sorted(MEMORY_SCOPES)}.")
        return scope

    @staticmethod
    def _validate_key(key: str, label: str = "key") -> str:
        if not isinstance(key, str) or not key.strip() or len(key) > 500:
            raise ValueError(f"{label} must contain 1 to 500 characters.")
        return key.strip()

    def remember(self, scope: str, key: str, value: Any) -> Any:
        scope = self._validate_scope(scope)
        key = self._validate_key(key)
        sanitized = _sanitize_value(value)
        encoded = _json_value(sanitized)
        if len(encoded.encode("utf-8")) > 1_000_000:
            raise ValueError("Memory values must not exceed 1 MB.")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO jarvis_memory (scope, memory_key, value_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(scope, memory_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                WHERE value_json != excluded.value_json
                """,
                (scope, key, encoded, _now()),
            )
        return value

    def recall(self, scope: str, key: str) -> Any | None:
        scope = self._validate_scope(scope)
        key = self._validate_key(key)
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT value_json FROM jarvis_memory
                WHERE scope = ? AND memory_key = ?
                """,
                (scope, key),
            ).fetchone()
        return json.loads(row["value_json"]) if row else None

    def checkpoint(self, state: dict[str, Any] | None = None) -> str:
        """Persist an explicit state or a snapshot of all scoped memory."""
        if state is None:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT scope, memory_key, value_json FROM jarvis_memory
                    ORDER BY scope, memory_key
                    """
                ).fetchall()
            state = {
                "memory": [
                    {
                        "scope": row["scope"],
                        "key": row["memory_key"],
                        "value": json.loads(row["value_json"]),
                    }
                    for row in rows
                ]
            }
        if not isinstance(state, dict):
            raise ValueError("Checkpoint state must be a JSON object.")
        encoded = _json_value(state)
        checkpoint_id = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO jarvis_checkpoints (
                    checkpoint_id, state_json, created_at
                ) VALUES (?, ?, ?)
                """,
                (checkpoint_id, encoded, _now()),
            )
        return checkpoint_id

    def resume(self, checkpoint_id: str | None = None) -> dict[str, Any] | None:
        with self._connection() as connection:
            if checkpoint_id is None:
                row = connection.execute(
                    """
                    SELECT state_json FROM jarvis_checkpoints
                    ORDER BY created_at DESC, checkpoint_id DESC LIMIT 1
                    """
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT state_json FROM jarvis_checkpoints WHERE checkpoint_id = ?",
                    (checkpoint_id,),
                ).fetchone()
        return json.loads(row["state_json"]) if row else None

    def save_record(self, namespace: str, key: str, value: Any) -> None:
        namespace = self._validate_key(namespace, "namespace")
        key = self._validate_key(key)
        encoded = _json_value(_sanitize_value(value))
        if len(encoded.encode("utf-8")) > 2_000_000:
            raise ValueError("Stored records must not exceed 2 MB.")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO jarvis_records (namespace, record_key, payload_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(namespace, record_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                WHERE payload_json != excluded.payload_json
                """,
                (namespace, key, encoded, _now()),
            )

    def load_record(self, namespace: str, key: str) -> Any | None:
        namespace = self._validate_key(namespace, "namespace")
        key = self._validate_key(key)
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM jarvis_records
                WHERE namespace = ? AND record_key = ?
                """,
                (namespace, key),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def record_event(self, event_key: str, event_type: str, payload: Any) -> None:
        event_key = self._validate_key(event_key, "event_key")
        event_type = self._validate_key(event_type, "event_type")
        encoded = _json_value(_sanitize_value(payload))
        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO jarvis_intellectual_events (
                    event_key, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (event_key, event_type, encoded, _now()),
            )

    def list_events(self, event_prefix: str) -> list[dict[str, Any]]:
        event_prefix = self._validate_key(event_prefix, "event_prefix")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT event_key, event_type, payload_json, created_at
                FROM jarvis_intellectual_events
                WHERE event_key LIKE ? ESCAPE '\\'
                ORDER BY id
                """,
                (event_prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",),
            ).fetchall()
        return [
            {
                "event_key": row["event_key"],
                "event_type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # ── Knowledge Graph & Hybrid Search (opt-in JARVIS VIII foundation) ───────

    def upsert_entity(
        self,
        entity_id: str,
        entity_type: str,
        label: str,
        properties: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entity_id = self._validate_key(entity_id, "entity_id")
        entity_type = self._validate_key(entity_type, "entity_type")
        clean_label = str(_sanitize_value(label or entity_id)).strip()[:500]
        clean_props = _sanitize_value(dict(properties or {}))
        encoded = _json_value(clean_props)
        now = _now()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO kg_nodes (entity_id, entity_type, label, properties_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                    entity_type = excluded.entity_type,
                    label = excluded.label,
                    properties_json = excluded.properties_json,
                    updated_at = excluded.updated_at
                """,
                (entity_id, entity_type, clean_label, encoded, now),
            )
        return {
            "entity_id": entity_id,
            "entity_type": entity_type,
            "label": clean_label,
            "properties": clean_props,
            "updated_at": now,
        }

    def link_entities(
        self,
        src_id: str,
        relation: str,
        dst_id: str,
        properties: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        src_id = self._validate_key(src_id, "src_id")
        relation = self._validate_key(relation, "relation")
        dst_id = self._validate_key(dst_id, "dst_id")
        clean_props = _sanitize_value(dict(properties or {}))
        encoded = _json_value(clean_props)
        now = _now()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO kg_edges (src_id, relation, dst_id, properties_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(src_id, relation, dst_id) DO UPDATE SET
                    properties_json = excluded.properties_json,
                    updated_at = excluded.updated_at
                """,
                (src_id, relation, dst_id, encoded, now),
            )
        return {
            "src_id": src_id,
            "relation": relation,
            "dst_id": dst_id,
            "properties": clean_props,
            "updated_at": now,
        }

    def query_neighbors(
        self,
        entity_id: str,
        *,
        relation: str | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        entity_id = self._validate_key(entity_id, "entity_id")
        params: list[Any] = [entity_id, entity_id]
        rel_clause = ""
        if relation is not None:
            rel_clause = "AND e.relation = ?"
            params.append(self._validate_key(relation, "relation"))
        params.append(max(1, min(int(limit), 100)))
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT e.src_id, e.relation, e.dst_id, e.properties_json,
                       ns.label AS src_label, ns.entity_type AS src_type,
                       nd.label AS dst_label, nd.entity_type AS dst_type
                FROM kg_edges e
                LEFT JOIN kg_nodes ns ON ns.entity_id = e.src_id
                LEFT JOIN kg_nodes nd ON nd.entity_id = e.dst_id
                WHERE (e.src_id = ? OR e.dst_id = ?) {rel_clause}
                ORDER BY e.updated_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [
            {
                "src_id": row["src_id"],
                "src_label": row["src_label"] or row["src_id"],
                "src_type": row["src_type"] or "unknown",
                "relation": row["relation"],
                "dst_id": row["dst_id"],
                "dst_label": row["dst_label"] or row["dst_id"],
                "dst_type": row["dst_type"] or "unknown",
                "properties": json.loads(row["properties_json"]),
            }
            for row in rows
        ]

    def hybrid_search(
        self,
        query: str,
        *,
        scope: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        tokens = [tok.casefold() for tok in str(query or "").split() if len(tok.strip()) >= 2]
        if not tokens:
            return []
        max_items = max(1, min(int(limit), 50))
        hits: list[dict[str, Any]] = []
        with self._connection() as connection:
            if scope is not None:
                mem_rows = connection.execute(
                    "SELECT scope, memory_key, value_json FROM jarvis_memory WHERE scope = ?",
                    (self._validate_scope(scope),),
                ).fetchall()
            else:
                mem_rows = connection.execute(
                    "SELECT scope, memory_key, value_json FROM jarvis_memory"
                ).fetchall()
            node_rows = connection.execute(
                "SELECT entity_id, entity_type, label, properties_json FROM kg_nodes"
            ).fetchall()

        for row in mem_rows:
            hay = f"{row['memory_key']} {row['value_json']}".casefold()
            score = sum(1 for tok in tokens if tok in hay)
            if score > 0:
                hits.append({
                    "kind": "memory",
                    "score": float(score),
                    "scope": row["scope"],
                    "key": row["memory_key"],
                    "value": json.loads(row["value_json"]),
                })
        for row in node_rows:
            hay = f"{row['entity_id']} {row['entity_type']} {row['label']} {row['properties_json']}".casefold()
            score = sum(1 for tok in tokens if tok in hay)
            if score > 0:
                hits.append({
                    "kind": "entity",
                    "score": float(score) + 0.5,
                    "entity_id": row["entity_id"],
                    "entity_type": row["entity_type"],
                    "label": row["label"],
                    "properties": json.loads(row["properties_json"]),
                })
        hits.sort(key=lambda item: (-item["score"], str(item.get("key") or item.get("entity_id"))))
        return hits[:max_items]
