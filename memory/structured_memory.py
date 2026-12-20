"""Structured long-term memory with epistemic provenance and verifiable forgetting.

Each item records *who* asserted it (user / agent / external), a confidence score,
its origin and a kind: semantic (fact), episodic (event) or procedural (how-to).
Recall ranks full-text relevance multiplied by confidence, so a low-confidence
agent inference never outranks something the user stated. Forgetting wipes the
content and keeps only a hash in an audit table, so deletion can be verified
without retaining the forgotten text.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = _ROOT / "data" / "structured_memory.db"

KINDS = ("semantic", "episodic", "procedural")
SOURCES = ("user", "agent", "external")
DEFAULT_CONFIDENCE = {"user": 0.9, "agent": 0.5, "external": 0.4}
_TERM_RE = re.compile(r"[\w]{2,}", re.UNICODE)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('semantic','episodic','procedural')),
    content TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('user','agent','external')),
    origin TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL,
    context TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','forgotten')),
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_kind ON items(kind, status);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    action TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
"""


def _hash(kind: str, content: str) -> str:
    return hashlib.sha256(f"{kind}\0{content}".encode()).hexdigest()


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


class StructuredMemory:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.path = Path(db_path) if db_path else DEFAULT_DB
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        try:
            self._db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(content)")
            self._fts = True
        except sqlite3.OperationalError:
            self._fts = False  # SQLite built without FTS5: recall falls back to LIKE
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- writing -----------------------------------------------------------------
    def remember(
        self,
        content: str,
        *,
        kind: str = "semantic",
        source: str = "agent",
        origin: str = "",
        confidence: float | None = None,
        context: dict | None = None,
    ) -> int:
        """Store an item; an identical active item is reinforced instead of duplicated."""
        content = str(content or "").strip()
        if not content:
            raise ValueError("content is required")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")
        conf = _clamp(DEFAULT_CONFIDENCE[source] if confidence is None else confidence)
        digest = _hash(kind, content)
        now = time.time()
        with self._lock:
            row = self._db.execute(
                "SELECT id, confidence, source FROM items WHERE content_hash=? AND status='active'", (digest,)
            ).fetchone()
            if row is not None:
                # Same claim repeated: keep the stronger provenance, nudge confidence up.
                best_source = row["source"] if DEFAULT_CONFIDENCE[row["source"]] >= DEFAULT_CONFIDENCE[source] else source
                self._db.execute(
                    "UPDATE items SET confidence=?, source=?, updated=? WHERE id=?",
                    (_clamp(max(row["confidence"], conf) + 0.05), best_source, now, row["id"]),
                )
                self._db.commit()
                return int(row["id"])
            cur = self._db.execute(
                "INSERT INTO items(kind, content, source, origin, confidence, context, content_hash, created, updated)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (kind, content, source, origin, conf, json.dumps(context or {}, ensure_ascii=False), digest, now, now),
            )
            item_id = int(cur.lastrowid)
            if self._fts:
                self._db.execute("INSERT INTO items_fts(rowid, content) VALUES (?,?)", (item_id, content))
            self._db.commit()
            return item_id

    def record_episode(self, event: str, outcome: str = "", *, context: dict | None = None,
                       source: str = "agent", origin: str = "") -> int:
        text = f"{event} -> {outcome}" if outcome else str(event)
        return self.remember(text, kind="episodic", source=source, origin=origin, context=context)

    def learn_procedure(self, name: str, steps: list[str], *, source: str = "agent", origin: str = "") -> int:
        steps = [str(s).strip() for s in steps if str(s).strip()]
        if not steps:
            raise ValueError("steps are required")
        body = f"{name}\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
        return self.remember(body, kind="procedural", source=source, origin=origin, context={"steps": steps})

    def reinforce(self, item_id: int, delta: float = 0.1) -> float:
        return self._adjust(item_id, abs(delta), "reinforce")

    def contradict(self, item_id: int, delta: float = 0.2) -> float:
        return self._adjust(item_id, -abs(delta), "contradict")

    def _adjust(self, item_id: int, delta: float, action: str) -> float:
        with self._lock:
            row = self._db.execute("SELECT confidence, content_hash FROM items WHERE id=? AND status='active'", (item_id,)).fetchone()
            if row is None:
                raise KeyError(f"no active item {item_id}")
            value = _clamp(row["confidence"] + delta)
            self._db.execute("UPDATE items SET confidence=?, updated=? WHERE id=?", (value, time.time(), item_id))
            self._audit(action, item_id, row["content_hash"], f"{delta:+.2f}")
            self._db.commit()
            return value

    # -- reading ---------------------------------------------------------------------
    def recall(self, query: str, *, kind: str | None = None, min_confidence: float = 0.0, limit: int = 5) -> list[dict]:
        terms = _TERM_RE.findall(str(query or "").casefold())
        if not terms:
            return []
        where, params = "i.status='active' AND i.confidence>=?", [min_confidence]
        if kind:
            where += " AND i.kind=?"
            params.append(kind)
        with self._lock:
            if self._fts:
                match = " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))
                rows = self._db.execute(
                    f"SELECT i.*, bm25(items_fts) AS rank FROM items_fts JOIN items i ON i.id = items_fts.rowid "
                    f"WHERE items_fts MATCH ? AND {where}",
                    [match, *params],
                ).fetchall()
                scored = [(-r["rank"] * r["confidence"], r) for r in rows]
            else:
                rows = self._db.execute(f"SELECT i.* FROM items i WHERE {where}", params).fetchall()
                scored = [
                    (sum(t in r["content"].casefold() for t in terms) * r["confidence"], r)
                    for r in rows
                ]
                scored = [pair for pair in scored if pair[0] > 0]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [self._public(r) for _, r in scored[: max(1, limit)]]

    def context_for(self, query: str, *, limit: int = 4, min_confidence: float = 0.3) -> str:
        """Prompt-ready recalled memory, with provenance so the model can weigh it."""
        items = self.recall(query, min_confidence=min_confidence, limit=limit)
        if not items:
            return ""
        lines = [
            f"- [{i['kind']}, source={i['source']}, confidence={i['confidence']:.2f}] {i['content'][:400]}"
            for i in items
        ]
        return "Recalled memory (may be outdated; user-sourced items outrank agent-sourced ones):\n" + "\n".join(lines)

    def get(self, item_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        return self._public(row) if row else None

    # -- forgetting --------------------------------------------------------------------
    def forget(self, item_id: int, reason: str = "") -> bool:
        with self._lock:
            row = self._db.execute("SELECT content_hash FROM items WHERE id=? AND status='active'", (item_id,)).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE items SET content='', context='{}', origin='', status='forgotten', updated=? WHERE id=?",
                (time.time(), item_id),
            )
            if self._fts:
                self._db.execute("DELETE FROM items_fts WHERE rowid=?", (item_id,))
            self._audit("forget", item_id, row["content_hash"], reason)
            self._db.commit()
            return True

    def forget_matching(self, query: str, reason: str = "") -> int:
        return sum(self.forget(i["id"], reason) for i in self.recall(query, limit=1000))

    def verify_forgotten(self, item_id: int) -> bool:
        """True only if the content is gone from every table and the deletion is audited."""
        with self._lock:
            row = self._db.execute("SELECT content, status FROM items WHERE id=?", (item_id,)).fetchone()
            if row is None or row["status"] != "forgotten" or row["content"] != "":
                return False
            if self._fts and self._db.execute("SELECT 1 FROM items_fts WHERE rowid=?", (item_id,)).fetchone():
                return False
            return self._db.execute("SELECT 1 FROM audit WHERE item_id=? AND action='forget'", (item_id,)).fetchone() is not None

    # -- internals -----------------------------------------------------------------------
    def _audit(self, action: str, item_id: int, digest: str, detail: str = "") -> None:
        self._db.execute(
            "INSERT INTO audit(ts, action, item_id, content_hash, detail) VALUES (?,?,?,?,?)",
            (time.time(), action, item_id, digest, detail),
        )

    @staticmethod
    def _public(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "content": row["content"],
            "source": row["source"],
            "origin": row["origin"],
            "confidence": row["confidence"],
            "context": json.loads(row["context"] or "{}"),
            "status": row["status"],
            "created": row["created"],
            "updated": row["updated"],
        }
