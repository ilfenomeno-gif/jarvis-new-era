"""Hierarchical Memory: Working (RAM ring buffer), Episodic (SQLite WAL), Semantic (lazy) & Cache."""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kernel.metrics import get_kernel_metrics

_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EPISODIC_DB = _ROOT / "data" / "episodic_memory.db"
_WORD_RE = re.compile(r"[a-zA-Z0-9àèéìòù]{2,}")

_STOPWORDS = frozenset(
    {
        # Italian
        "il", "lo", "la", "gli", "le", "un", "uno", "una",
        "di", "del", "dello", "della", "dei", "degli", "delle",
        "da", "dal", "dallo", "dalla", "dai", "dagli", "dalle",
        "in", "nel", "nello", "nella", "nei", "negli", "nelle",
        "su", "sul", "sullo", "sulla", "sui", "sugli", "sulle",
        "con", "per", "tra", "fra", "che", "chi", "cui", "cosa",
        "come", "dove", "quando", "quale", "quali", "quanto", "quanti", "quanta", "quante",
        "perché", "perche", "ma", "ed", "se", "non", "più", "piu",
        "mi", "ti", "ci", "vi", "si", "ne", "li",
        "mio", "mia", "miei", "mie", "tuo", "tua", "suo", "sua",
        "questo", "questa", "questi", "queste", "quello", "quella",
        "sono", "sei", "siamo", "siete", "ero", "era", "stato", "stata",
        "ho", "hai", "ha", "abbiamo", "avete", "hanno", "fare", "fatto",
        "puoi", "posso", "devo", "devi", "vuoi", "voglio", "allora", "qui", "qua",
        # English
        "the", "an", "and", "or", "but", "on", "at", "to", "for",
        "of", "with", "by", "from", "as", "is", "are", "was", "were",
        "be", "been", "being", "have", "has", "had", "do", "does", "did",
        "what", "when", "where", "who", "whom", "which", "why", "how",
        "this", "that", "these", "those", "my", "your", "his", "her",
        "its", "our", "their", "can", "could", "would", "should", "will",
        "about", "into", "over", "after", "before", "me", "you", "it",
    }
)


def _extract_terms(text: str, *, strip_stopwords: bool = True) -> list[str]:
    raw = [w for w in _WORD_RE.findall(str(text or "").casefold())]
    if not strip_stopwords:
        return raw
    filtered = [w for w in raw if w not in _STOPWORDS]
    return filtered if filtered else raw


def _lexical_relevance(query: str, text: str) -> float:
    q_terms = _extract_terms(query)
    d_terms = _extract_terms(text)
    if not q_terms or not d_terms:
        return 0.0
    q_set = set(q_terms)
    d_set = set(d_terms)
    exact_hits = len(q_set & d_set)
    stem_hits = 0.0
    for qt in q_set - d_set:
        if len(qt) < 5:
            continue
        q_stem = qt[:-1] if len(qt) >= 6 else qt[:5]
        for dt in d_set:
            if len(dt) < 5 or abs(len(qt) - len(dt)) > 3:
                continue
            d_stem = dt[:-1] if len(dt) >= 6 else dt[:5]
            if q_stem[:5] == d_stem[:5] and (dt.startswith(q_stem) or qt.startswith(d_stem)):
                stem_hits += 0.7
                break
    matched = exact_hits + stem_hits
    if matched <= 0.0:
        return 0.0
    recall = min(1.0, matched / len(q_set))
    jaccard = min(1.0, matched / len(q_set | d_set))
    return 0.65 * recall + 0.35 * jaccard


@dataclass(frozen=True)
class MemoryItem:
    topic: str
    content: str
    ts: float
    tags: tuple[str, ...] = ()
    metadata: dict[str, Any] | None = None


