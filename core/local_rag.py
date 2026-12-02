"""Private, bounded SQLite FTS index for user-allowlisted text folders."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

_BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ALLOWLIST_PATH = _BASE_DIR / "config" / "rag_allowlist.json"
DEFAULT_INDEX_PATH = _BASE_DIR / "memory" / "local_rag.sqlite3"
_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".rst", ".csv", ".tsv", ".log"})
_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "__pycache__", ".pytest_cache", "build", "dist", "secrets", "credentials",
    "private", "tokens", "api_keys",
})
_SECRET_NAME = re.compile(
    r"(?i)(?:^\.env(?:\.|$)|api.?keys?|passwords?|credentials?|secrets?|tokens?|"
    r"private.?keys?|id_rsa|id_ed25519|\.pem$|\.p12$|\.pfx$|\.key$)"
)
_QUERY_TOKEN = re.compile(r"[^\W_]{2,}", re.UNICODE)
_ROOT_ID = re.compile(r"[A-Za-z0-9_-]{1,50}\Z")
MAX_FILES = 300
MAX_FILE_BYTES = 250_000
MAX_TOTAL_BYTES = 20_000_000
MAX_DEPTH = 6
MAX_CHUNK_CHARS = 4_000
MAX_RESULTS = 20


class LocalRAG:
    def __init__(
        self,
        *,
        allowlist_path: str | Path = DEFAULT_ALLOWLIST_PATH,
        index_path: str | Path = DEFAULT_INDEX_PATH,
    ) -> None:
        self.allowlist_path = Path(allowlist_path)
        self.index_path = Path(index_path)
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks USING fts5(
                    root_id UNINDEXED,
                    relative_path UNINDEXED,
                    start_line UNINDEXED,
                    end_line UNINDEXED,
                    text
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_file_meta (
                    root_id TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (root_id, relative_path)
                )
                """
            )

    def index_root(self, root_id: str) -> dict[str, Any]:
        root_id, root = self._authorized_root(root_id)
        files, scan = self._scan(root)
        with self._connection() as connection:
            existing_meta = {
                row["relative_path"]: (
                    int(row["file_size"]),
                    int(row["mtime_ns"]),
                    int(row["chunk_count"]),
                )
                for row in connection.execute(
                    """
                    SELECT relative_path, file_size, mtime_ns, chunk_count
                    FROM rag_file_meta WHERE root_id = ?
                    """,
                    (root_id,),
                ).fetchall()
            }

        chunks: list[tuple[str, str, str, str, str]] = []
        changed_paths: list[str] = []
        meta_rows: list[tuple[str, str, int, int, int]] = []
        current_paths: set[str] = set()
        cached_files = 0
        cached_chunks = 0
        total_bytes = 0
        for path in files:
            before = path.stat()
            if before.st_size > MAX_FILE_BYTES:
                scan["skipped_large"] += 1
                continue
            total_bytes += before.st_size
            if total_bytes > MAX_TOTAL_BYTES:
                raise ValueError("La cartella supera il limite totale di indicizzazione.")
            rel = path.relative_to(root).as_posix()
            current_paths.add(rel)
            prior = existing_meta.get(rel)
            if prior is not None and prior[:2] == (before.st_size, before.st_mtime_ns):
                cached_files += 1
                cached_chunks += prior[2]
                continue
            try:
                contents = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                raise RuntimeError(
                    f"Impossibile leggere un documento autorizzato: {rel}"
                ) from exc
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise RuntimeError(
                    f"Il documento è cambiato durante l'indicizzazione: {rel}"
                )
            file_chunks = self._chunks(contents)
            changed_paths.append(rel)
            meta_rows.append((root_id, rel, before.st_size, before.st_mtime_ns, len(file_chunks)))
            chunks.extend(
                (root_id, rel, str(start), str(end), text)
                for start, end, text in file_chunks
            )

        removed_paths = [rel for rel in existing_meta if rel not in current_paths]
        with self._connection() as connection:
            for rel in (*removed_paths, *changed_paths):
                connection.execute(
                    "DELETE FROM rag_chunks WHERE root_id = ? AND relative_path = ?",
                    (root_id, rel),
                )
            for rel in removed_paths:
                connection.execute(
                    "DELETE FROM rag_file_meta WHERE root_id = ? AND relative_path = ?",
                    (root_id, rel),
                )
            if meta_rows:
                connection.executemany(
                    """
                    INSERT INTO rag_file_meta
                        (root_id, relative_path, file_size, mtime_ns, chunk_count)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(root_id, relative_path) DO UPDATE SET
                        file_size = excluded.file_size,
                        mtime_ns = excluded.mtime_ns,
                        chunk_count = excluded.chunk_count
                    """,
                    meta_rows,
                )
            if chunks:
                connection.executemany(
                    """
                    INSERT INTO rag_chunks
                        (root_id, relative_path, start_line, end_line, text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    chunks,
                )
        return {
            "ok": True,
            "root_id": root_id,
            "indexed_files": len(files) - scan["skipped_large"],
            "indexed_chunks": len(chunks) + cached_chunks,
            "cached_files": cached_files,
            "skipped_large": scan["skipped_large"],
        }

    def search(
        self,
        query: str,
        *,
        root_id: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("La ricerca deve contenere 1-200 caratteri.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
            raise ValueError(f"limit deve essere compreso tra 1 e {MAX_RESULTS}.")
        terms = _QUERY_TOKEN.findall(query.casefold())[:12]
        if not terms:
            raise ValueError("La ricerca non contiene termini testuali utilizzabili.")
        match = " AND ".join(f'"{term}"*' for term in terms)
        if root_id is not None:
            authorized_id, _ = self._authorized_root(root_id)
            root_clause = "AND root_id = ?"
            parameters: tuple[Any, ...] = (match, authorized_id, limit)
        else:
            allowed = self._authorized_roots()
            if not allowed:
                raise PermissionError("Nessuna cartella configurata nella allowlist RAG.")
            placeholders = ",".join("?" for _ in allowed)
            root_clause = f"AND root_id IN ({placeholders})"
            parameters = (match, *allowed, limit)
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT root_id, relative_path, start_line, end_line,
                       snippet(rag_chunks, 4, '', '', ' … ', 18) AS excerpt,
                       bm25(rag_chunks) AS rank
                FROM rag_chunks
                WHERE rag_chunks MATCH ? {root_clause}
                ORDER BY rank
                LIMIT ?
                """,
                parameters,
            ).fetchall()
        return [
            {
                "root_id": row["root_id"],
                "relative_path": row["relative_path"],
                "start_line": int(row["start_line"]),
                "end_line": int(row["end_line"]),
                "excerpt": row["excerpt"][:1_000],
            }
            for row in rows
        ]

    def remove(self, root_id: str, relative_path: str | None = None) -> dict[str, Any]:
        root_id = self._validate_root_id(root_id)
        if relative_path is None:
            where = "root_id = ?"
            parameters = (root_id,)
        else:
            safe_path = self._relative_path(relative_path)
            where = "root_id = ? AND relative_path = ?"
            parameters = (root_id, safe_path)
        with self._connection() as connection:
            cursor = connection.execute(
                f"DELETE FROM rag_chunks WHERE {where}",
                parameters,
            )
            connection.execute(
                f"DELETE FROM rag_file_meta WHERE {where}",
                parameters,
            )
        return {"ok": True, "root_id": root_id, "removed_chunks": cursor.rowcount}

    def _authorized_roots(self) -> list[str]:
        roots = self._read_allowlist()
        for root_id in roots:
            self._authorized_root(root_id)
        return list(roots)

    def _authorized_root(self, root_id: str) -> tuple[str, Path]:
        root_id = self._validate_root_id(root_id)
        configured = self._read_allowlist()
        raw_path = configured.get(root_id)
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise PermissionError("Cartella non autorizzata dalla allowlist RAG.")
        candidate = Path(os.path.expandvars(raw_path.strip().strip('"').strip("'"))).expanduser()
        if not candidate.is_absolute():
            raise PermissionError("Le cartelle RAG devono essere percorsi assoluti.")
        if any(self._is_reparse_point(item) for item in (candidate, *candidate.parents)):
            raise PermissionError("Percorsi symlink/junction esclusi dall'indice RAG.")
        try:
            root = candidate.resolve(strict=True)
        except FileNotFoundError as exc:
            raise FileNotFoundError("La cartella autorizzata non è disponibile.") from exc
        if (
            not root.is_dir()
            or root.parent == root
            or self._is_private_path(root)
            or root.name.casefold() in _SKIP_DIRS
        ):
            raise PermissionError("La radice RAG deve essere una cartella locale specifica.")
        return root_id, root

    @staticmethod
    def _validate_root_id(root_id: str) -> str:
        if not isinstance(root_id, str) or not _ROOT_ID.fullmatch(root_id):
            raise ValueError("root_id non valido.")
        return root_id

    def _read_allowlist(self) -> dict[str, str]:
        try:
            data = json.loads(self.allowlist_path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise RuntimeError("Impossibile leggere la allowlist RAG.") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("La allowlist RAG non contiene JSON valido.") from exc
        if not isinstance(data, dict) or set(data) != {"roots"}:
            raise RuntimeError("La allowlist RAG deve contenere solo l'oggetto roots.")
        roots = data["roots"]
        if not isinstance(roots, dict):
            raise RuntimeError("L'oggetto roots della allowlist RAG non è valido.")
        if any(
            not isinstance(key, str)
            or not _ROOT_ID.fullmatch(key)
            or not isinstance(value, str)
            or not value.strip()
            for key, value in roots.items()
        ):
            raise RuntimeError("La allowlist RAG contiene radici non valide.")
        return roots

    def _scan(self, root: Path) -> tuple[list[Path], dict[str, int]]:
        pending: list[tuple[Path, int]] = [(root, 0)]
        files: list[Path] = []
        stats = {"skipped_large": 0}
        while pending:
            directory, depth = pending.pop()
            try:
                entries = sorted(directory.iterdir(), key=lambda item: item.name.casefold())
            except OSError as exc:
                raise RuntimeError(
                    f"Impossibile enumerare la cartella autorizzata: "
                    f"{directory.relative_to(root).as_posix() or '.'}"
                ) from exc
            for path in entries:
                if self._is_reparse_point(path) or self._is_private_path(path):
                    continue
                if path.is_dir():
                    if depth < MAX_DEPTH and path.name.casefold() not in _SKIP_DIRS:
                        pending.append((path, depth + 1))
                    continue
                if not path.is_file() or path.suffix.casefold() not in _TEXT_EXTENSIONS:
                    continue
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(root):
                    raise PermissionError("Un documento ha oltrepassato la radice autorizzata.")
                files.append(resolved)
                if len(files) > MAX_FILES:
                    raise ValueError(f"La cartella supera il limite di {MAX_FILES} documenti.")
        return files, stats

    @staticmethod
    def _chunks(contents: str) -> list[tuple[int, int, str]]:
        chunks = []
        parts: list[str] = []
        start: int | None = None
        end = 0
        size = 0
        for number, line in enumerate(contents.splitlines(), start=1):
            if not line.strip():
                continue
            segments = [
                line[index:index + MAX_CHUNK_CHARS]
                for index in range(0, max(1, len(line)), MAX_CHUNK_CHARS)
            ]
            for segment in segments:
                if size and size + len(segment) + 1 > MAX_CHUNK_CHARS:
                    assert start is not None
                    chunks.append((start, end, "\n".join(parts)))
                    parts = []
                    size = 0
                    start = None
                if start is None:
                    start = number
                parts.append(segment)
                size += len(segment) + 1
                end = number
        if parts:
            assert start is not None
            chunks.append((start, end, "\n".join(parts)))
        return chunks

    @staticmethod
    def _relative_path(raw: str) -> str:
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 1_000:
            raise ValueError("relative_path non valido.")
        candidate = PurePosixPath(raw.replace("\\", "/"))
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError("relative_path deve rimanere dentro la radice autorizzata.")
        normalized = candidate.as_posix()
        if normalized in {"", "."}:
            raise ValueError("relative_path deve identificare un documento.")
        return normalized

    @staticmethod
    def _is_private_name(name: str) -> bool:
        return name.startswith(".") or bool(_SECRET_NAME.search(name))

    @classmethod
    def _is_private_path(cls, path: Path) -> bool:
        if cls._is_private_name(path.name):
            return True
        try:
            return bool(os.stat(path, follow_symlinks=False).st_file_attributes & 0x2)
        except (AttributeError, OSError):
            return False

    @staticmethod
    def _is_reparse_point(path: Path) -> bool:
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            return True
        try:
            return bool(os.stat(path, follow_symlinks=False).st_file_attributes & 0x400)
        except (AttributeError, OSError):
            return False

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        from core.sqlite_utils import open_sqlite

        with open_sqlite(self.index_path, ensure_parent=False) as connection:
            yield connection
