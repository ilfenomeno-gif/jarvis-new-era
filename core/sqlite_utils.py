"""Deterministic SQLite connection context manager preventing handle leaks."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def open_sqlite(
    path: str | Path,
    *,
    timeout: float = 5.0,
    busy_timeout_ms: int = 5000,
    foreign_keys: bool = False,
    row_factory: object = sqlite3.Row,
    ensure_parent: bool = True,
) -> Iterator[sqlite3.Connection]:
    """Open a transactional SQLite connection and always close it on exit."""
    db_path = Path(path)
    if ensure_parent:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=timeout)
    try:
        if row_factory is not None:
            connection.row_factory = row_factory
        connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        if foreign_keys:
            connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()