class WorkingMemory:
    """Bounded in-RAM ring buffer holding recent turns and sensory events."""

    def __init__(self, maxlen: int = 24) -> None:
        self._buf: deque[MemoryItem] = deque(maxlen=max(1, int(maxlen)))
        self._lock = threading.Lock()

    def push(
        self,
        topic: str,
        content: str,
        *,
        tags: tuple[str, ...] | list[str] = (),
        metadata: dict[str, Any] | None = None,
    ) -> MemoryItem:
        item = MemoryItem(
            topic=str(topic or "turn"),
            content=str(content or ""),
            ts=time.time(),
            tags=tuple(str(t) for t in tags),
            metadata=dict(metadata) if metadata else None,
        )
        with self._lock:
            self._buf.append(item)
        return item

    def recent(self, limit: int = 8) -> list[MemoryItem]:
        with self._lock:
            items = list(self._buf)
        return items[-max(1, int(limit)) :]

    def attend(self, query: str, *, limit: int = 8) -> list[tuple[MemoryItem, float]]:
        """Rank working memory items by query relevance and recency, demoting zero-relevance items."""
        cap = int(limit)
        if cap <= 0:
            return []
        with self._lock:
            items = list(self._buf)
        n = len(items)
        if n == 0:
            return []
        scored: list[tuple[MemoryItem, float, float]] = []
        for rank, item in enumerate(items):
            recency = (rank + 1) / n
            item_text = f"{item.topic} {item.content} {' '.join(item.tags)}"
            rel = _lexical_relevance(query, item_text)
            weight = 0.70 * rel + 0.30 * recency if rel > 0.0 else 0.05 * recency
            scored.append((item, round(weight, 6), recency))
        scored.sort(key=lambda row: (-row[1], -row[2]))
        return [(item, weight) for item, weight, _rec in scored[:cap]]

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()


class EpisodicMemory:
    """Append-only indexed SQLite WAL store with configurable TTL/row retention compaction."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        retention_days: float = 30.0,
        max_rows: int = 10_000,
    ) -> None:
        self._db_path = Path(db_path) if db_path is not None else DEFAULT_EPISODIC_DB
        self._retention_days = max(0.001, float(retention_days))
        self._max_rows = max(1, int(max_rows))
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS episodes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        topic TEXT NOT NULL,
                        content TEXT NOT NULL,
                        tags TEXT NOT NULL DEFAULT '',
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    );
                    CREATE INDEX IF NOT EXISTS idx_episodes_ts ON episodes(ts DESC);
                    CREATE INDEX IF NOT EXISTS idx_episodes_topic_ts ON episodes(topic, ts DESC);
                    CREATE TABLE IF NOT EXISTS ep_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "ts": float(row["ts"]),
            "topic": row["topic"],
            "content": row["content"],
            "tags": [t for t in str(row["tags"] or "").split(",") if t],
            "metadata": json.loads(row["metadata_json"] or "{}"),
        }

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT value FROM ep_meta WHERE key = ?",
                    (str(key),),
                ).fetchone()
                return str(row["value"]) if row is not None else default
            finally:
                conn.close()

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO ep_meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(key), str(value)),
                )
                conn.commit()
            finally:
                conn.close()

    def count(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM episodes").fetchone()
                return int(row["cnt"]) if row is not None else 0
            finally:
                conn.close()

    def all_ids(self) -> set[int]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT id FROM episodes").fetchall()
                return {int(r["id"]) for r in rows}
            finally:
                conn.close()

    def all_since(self, last_id: int, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id, ts, topic, content, tags, metadata_json FROM episodes "
                    "WHERE id > ? ORDER BY id ASC LIMIT ?",
                    (int(last_id), max(1, int(limit))),
                ).fetchall()
            finally:
                conn.close()
        return [self._row_to_dict(r) for r in rows]

    def delete_ids(self, ids: Iterable[int]) -> int:
        id_list = sorted({int(i) for i in ids})
        if not id_list:
            return 0
        deleted = 0
        with self._lock:
            conn = self._connect()
            try:
                for start in range(0, len(id_list), 500):
                    chunk = id_list[start : start + 500]
                    placeholders = ",".join("?" for _ in chunk)
                    cur = conn.execute(
                        f"DELETE FROM episodes WHERE id IN ({placeholders})",
                        chunk,
                    )
                    deleted += max(0, int(cur.rowcount or 0))
                conn.commit()
                if deleted > 0:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
        return deleted

    def append(
        self,
        topic: str,
        content: str,
        *,
        tags: tuple[str, ...] | list[str] = (),
        metadata: dict[str, Any] | None = None,
        ts: float | None = None,
    ) -> int:
        stamp = float(ts) if ts is not None else time.time()
        tags_str = ",".join(str(t) for t in tags)
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT INTO episodes (ts, topic, content, tags, metadata_json) VALUES (?, ?, ?, ?, ?)",
                    (stamp, str(topic or "event"), str(content or ""), tags_str, meta_str),
                )
                conn.commit()
                return int(cur.lastrowid or 0)
            finally:
                conn.close()

    def recent(self, limit: int = 10, *, topic: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                if topic:
                    rows = conn.execute(
                        "SELECT id, ts, topic, content, tags, metadata_json FROM episodes "
                        "WHERE topic = ? ORDER BY ts DESC, id DESC LIMIT ?",
                        (topic, max(1, int(limit))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, ts, topic, content, tags, metadata_json FROM episodes "
                        "ORDER BY ts DESC, id DESC LIMIT ?",
                        (max(1, int(limit)),),
                    ).fetchall()
            finally:
                conn.close()
        return [self._row_to_dict(r) for r in rows]

    def search(self, query: str, limit: int = 6) -> list[dict[str, Any]]:
        cap = max(1, int(limit))
        terms = list(dict.fromkeys(_extract_terms(query)))[:8]
        if not terms:
            return self.recent(limit=cap)
        patterns: list[str] = []
        for term in terms:
            patterns.append(term)
            if len(term) >= 6:
                patterns.append(term[:-1])
        patterns = list(dict.fromkeys(patterns))
        clauses = " OR ".join(
            "(LOWER(content) LIKE ? OR LOWER(topic) LIKE ? OR LOWER(tags) LIKE ?)"
            for _ in patterns
        )
        params: list[Any] = []
        for pat in patterns:
            like = f"%{pat}%"
            params.extend((like, like, like))
        pool_limit = max(64, cap * 8)
        params.append(pool_limit)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    f"SELECT id, ts, topic, content, tags, metadata_json FROM episodes "
                    f"WHERE {clauses} ORDER BY ts DESC, id DESC LIMIT ?",
                    params,
                ).fetchall()
            finally:
                conn.close()
        items = [self._row_to_dict(r) for r in rows]
        n = len(items)
        if n == 0:
            return []
        ranked: list[tuple[dict[str, Any], float, float]] = []
        for rank, item in enumerate(items):
            recency = (n - rank) / n
            haystack = f"{item['topic']} {item['content']} {' '.join(item['tags'])}"
            rel = _lexical_relevance(query, haystack)
            score = (0.75 * rel + 0.25 * recency) if rel > 0.0 else (0.05 * recency)
            ranked.append((item, score, item["ts"]))
        ranked.sort(key=lambda row: (-row[1], -row[2]))
        return [item for item, _score, _ts in ranked[:cap]]

    def compact(
        self,
        *,
        retention_days: float | None = None,
        max_rows: int | None = None,
        now: float | None = None,
    ) -> int:
        """Prune episodes older than TTL or exceeding max_rows; returns deleted row count."""
        days = self._retention_days if retention_days is None else max(0.001, float(retention_days))
        cap = self._max_rows if max_rows is None else max(1, int(max_rows))
        cutoff = (time.time() if now is None else float(now)) - (days * 86400.0)
        deleted = 0
        with self._lock:
            conn = self._connect()
            try:
                cur_ttl = conn.execute("DELETE FROM episodes WHERE ts < ?", (cutoff,))
                deleted += max(0, int(cur_ttl.rowcount or 0))
                cur_cap = conn.execute(
                    "DELETE FROM episodes WHERE id NOT IN "
                    "(SELECT id FROM episodes ORDER BY ts DESC, id DESC LIMIT ?)",
                    (cap,),
                )
                deleted += max(0, int(cur_cap.rowcount or 0))
                conn.commit()
                if deleted > 0:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
        return deleted

    def close(self) -> None:
        with self._lock:
            if not self._db_path.exists():
                return
            conn = self._connect()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()


def _text_vec(
    text: str,
    idf: dict[str, float] | None = None,
    *,
    default_idf: float = 1.0,
) -> dict[str, float]:
    tf: dict[str, float] = {}
    for w in _extract_terms(text):
        tf[w] = tf.get(w, 0.0) + 1.0
    vec: dict[str, float] = {}
    for w, count in tf.items():
        tf_weight = 1.0 + math.log(count) if count > 1.0 else 1.0
        w_idf = idf.get(w, default_idf) if idf is not None else 1.0
        vec[w] = tf_weight * w_idf
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm > 0:
        for k in vec:
            vec[k] /= norm
    return vec


class SemanticMemory:
    """Lazy on-demand TF-IDF / embedding semantic index built only when queried."""

    def __init__(self, embedder: Callable[[str], list[float]] | None = None) -> None:
        self._embedder = embedder
        self._lock = threading.RLock()
        self._records: list[tuple[str, str]] = []
        self._id_to_idx: dict[str, int] = {}
        self._index_built = False
        self._vectors: list[dict[str, float] | list[float]] = []
        self._idf: dict[str, float] = {}
        self._default_idf: float = 1.0

    @property
    def is_built(self) -> bool:
        return self._index_built

    def _invalidate_locked(self) -> None:
        self._index_built = False
        self._vectors.clear()
        self._idf.clear()
        self._default_idf = 1.0

    def add(self, doc_id: str, text: str) -> None:
        did = str(doc_id)
        txt = str(text)
        with self._lock:
            existing_idx = self._id_to_idx.get(did)
            if existing_idx is not None:
                if self._records[existing_idx][1] == txt:
                    return
                self._records[existing_idx] = (did, txt)
            else:
                self._id_to_idx[did] = len(self._records)
                self._records.append((did, txt))
            self._invalidate_locked()

    def remove_ids(self, doc_ids: Iterable[str]) -> int:
        targets = {str(d) for d in doc_ids}
        if not targets:
            return 0
        with self._lock:
            before = len(self._records)
            if before == 0:
                return 0
            kept = [(did, txt) for did, txt in self._records if did not in targets]
            removed = before - len(kept)
            if removed > 0:
                self._records = kept
                self._id_to_idx = {did: idx for idx, (did, _txt) in enumerate(kept)}
                self._invalidate_locked()
            return removed

    def prune_missing(self, valid_ep_ids: set[int]) -> int:
        with self._lock:
            if not self._records:
                return 0
            to_remove: set[str] = set()
            for did, _txt in self._records:
                if did.startswith("ep:"):
                    suffix = did[3:]
                    if suffix.isdigit() and int(suffix) not in valid_ep_ids:
                        to_remove.add(did)
            return self.remove_ids(to_remove) if to_remove else 0

    def _ensure_built(self) -> None:
        if self._index_built:
            return
        if self._embedder is not None:
            self._vectors = [self._embedder(txt) for _doc_id, txt in self._records]
            self._index_built = True
            return
        n_docs = len(self._records)
        df: dict[str, int] = {}
        for _doc_id, txt in self._records:
            for term in set(_extract_terms(txt)):
                df[term] = df.get(term, 0) + 1
        self._idf = {
            term: math.log((n_docs + 1.0) / (count + 1.0)) + 1.0
            for term, count in df.items()
        }
        self._default_idf = math.log((n_docs + 1.0) / 1.0) + 1.0
        self._vectors = [
            _text_vec(txt, idf=self._idf, default_idf=self._default_idf)
            for _doc_id, txt in self._records
        ]
        self._index_built = True

    def query(self, text: str, *, top_k: int = 4) -> list[tuple[str, str, float]]:
        with self._lock:
            if not self._records:
                return []
            self._ensure_built()
            q_vec = (
                self._embedder(text)
                if self._embedder is not None
                else _text_vec(text, idf=self._idf, default_idf=self._default_idf)
            )
            scored: list[tuple[str, str, float]] = []
            for (doc_id, doc_txt), d_vec in zip(self._records, self._vectors, strict=True):
                if isinstance(q_vec, dict) and isinstance(d_vec, dict):
                    sim = sum(v * d_vec.get(k, 0.0) for k, v in q_vec.items())
                elif isinstance(q_vec, list) and isinstance(d_vec, list) and len(q_vec) == len(d_vec) and q_vec:
                    dot = sum(a * b for a, b in zip(q_vec, d_vec, strict=True))
                    nq = math.sqrt(sum(a * a for a in q_vec))
                    nd = math.sqrt(sum(b * b for b in d_vec))
                    sim = dot / (nq * nd) if nq > 0 and nd > 0 else 0.0
                else:
                    sim = 0.0
                if sim > 0.0:
                    scored.append((doc_id, doc_txt, round(float(sim), 4)))
            scored.sort(key=lambda row: -row[2])
            return scored[: max(1, int(top_k))]


class MemoryCache:
    """Thread-safe LRU + TTL cache tracking memory cache hit-rate KPIs."""

    def __init__(self, *, capacity: int = 256, ttl_seconds: float = 300.0) -> None:
        self._capacity = max(8, int(capacity))
        self._ttl = max(1.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                get_kernel_metrics().record_memory_cache(hit=False)
                return None
            exp, value = entry
            if exp < now:
                del self._data[key]
                get_kernel_metrics().record_memory_cache(hit=False)
                return None
            self._data.move_to_end(key)
            get_kernel_metrics().record_memory_cache(hit=True)
            return value

    def set(self, key: str, value: Any, *, ttl_seconds: float | None = None) -> None:
        ttl = self._ttl if ttl_seconds is None else max(0.5, float(ttl_seconds))
        exp = time.monotonic() + ttl
        with self._lock:
            self._data[key] = (exp, value)
            self._data.move_to_end(key)
            while len(self._data) > self._capacity:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class PromptContextBuilder:
    """Selects highest-relevance items across Working, Episodic & Semantic memory within max_chars."""

    def __init__(self, memory: HierarchicalMemory) -> None:
        self._memory = memory

    def build(self, query: str, *, max_chars: int = 1800) -> str:
        budget = int(max_chars)
        if budget <= 0:
            return ""

        q_str = str(query or "").strip()
        has_terms = bool(_extract_terms(q_str))

        candidates: list[tuple[str, float, str, str]] = []
        # Tuple: (tier, score, line, dedup_key)

        wk_items = self._memory.working.attend(q_str, limit=8)
        for item, weight in wk_items:
            if has_terms and weight <= 0.05:
                continue
            snippet = item.content.replace("\n", " ").strip()[:200]
            line = f"- [wk:{item.topic}] {snippet}"
            dedup = f"{item.topic}:{snippet.casefold()}"
            candidates.append(("working", weight, line, dedup))

        ep_raw = self._memory.episodic.search(q_str, limit=12)
        if ep_raw:
            n_ep = len(ep_raw)
            ep_scored: list[tuple[dict[str, Any], float, float]] = []
            for rank, ep in enumerate(ep_raw):
                recency = (n_ep - rank) / n_ep
                haystack = f"{ep['topic']} {ep['content']} {' '.join(ep.get('tags', ()))}"
                rel = _lexical_relevance(q_str, haystack) if has_terms else 0.0
                if has_terms and rel <= 0.0:
                    continue
                score = (0.75 * rel + 0.25 * recency) if has_terms else (0.10 * recency)
                ep_scored.append((ep, score, rel))
            ep_scored.sort(key=lambda row: (-row[1], -row[2]))
            for ep, score, _rel in ep_scored[:6]:
                snippet = str(ep["content"]).replace("\n", " ").strip()[:200]
                line = f"- [ep:{ep['id']}] ({ep['topic']}) {snippet}"
                dedup = f"ep:{ep['id']}"
                candidates.append(("episodic", score, line, dedup))

        sem_hits = self._memory.semantic.query(q_str, top_k=6) if self._memory.semantic._records else []
        for doc_id, txt, sim in sem_hits:
            snippet = txt.replace("\n", " ").strip()[:200]
            line = f"- [sem:{doc_id}] [{sim:.2f}] {snippet}"
            dedup = doc_id if doc_id.startswith("ep:") else f"sem:{doc_id}"
            candidates.append(("semantic", float(sim), line, dedup))

        if not candidates:
            return ""

        # Sort greedily by relevance score descending, preferring distinct underlying items first
        candidates.sort(key=lambda row: -row[1])
        ordered: list[tuple[str, float, str]] = []
        deferred: list[tuple[str, float, str]] = []
        seen_keys: set[str] = set()
        for tier, score, line, dedup in candidates:
            if dedup not in seen_keys:
                seen_keys.add(dedup)
                ordered.append((tier, score, line))
            else:
                deferred.append((tier, score, line))
        ordered.extend(deferred)

        headers = {
            "working": "[Working Memory]",
            "episodic": "[Episodic Recall]",
            "semantic": "[Semantic Recall]",
        }
        use_headers = budget >= 80
        buckets: dict[str, list[str]] = {"working": [], "episodic": [], "semantic": []}

        def _render(current_buckets: dict[str, list[str]]) -> str:
            parts: list[str] = []
            for tier in ("working", "episodic", "semantic"):
                rows = current_buckets[tier]
                if not rows:
                    continue
                if use_headers:
                    parts.append(headers[tier])
                parts.extend(rows)
            return "\n".join(parts)

        for tier, _score, line in ordered:
            buckets[tier].append(line)
            rendered = _render(buckets)
            if len(rendered) > budget:
                buckets[tier].pop()
                # If nothing has been accepted yet, fit a truncated version of this top item
                if not any(buckets.values()):
                    prefix = f"{headers[tier]}\n" if use_headers else ""
                    avail = budget - len(prefix)
                    if avail > 0:
                        if avail <= 3:
                            buckets[tier].append(line[:avail])
                        elif len(line) > avail:
                            buckets[tier].append(line[: avail - 3] + "...")
                        else:
                            buckets[tier].append(line)
                break

        out = _render(buckets)
        if len(out) > budget:
            out = out[:budget] if budget <= 3 else out[: budget - 3] + "..."
        return out


class HierarchicalMemory:
    """Facade combining Working, Episodic, lazy Semantic memory, Cache, and selective Prompt Builder."""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        working_size: int = 24,
        cache_ttl_s: float = 300.0,
        retention_days: float = 30.0,
        max_episodic_rows: int = 10_000,
        consolidation_interval: int = 100,
    ) -> None:
        self.working = WorkingMemory(maxlen=working_size)
        self.episodic = EpisodicMemory(
            db_path=db_path,
            retention_days=retention_days,
            max_rows=max_episodic_rows,
        )
        self.semantic = SemanticMemory()
        self.cache = MemoryCache(ttl_seconds=cache_ttl_s)
        self._consolidation_interval = max(1, int(consolidation_interval))
        self._persisted_since_consolidation = 0
        raw_cursor = self.episodic.get_meta("consolidated_up_to_id")
        self._consolidated_up_to_id = int(raw_cursor) if raw_cursor is not None else 0
        self._register_unconsolidated(limit=max_episodic_rows)

    def _register_unconsolidated(self, *, limit: int = 1000) -> int:
        """Lazily register unconsolidated SQLite episodes into SemanticMemory without building vectors."""
        rows = self.episodic.all_since(self._consolidated_up_to_id, limit=limit)
        for row in rows:
            self.semantic.add(f"ep:{row['id']}", f"[{row['topic']}] {row['content']}")
        return len(rows)

    def compact(self, *, retention_days: float | None = None, max_rows: int | None = None, now: float | None = None) -> int:
        deleted = self.episodic.compact(retention_days=retention_days, max_rows=max_rows, now=now)
        self.semantic.prune_missing(self.episodic.all_ids())
        if deleted > 0:
            self.cache.clear()
        return deleted

    def consolidate(self) -> int:
        """Index unconsolidated episodic rows into SemanticMemory, advance cursor, compact & prune."""
        consolidated = 0
        cursor = self._consolidated_up_to_id
        while True:
            rows = self.episodic.all_since(cursor, limit=500)
            if not rows:
                break
            for row in rows:
                self.semantic.add(f"ep:{row['id']}", f"[{row['topic']}] {row['content']}")
                cursor = max(cursor, int(row["id"]))
                consolidated += 1
        if cursor > self._consolidated_up_to_id:
            self._consolidated_up_to_id = cursor
            self.episodic.set_meta("consolidated_up_to_id", str(cursor))
        self._persisted_since_consolidation = 0
        self.compact()
        self.cache.clear()
        return consolidated

    def remember(
        self,
        topic: str,
        content: str,
        *,
        tags: tuple[str, ...] | list[str] = (),
        metadata: dict[str, Any] | None = None,
        persist: bool = True,
        index_semantic: bool = False,
    ) -> None:
        self.working.push(topic, content, tags=tags, metadata=metadata)
        if persist:
            ep_id = self.episodic.append(topic, content, tags=tags, metadata=metadata)
            if index_semantic:
                self.semantic.add(f"ep:{ep_id}", f"[{topic}] {content}")
            self._persisted_since_consolidation += 1
            if self._persisted_since_consolidation >= self._consolidation_interval:
                self.consolidate()
        elif index_semantic:
            self.semantic.add(f"wk:{topic}:{time.time()}", f"[{topic}] {content}")
        self.cache.clear()

    def build_prompt_context(self, query: str, *, max_chars: int = 1800) -> str:
        """Selectively assemble only relevant working, episodic & semantic fragments."""
        budget = int(max_chars)
        if budget <= 0:
            return ""
        cache_key = f"ctx:{str(query).strip().casefold()}:{budget}"
        cached = self.cache.get(cache_key)
        if isinstance(cached, str):
            return cached
        out = PromptContextBuilder(self).build(query, max_chars=budget)
        self.cache.set(cache_key, out)
        return out

    def close(self) -> None:
        self.episodic.close()
