"""Sparse neural-inspired intent router: honest similarity mode, online plasticity, circuit breaker, bandit & prefetch."""
from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import random
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from kernel.metrics import get_kernel_metrics
from kernel.registry import PluginManifest

if TYPE_CHECKING:
    from kernel.registry import NeuralPluginRegistry
    from kernel.scheduler import NeuralScheduler

_WORD_RE = re.compile(r"[a-zA-Z0-9àèéìòù]+")
_DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_DEFAULT_PER_TOOL_THRESHOLDS: dict[str, float] = {
    "calculator": 0.48,
    "check_vpn": 0.45,
    "multi_agent_coder": 0.45,
}
_MAX_STATE_BYTES = 262_144
_MAX_TOKEN_WEIGHT = 6.0
_MIN_DECAY_TOKEN_WEIGHT = 0.35


@dataclass(frozen=True)
class RouterWeights:
    keyword_match: float = 0.45
    embedding_similarity: float = 0.25
    recent_success_rate: float = 0.15
    context_affinity: float = 0.15
    recent_failure_penalty: float = 0.25


@dataclass(frozen=True)
class RoutedCandidate:
    name: str
    score: float
    breakdown: dict[str, float] = field(default_factory=dict)


@dataclass
class _OutcomeStats:
    successes: int = 0
    failures: int = 0
    fail_streak: int = 0
    circuit_open_until: float = 0.0
    latency_sum_ms: float = 0.0
    latency_count: int = 0

    @property
    def trials(self) -> int:
        return self.successes + self.failures

    @property
    def success_rate(self) -> float:
        # Bayesian neutral prior (0.5) before any outcome is recorded
        return (self.successes + 1.0) / (self.successes + self.failures + 2.0)

    @property
    def failure_penalty(self) -> float:
        if self.fail_streak <= 0:
            return 0.0
        return self.fail_streak / (self.fail_streak + 2.0)

    @property
    def avg_latency_ms(self) -> float:
        if self.latency_count <= 0:
            return 0.0
        return round(self.latency_sum_ms / self.latency_count, 3)


def _manifest_key(manifest: PluginManifest) -> str:
    key = getattr(manifest, "tool_key", "")
    return str(key) if key else manifest.name


def _manifest_text(manifest: PluginManifest) -> str:
    aliases = " ".join(str(a).replace("_", " ") for a in getattr(manifest, "aliases", ()) if a)
    return " ".join(
        part
        for part in (
            manifest.name.replace("_", " "),
            aliases,
            manifest.description,
            " ".join(manifest.capabilities),
            " ".join(manifest.triggers),
        )
        if part
    )


def _char_word_vector(text: str) -> dict[str, float]:
    """Lexical TF cosine vector (word + char 3-grams). Not a neural embedding."""
    clean = " ".join(_WORD_RE.findall(str(text or "").casefold()))
    if not clean:
        return {}
    vec: dict[str, float] = {}
    for word in clean.split():
        vec[f"w:{word}"] = vec.get(f"w:{word}", 0.0) + 1.5
        if len(word) >= 3:
            for i in range(len(word) - 2):
                gram = f"g:{word[i:i + 3]}"
                vec[gram] = vec.get(gram, 0.0) + 0.6
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm > 0:
        for k in vec:
            vec[k] /= norm
    return vec


def _cosine(a: dict[str, float] | list[float], b: dict[str, float] | list[float]) -> float:
    if isinstance(a, dict) and isinstance(b, dict):
        if not a or not b:
            return 0.0
        if len(a) > len(b):
            a, b = b, a
        return max(0.0, min(1.0, sum(v * b[k] for k, v in a.items() if k in b)))
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and a:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return max(0.0, min(1.0, dot / (na * nb))) if na > 0 and nb > 0 else 0.0
    return 0.0


class SparseNeuralRouter:
    """Scores manifests using Top-K sparse gating, online token reinforcement, bandit selection & prefetch."""

    def __init__(
        self,
        *,
        weights: RouterWeights | None = None,
        cache_capacity: int = 128,
        embedder: Callable[[str], list[float]] | None = None,
        embedding_model: str | None = None,
        enable_embeddings: bool | None = None,
        embedder_loader: Callable[[], Callable[[str], list[float]]] | None = None,
        circuit_breaker_threshold: int = 3,
        circuit_cooldown_s: float = 60.0,
        state_path: Path | None = None,
        save_every: int = 50,
        decay_half_life_days: float = 7.0,
        per_tool_thresholds: dict[str, float] | None = None,
        bandit_enabled: bool = False,
        epsilon: float = 0.1,
        bandit_strategy: Literal["epsilon_greedy", "ucb"] = "epsilon_greedy",
        rng: random.Random | None = None,
    ) -> None:
        self._weights = weights or RouterWeights()
        self._cache_capacity = max(8, int(cache_capacity))
        self._embedder = embedder
        self._explicit_custom_embedder = embedder is not None and embedding_model is None
        self._embedding_model = str(embedding_model).strip() if embedding_model else _DEFAULT_EMBEDDING_MODEL
        if enable_embeddings is None:
            self._enable_embeddings = os.environ.get("JARVIS_EMBEDDINGS", "0").strip() == "1"
        else:
            self._enable_embeddings = bool(enable_embeddings)
        self._embedder_loader = embedder_loader
        self._embedder_attempted = embedder is not None
        self._embedder_unavailable = False

        self._cb_threshold = max(1, int(circuit_breaker_threshold))
        self._cb_cooldown_s = max(0.05, float(circuit_cooldown_s))
        self._state_path = Path(state_path) if state_path is not None else None
        self._save_every = max(1, int(save_every))
        self._decay_half_life_days = max(0.5, float(decay_half_life_days))

        merged_thresholds = dict(_DEFAULT_PER_TOOL_THRESHOLDS)
        if per_tool_thresholds:
            for k, v in per_tool_thresholds.items():
                merged_thresholds[str(k)] = float(v)
        self._per_tool_thresholds = merged_thresholds

        self._bandit_enabled = bool(bandit_enabled)
        self._epsilon = max(0.0, min(1.0, float(epsilon)))
        self._bandit_strategy: Literal["epsilon_greedy", "ucb"] = (
            bandit_strategy if bandit_strategy in ("epsilon_greedy", "ucb") else "epsilon_greedy"
        )
        self._rng = rng if rng is not None else random.Random()

        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._manifests: list[PluginManifest] = []
        self._manifest_by_key: dict[str, PluginManifest] = {}
        self._doc_vecs: dict[str, dict[str, float] | list[float]] = {}
        self._aff_tokens: dict[str, frozenset[str]] = {}
        self._triggers_cf: dict[str, tuple[tuple[str, bool, bool, str], ...]] = {}
        self._name_variants: dict[str, tuple[str, ...]] = {}
        self._stats: dict[str, _OutcomeStats] = {}
        self._learned_tokens: dict[str, dict[str, float]] = {}
        self._cache: OrderedDict[tuple[Any, ...], list[RoutedCandidate]] = OrderedDict()
        self._bg_prefetch_tasks: set[asyncio.Task[Any]] = set()
        self._epoch = 0
        self._outcomes_since_save = 0
        self._last_decay_ts = time.time()
        if self._state_path is not None:
            self.load(self._state_path)

    @property
    def similarity_mode(self) -> str:
        """Report honestly whether embeddings or lexical TF cosine is in use."""
        if self._embedder is None:
            return "lexical_tfidf"
        if self._explicit_custom_embedder:
            return "embedding:custom"
        return f"embedding:{self._embedding_model}"

    def _build_precomputed(
        self,
        manifests: list[PluginManifest],
        embedder: Callable[[str], list[float]] | None,
    ) -> tuple[
        dict[str, PluginManifest],
        dict[str, dict[str, float] | list[float]],
        dict[str, frozenset[str]],
        dict[str, tuple[tuple[str, bool, bool, str], ...]],
        dict[str, tuple[str, ...]],
    ]:
        by_key: dict[str, PluginManifest] = {}
        doc_vecs: dict[str, dict[str, float] | list[float]] = {}
        aff_tokens: dict[str, frozenset[str]] = {}
        triggers_cf: dict[str, tuple[tuple[str, bool, bool, str], ...]] = {}
        name_variants: dict[str, tuple[str, ...]] = {}

        for mf in manifests:
            key = _manifest_key(mf)
            by_key[key] = mf
            text = _manifest_text(mf)
            doc_vecs[key] = embedder(text) if embedder is not None else _char_word_vector(text)

            aliases = tuple(str(a) for a in getattr(mf, "aliases", ()) if a)
            aff_set: set[str] = {
                *(c.casefold() for c in mf.capabilities if c),
                *(t.casefold() for t in mf.triggers if t),
                mf.name.casefold(),
                *(a.casefold() for a in aliases),
            }
            aff_tokens[key] = frozenset(aff_set)

            trigs: list[tuple[str, bool, bool, str]] = []
            for trig in mf.triggers:
                t = trig.strip().casefold()
                if t:
                    trigs.append((t, " " in t, len(t) >= 5, t[:5] if len(t) >= 6 else ""))
            triggers_cf[key] = tuple(trigs)

            variants: list[str] = [
                mf.name.casefold(),
                mf.name.replace("_", " ").casefold(),
            ]
            for a in aliases:
                variants.append(a.casefold())
                variants.append(a.replace("_", " ").casefold())
            name_variants[key] = tuple(dict.fromkeys(v for v in variants if v))

        return by_key, doc_vecs, aff_tokens, triggers_cf, name_variants

    def index(self, manifests: list[PluginManifest]) -> None:
        mf_list = list(manifests)
        with self._lock:
            embedder = self._embedder
        by_key, doc_vecs, aff_tokens, triggers_cf, name_variants = self._build_precomputed(mf_list, embedder)
        with self._lock:
            if self._embedder is not embedder:
                # Recompute if lazy embedder arrived concurrently during index()
                embedder = self._embedder
                by_key, doc_vecs, aff_tokens, triggers_cf, name_variants = self._build_precomputed(mf_list, embedder)
            self._manifests = mf_list
            self._manifest_by_key = by_key
            self._doc_vecs = doc_vecs
            self._aff_tokens = aff_tokens
            self._triggers_cf = triggers_cf
            self._name_variants = name_variants
            self._cache.clear()
            self._epoch += 1

    def is_circuit_open(self, plugin_name: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else float(now)
        with self._lock:
            st = self._stats.get(plugin_name)
            return bool(st is not None and st.circuit_open_until > t)

    def open_circuits(self, *, now: float | None = None) -> list[str]:
        t = time.monotonic() if now is None else float(now)
        with self._lock:
            return sorted(name for name, st in self._stats.items() if st.circuit_open_until > t)

    def _vector_for(self, manifest: PluginManifest) -> dict[str, float] | list[float]:
        key = _manifest_key(manifest)
        vec = self._doc_vecs.get(key)
        if vec is not None:
            return vec
        text = _manifest_text(manifest)
        vec = self._embedder(text) if self._embedder is not None else _char_word_vector(text)
        self._doc_vecs[key] = vec
        return vec

    @staticmethod
    def _keyword_score(
        text_cf: str,
        query_tokens: set[str],
        manifest: PluginManifest,
        *,
        pre_triggers: tuple[tuple[str, bool, bool, str], ...] | None = None,
        pre_variants: tuple[str, ...] | None = None,
        long_tokens: tuple[str, ...] | None = None,
        stem5_tokens: frozenset[str] | None = None,
    ) -> float:
        if not text_cf:
            return 0.0
        best = 0.0
        if pre_variants is not None:
            for v in pre_variants:
                if v in text_cf:
                    best = 0.95
                    break
        elif manifest.name.casefold() in text_cf or manifest.name.replace("_", " ").casefold() in text_cf:
            best = 0.95

        exact_hits = 0.0
        stem_hits = 0.0
        if pre_triggers is not None:
            l_toks = long_tokens if long_tokens is not None else tuple(tok for tok in query_tokens if len(tok) >= 5)
            s5_toks = (
                stem5_tokens
                if stem5_tokens is not None
                else frozenset(tok[:5] for tok in query_tokens if len(tok) >= 6)
            )
            for t, has_space, is_len5, stem5 in pre_triggers:
                if has_space and t in text_cf:
                    if best < 0.9:
                        best = 0.9
                    exact_hits += 2.0
                elif t in query_tokens or (is_len5 and any(tok.startswith(t) for tok in l_toks)):
                    exact_hits += 1.0
                elif stem5 and stem5 in s5_toks:
                    stem_hits += 1.0
        else:
            for trig in manifest.triggers:
                t = trig.strip().casefold()
                if not t:
                    continue
                if " " in t and t in text_cf:
                    best = max(best, 0.9)
                    exact_hits += 2.0
                elif t in query_tokens or (len(t) >= 5 and any(tok.startswith(t) for tok in query_tokens)):
                    exact_hits += 1.0
                elif len(t) >= 6 and any(len(tok) >= 6 and tok[:5] == t[:5] for tok in query_tokens):
                    stem_hits += 1.0
        if exact_hits > 0:
            best = max(best, min(1.0, 0.55 + 0.2 * exact_hits))
        elif stem_hits > 0:
            best = max(best, min(0.7, 0.35 + 0.12 * stem_hits))
        return best

    @staticmethod
    def _learned_boost_from_map(weights: dict[str, float] | None, query_tokens: set[str]) -> float:
        if not query_tokens or not weights:
            return 0.0
        total = sum(weights.get(tok, 0.0) for tok in query_tokens)
        if total <= 0.0:
            return 0.0
        # Saturating curve reaching ~0.49 after ~10-20 successful reinforcements of a query
        return min(0.50, 0.50 * (1.0 - math.exp(-total / 4.5)))

    def _learned_boost(self, plugin_name: str, query_tokens: set[str]) -> float:
        return self._learned_boost_from_map(self._learned_tokens.get(plugin_name), query_tokens)

    @staticmethod
    def _affinity_score(
        tags_cf: set[str],
        manifest: PluginManifest,
        *,
        pre_aff_tokens: frozenset[str] | None = None,
    ) -> float:
        if not tags_cf:
            return 0.0
        if pre_aff_tokens is None:
            manifest_tokens: set[str] | frozenset[str] = {
                *(c.casefold() for c in manifest.capabilities if c),
                *(t.casefold() for t in manifest.triggers if t),
                manifest.name.casefold(),
            }
        else:
            manifest_tokens = pre_aff_tokens
        overlap = sum(
            1
            for tag in tags_cf
            if tag in manifest_tokens or any(tag in tok or tok in tag for tok in manifest_tokens)
        )
        return min(1.0, overlap / max(1, len(tags_cf)))

    def _try_load_lazy_embedder(self) -> Callable[[str], list[float]] | None:
        with self._lock:
            if self._embedder is not None:
                return self._embedder
            if self._embedder_unavailable or self._embedder_attempted or not self._enable_embeddings:
                return None
            self._embedder_attempted = True
            loader = self._embedder_loader
            model_name = self._embedding_model

        loaded: Callable[[str], list[float]] | None = None
        try:
            if loader is not None:
                candidate = loader()
                if callable(candidate):
                    loaded = candidate
                else:
                    raise TypeError("embedder_loader() did not return a callable")
            else:
                from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

                model = SentenceTransformer(model_name)

                def _st_embed(txt: str) -> list[float]:
                    vec = model.encode(txt, normalize_embeddings=True)
                    return vec.tolist() if hasattr(vec, "tolist") else [float(x) for x in vec]

                loaded = _st_embed
        except Exception:
            with self._lock:
                self._embedder_unavailable = True
            return None

        with self._lock:
            manifests = list(self._manifests)
        _, doc_vecs, aff_tokens, triggers_cf, name_variants = self._build_precomputed(manifests, loaded)

        with self._lock:
            self._embedder = loaded
            self._explicit_custom_embedder = False
            self._doc_vecs = doc_vecs
            self._aff_tokens = aff_tokens
            self._triggers_cf = triggers_cf
            self._name_variants = name_variants
            self._cache.clear()
            self._epoch += 1
        return loaded

    def _score_manifests(
        self,
        clean_text: str,
        *,
        tags_cf: set[str],
        threshold: float,
        now: float,
        manifests: list[PluginManifest],
        doc_vecs: dict[str, dict[str, float] | list[float]],
        aff_tokens: dict[str, frozenset[str]],
        triggers_cf: dict[str, tuple[tuple[str, bool, bool, str], ...]],
        name_variants: dict[str, tuple[str, ...]],
        stats_snap: dict[str, tuple[float, float, float, int]],
        learned_snap: dict[str, dict[str, float]],
        per_tool_thresh: dict[str, float],
        embedder: Callable[[str], list[float]] | None,
    ) -> tuple[list[RoutedCandidate], float]:
        text_cf = clean_text.casefold()
        query_tokens = set(_WORD_RE.findall(text_cf))
        long_tokens = tuple(tok for tok in query_tokens if len(tok) >= 5)
        stem5_tokens = frozenset(tok[:5] for tok in query_tokens if len(tok) >= 6)
        q_vec = embedder(clean_text) if embedder is not None else _char_word_vector(clean_text)
        w = self._weights
        sim_key = "semantic_embedding" if embedder is not None else "lexical_similarity"
        candidates: list[RoutedCandidate] = []
        max_raw_score = 0.0
        base_threshold = float(threshold)
        has_learned = bool(learned_snap)
        has_tags = bool(tags_cf)

        for mf in manifests:
            key = _manifest_key(mf)
            st_tuple = stats_snap.get(key)
            if st_tuple is not None:
                sr, fp, open_until, _trials = st_tuple
                if open_until > now:
                    continue
            else:
                sr, fp = 0.5, 0.0

            doc_vec = doc_vecs.get(key)
            if doc_vec is None:
                m_text = _manifest_text(mf)
                doc_vec = embedder(m_text) if embedder is not None else _char_word_vector(m_text)

            learned = self._learned_boost_from_map(learned_snap.get(key), query_tokens) if has_learned else 0.0
            kw = self._keyword_score(
                text_cf,
                query_tokens,
                mf,
                pre_triggers=triggers_cf.get(key),
                pre_variants=name_variants.get(key),
                long_tokens=long_tokens,
                stem5_tokens=stem5_tokens,
            )
            sim = _cosine(q_vec, doc_vec)
            aff = self._affinity_score(tags_cf, mf, pre_aff_tokens=aff_tokens.get(key)) if has_tags else 0.0
            score = (
                w.keyword_match * kw
                + w.embedding_similarity * sim
                + w.recent_success_rate * sr
                + w.context_affinity * aff
                + learned
                - w.recent_failure_penalty * fp
            )
            if score > max_raw_score:
                max_raw_score = score

            if base_threshold > 0.0:
                tool_min = per_tool_thresh.get(key, per_tool_thresh.get(mf.name, 0.0))
                mf_min = getattr(mf, "min_threshold", None) or 0.0
                eff_threshold = max(base_threshold, float(tool_min), float(mf_min))
            else:
                eff_threshold = 0.0

            if score > eff_threshold:
                candidates.append(
                    RoutedCandidate(
                        name=key,
                        score=round(score, 4),
                        breakdown={
                            "keyword": round(kw, 3),
                            sim_key: round(sim, 3),
                            "success_rate": round(sr, 3),
                            "affinity": round(aff, 3),
                            "online_boost": round(learned, 3),
                            "failure_penalty": round(fp, 3),
                        },
                    )
                )

        candidates.sort(key=lambda c: (-c.score, c.name))
        return candidates, max_raw_score

    def _apply_bandit(
        self,
        candidates: list[RoutedCandidate],
        *,
        k_lim: int,
        stats_snap: dict[str, tuple[float, float, float, int]],
    ) -> tuple[list[RoutedCandidate], bool]:
        if not candidates:
            return [], False
        if len(candidates) == 1:
            return candidates[:k_lim], False

        trials_map = {
            c.name: stats_snap[c.name][3] if c.name in stats_snap else 0
            for c in candidates
        }
        total_trials = sum(trials_map.values())

        if self._bandit_strategy == "ucb":
            unexplored = [c for c in candidates if trials_map[c.name] == 0]
            if unexplored:
                chosen = unexplored[0]
                explored = chosen.name != candidates[0].name
                if explored:
                    reordered = [chosen, *(c for c in candidates if c.name != chosen.name)]
                    return reordered[:k_lim], True
                return candidates[:k_lim], False

            def _ucb_score(cand: RoutedCandidate) -> tuple[float, float]:
                t = trials_map[cand.name]
                bonus = 0.35 * math.sqrt(math.log(total_trials + 1.0) / (t + 1.0))
                return (cand.score + bonus, cand.score)

            chosen = max(candidates, key=_ucb_score)
            explored = chosen.name != candidates[0].name
            if explored:
                reordered = [chosen, *(c for c in candidates if c.name != chosen.name)]
                return reordered[:k_lim], True
            return candidates[:k_lim], False

        # epsilon_greedy
        if self._rng.random() < self._epsilon:
            non_top = [c for c in candidates if c.name != candidates[0].name]
            unexplored = [c for c in non_top if trials_map[c.name] == 0]
            if unexplored:
                chosen = unexplored[0]
            else:
                uncertain = [
                    c
                    for c in non_top
                    if trials_map[c.name] < 5
                    or (c.name in stats_snap and 0.25 <= stats_snap[c.name][0] <= 0.75)
                ]
                chosen = self._rng.choice(uncertain if uncertain else non_top)
            reordered = [chosen, *(c for c in candidates if c.name != chosen.name)]
            return reordered[:k_lim], True

        return candidates[:k_lim], False

    def route(
        self,
        text: str,
        *,
        context_tags: set[str] | None = None,
        top_k: int = 3,
        threshold: float = 0.35,
        explore: bool | None = None,
    ) -> list[RoutedCandidate]:
        clean_text = str(text or "").strip()
        if not clean_text:
            return []
        tags = frozenset(str(t).casefold() for t in (context_tags or ()) if str(t).strip())
        tags_cf = set(tags)
        k_lim = max(1, int(top_k))
        use_bandit = self._bandit_enabled if explore is None else bool(explore)
        metrics = get_kernel_metrics()
        now = time.monotonic()

        with self._lock:
            any_open = any(st.circuit_open_until > now for st in self._stats.values())
            cache_key = (clean_text.casefold(), tags, k_lim, float(threshold), self._epoch, any_open)
            if not use_bandit:
                cached = self._cache.get(cache_key)
                if cached is not None:
                    self._cache.move_to_end(cache_key)
                    metrics.record_router_cache(hit=True)
                    return list(cached)
            metrics.record_router_cache(hit=False)
            manifests = self._manifests
            doc_vecs = self._doc_vecs
            aff_tokens = self._aff_tokens
            triggers_cf = self._triggers_cf
            name_variants = self._name_variants
            stats_snap = {
                k: (st.success_rate, st.failure_penalty, st.circuit_open_until, st.trials)
                for k, st in self._stats.items()
            }
            learned_snap = {k: dict(v) for k, v in self._learned_tokens.items()}
            per_tool_thresh = dict(self._per_tool_thresholds)
            embedder = self._embedder
            should_consider_lazy = (
                embedder is None
                and self._enable_embeddings
                and not self._embedder_unavailable
                and not self._embedder_attempted
            )

        candidates, max_raw_score = self._score_manifests(
            clean_text,
            tags_cf=tags_cf,
            threshold=threshold,
            now=now,
            manifests=manifests,
            doc_vecs=doc_vecs,
            aff_tokens=aff_tokens,
            triggers_cf=triggers_cf,
            name_variants=name_variants,
            stats_snap=stats_snap,
            learned_snap=learned_snap,
            per_tool_thresh=per_tool_thresh,
            embedder=embedder,
        )

        # Lazy embedder hook on first ambiguous query in [0.20, threshold + 0.08]
        if should_consider_lazy and 0.20 <= max_raw_score <= (float(threshold) + 0.08):
            loaded_embedder = self._try_load_lazy_embedder()
            if loaded_embedder is not None:
                with self._lock:
                    manifests = self._manifests
                    doc_vecs = self._doc_vecs
                    aff_tokens = self._aff_tokens
                    triggers_cf = self._triggers_cf
                    name_variants = self._name_variants
                    cache_key = (clean_text.casefold(), tags, k_lim, float(threshold), self._epoch, any_open)
                candidates, _ = self._score_manifests(
                    clean_text,
                    tags_cf=tags_cf,
                    threshold=threshold,
                    now=now,
                    manifests=manifests,
                    doc_vecs=doc_vecs,
                    aff_tokens=aff_tokens,
                    triggers_cf=triggers_cf,
                    name_variants=name_variants,
                    stats_snap=stats_snap,
                    learned_snap=learned_snap,
                    per_tool_thresh=per_tool_thresh,
                    embedder=loaded_embedder,
                )

        if use_bandit:
            if not candidates:
                return []
            selected, explored = self._apply_bandit(candidates, k_lim=k_lim, stats_snap=stats_snap)
            metrics.record_bandit_decision(explored=explored)
            return selected

        selected = candidates[:k_lim]
        with self._lock:
            self._cache[cache_key] = list(selected)
            while len(self._cache) > self._cache_capacity:
                self._cache.popitem(last=False)
        return selected

    def select_tool(
        self,
        query: str,
        *,
        eligible_tools: list[str] | None = None,
        context_tags: set[str] | None = None,
        threshold: float = 0.35,
        explore: bool | None = None,
    ) -> RoutedCandidate | None:
        """Select a single tool using greedy or bandit exploration over routed or explicit eligible tools."""
        if eligible_tools is None:
            hits = self.route(
                query,
                context_tags=context_tags,
                top_k=1,
                threshold=threshold,
                explore=explore,
            )
            return hits[0] if hits else None

        eligible_set = {str(t) for t in eligible_tools if str(t).strip()}
        if not eligible_set:
            return None
        clean_text = str(query or "").strip()
        if not clean_text:
            return None

        tags_cf = {str(t).casefold() for t in (context_tags or ()) if str(t).strip()}
        use_bandit = self._bandit_enabled if explore is None else bool(explore)
        now = time.monotonic()

        with self._lock:
            manifests = [mf for mf in self._manifests if _manifest_key(mf) in eligible_set or mf.name in eligible_set]
            doc_vecs = dict(self._doc_vecs)
            aff_tokens = dict(self._aff_tokens)
            triggers_cf = dict(self._triggers_cf)
            name_variants = dict(self._name_variants)
            stats_snap = {
                k: (st.success_rate, st.failure_penalty, st.circuit_open_until, st.trials)
                for k, st in self._stats.items()
            }
            learned_snap = {k: dict(v) for k, v in self._learned_tokens.items()}
            per_tool_thresh = dict(self._per_tool_thresholds)
            embedder = self._embedder

        candidates, _ = self._score_manifests(
            clean_text,
            tags_cf=tags_cf,
            threshold=0.0,
            now=now,
            manifests=manifests,
            doc_vecs=doc_vecs,
            aff_tokens=aff_tokens,
            triggers_cf=triggers_cf,
            name_variants=name_variants,
            stats_snap=stats_snap,
            learned_snap=learned_snap,
            per_tool_thresh=per_tool_thresh,
            embedder=embedder,
        )
        if not candidates:
            return None

        if use_bandit:
            selected, explored = self._apply_bandit(candidates, k_lim=1, stats_snap=stats_snap)
            get_kernel_metrics().record_bandit_decision(explored=explored)
            return selected[0] if selected else None
        return candidates[0]

    def record_outcome(
        self,
        plugin_name: str,
        *,
        success: bool,
        query: str = "",
        latency_ms: float | None = None,
        latency: float | None = None,
    ) -> None:
        now = time.monotonic()
        tokens = [t.casefold() for t in _WORD_RE.findall(str(query or ""))]
        lat_raw = latency_ms if latency_ms is not None else latency
        lat_val = max(0.0, float(lat_raw)) if lat_raw is not None else None
        should_save = False

        with self._lock:
            st = self._stats.setdefault(plugin_name, _OutcomeStats())
            if lat_val is not None:
                st.latency_sum_ms += lat_val
                st.latency_count += 1
            if success:
                st.successes += 1
                st.fail_streak = 0
                st.circuit_open_until = 0.0
                if tokens:
                    tok_map = self._learned_tokens.setdefault(plugin_name, {})
                    for tok in tokens:
                        tok_map[tok] = min(_MAX_TOKEN_WEIGHT, tok_map.get(tok, 0.0) + 0.6)
                    while len(tok_map) > 64:
                        oldest_key = next(iter(tok_map))
                        tok_map.pop(oldest_key, None)
            else:
                st.failures += 1
                st.fail_streak += 1
                if st.fail_streak >= self._cb_threshold:
                    st.circuit_open_until = now + self._cb_cooldown_s
                if tokens and plugin_name in self._learned_tokens:
                    tok_map = self._learned_tokens[plugin_name]
                    for tok in tokens:
                        if tok in tok_map:
                            tok_map[tok] = max(0.0, tok_map[tok] - 0.8)
            self._cache.clear()
            self._epoch += 1
            self._outcomes_since_save += 1
            if self._state_path is not None and self._outcomes_since_save >= self._save_every:
                self._outcomes_since_save = 0
                should_save = True

        get_kernel_metrics().record_tool_outcome(plugin_name, success=success, latency_ms=lat_val)
        if should_save:
            self.save()

    def apply_decay(
        self,
        *,
        elapsed_days: float | None = None,
        half_life_days: float | None = None,
        now: float | None = None,
    ) -> None:
        """Apply exponential decay to learned outcomes/tokens so stale patterns fade naturally."""
        current_ts = time.time() if now is None else float(now)
        hl = self._decay_half_life_days if half_life_days is None else max(0.5, float(half_life_days))
        with self._lock:
            days = (
                max(0.0, (current_ts - self._last_decay_ts) / 86400.0)
                if elapsed_days is None
                else max(0.0, float(elapsed_days))
            )
            if days <= 0.0:
                return
            factor = 0.5 ** (days / hl)
            for st in self._stats.values():
                st.successes = round(st.successes * factor)
                st.failures = round(st.failures * factor)
                if days >= 1.0:
                    st.fail_streak = 0
            for pname in list(self._learned_tokens.keys()):
                tok_map = self._learned_tokens[pname]
                for tok in list(tok_map.keys()):
                    val = tok_map[tok] * factor
                    if val < _MIN_DECAY_TOKEN_WEIGHT:
                        del tok_map[tok]
                    else:
                        tok_map[tok] = round(val, 4)
                if not tok_map:
                    del self._learned_tokens[pname]
            self._last_decay_ts = current_ts
            self._cache.clear()
            self._epoch += 1

    def decay(
        self,
        *,
        halflife_days: float = 7.0,
        elapsed_days: float | None = None,
        now: float | None = None,
    ) -> None:
        """Alias for apply_decay(half_life_days=halflife_days)."""
        self.apply_decay(elapsed_days=elapsed_days, half_life_days=halflife_days, now=now)

    @staticmethod
    def _prune_payload_to_budget(payload: dict[str, Any], max_bytes: int = _MAX_STATE_BYTES) -> str:
        raw = json.dumps(payload, ensure_ascii=False)
        if len(raw.encode("utf-8")) <= max_bytes:
            return raw

        learned: dict[str, dict[str, float]] = payload["learned_tokens"]
        flat_tokens = sorted(
            (weight, pname, tok)
            for pname, toks in learned.items()
            for tok, weight in toks.items()
        )
        drop_idx = 0
        while len(raw.encode("utf-8")) > max_bytes and drop_idx < len(flat_tokens):
            remaining = len(flat_tokens) - drop_idx
            step = max(16, remaining // 4)
            end_idx = min(len(flat_tokens), drop_idx + step)
            for _, pname, tok in flat_tokens[drop_idx:end_idx]:
                tmap = learned.get(pname)
                if tmap is not None:
                    tmap.pop(tok, None)
                    if not tmap:
                        learned.pop(pname, None)
            drop_idx = end_idx
            raw = json.dumps(payload, ensure_ascii=False)

        if len(raw.encode("utf-8")) > max_bytes:
            stats: dict[str, dict[str, Any]] = payload["stats"]
            ranked_stats = sorted(
                stats.keys(),
                key=lambda k: int(stats[k].get("successes", 0)) + int(stats[k].get("failures", 0)),
            )
            s_idx = 0
            while len(raw.encode("utf-8")) > max_bytes and s_idx < len(ranked_stats):
                remaining = len(ranked_stats) - s_idx
                step = max(8, remaining // 4)
                end_idx = min(len(ranked_stats), s_idx + step)
                for k in ranked_stats[s_idx:end_idx]:
                    stats.pop(k, None)
                s_idx = end_idx
                raw = json.dumps(payload, ensure_ascii=False)

        return raw

    def save(self, path: Path | None = None) -> bool:
        target = Path(path) if path is not None else self._state_path
        if target is None:
            return False
        with self._lock:
            payload: dict[str, Any] = {
                "version": 2,
                "updated_at": time.time(),
                "last_decay_ts": self._last_decay_ts,
                "epoch": self._epoch,
                "stats": {
                    name: {
                        "successes": st.successes,
                        "failures": st.failures,
                        "success_rate": round(st.success_rate, 6),
                        "avg_latency_ms": st.avg_latency_ms,
                    }
                    for name, st in self._stats.items()
                },
                "learned_tokens": {name: dict(toks) for name, toks in self._learned_tokens.items()},
            }
        raw_text = self._prune_payload_to_budget(payload, _MAX_STATE_BYTES)
        with self._save_lock:
            tmp = target.parent / f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(raw_text, encoding="utf-8")
                os.replace(tmp, target)
                return True
            except OSError:
                return False
            finally:
                if tmp.exists():
                    with contextlib.suppress(OSError):
                        tmp.unlink()

    def load(self, path: Path | None = None, *, now: float | None = None) -> bool:
        target = Path(path) if path is not None else self._state_path
        if target is None or not target.exists():
            return False
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        version = data.get("version", 1)
        if version not in (1, 2):
            return False
        with self._lock:
            self._stats.clear()
            raw_stats = data.get("stats") or {}
            if isinstance(raw_stats, dict):
                for name, row in raw_stats.items():
                    if isinstance(row, dict):
                        avg_lat = float(row.get("avg_latency_ms") or 0.0)
                        self._stats[str(name)] = _OutcomeStats(
                            successes=max(0, int(row.get("successes", 0))),
                            failures=max(0, int(row.get("failures", 0))),
                            latency_sum_ms=max(0.0, avg_lat) if avg_lat > 0.0 else 0.0,
                            latency_count=1 if avg_lat > 0.0 else 0,
                        )
            self._learned_tokens.clear()
            raw_toks = data.get("learned_tokens") or {}
            if isinstance(raw_toks, dict):
                for name, toks in raw_toks.items():
                    if isinstance(toks, dict):
                        self._learned_tokens[str(name)] = {
                            str(k): min(_MAX_TOKEN_WEIGHT, max(0.0, float(v)))
                            for k, v in toks.items()
                            if isinstance(v, (int, float))
                        }
            self._last_decay_ts = float(data.get("last_decay_ts") or data.get("updated_at") or time.time())
            self._cache.clear()
            self._epoch = max(self._epoch, int(data.get("epoch", 0) or 0)) + 1
        self.apply_decay(now=now)
        return True

    def prefetch_from_working(
        self,
        recent_texts: list[str],
        registry: NeuralPluginRegistry,
        *,
        top_k: int = 2,
        threshold: float = 0.5,
        min_import_cost_ms: float | None = 15.0,
        async_scheduler: NeuralScheduler | None = None,
    ) -> list[str]:
        """Predictively pre-load top-K expensive tools matching recent working-memory context."""
        combined = " ".join(str(t or "").strip() for t in recent_texts if str(t or "").strip())
        if not combined:
            return []
        candidates = self.route(combined, top_k=top_k, threshold=threshold)
        if not candidates:
            return []

        imported = getattr(registry, "imported_names", set())
        get_cost_fn = getattr(registry, "get_import_cost_ms", None)
        get_manifest_fn = getattr(registry, "get", None)
        metrics = get_kernel_metrics()
        prefetched: list[str] = []

        for cand in candidates:
            if cand.score <= threshold:
                continue
            if cand.name in imported:
                continue

            mf = get_manifest_fn(cand.name) if callable(get_manifest_fn) else self._manifest_by_key.get(cand.name)
            measured_cost = getattr(mf, "import_cost_ms", None) if mf is not None else None
            est_cost = get_cost_fn(cand.name) if callable(get_cost_fn) else measured_cost

            if min_import_cost_ms is not None:
                if threshold >= 0.5:
                    if est_cost is None or est_cost <= min_import_cost_ms:
                        continue
                else:
                    # Legacy/explicit low-threshold calls allow prefetching before runtime cost is measured
                    if measured_cost is not None and measured_cost <= min_import_cost_ms:
                        continue

            def _load_one(tool_name: str = cand.name) -> None:
                t0 = time.perf_counter()
                try:
                    registry.load_tool(tool_name, _prefetch=True)
                except TypeError:
                    registry.load_tool(tool_name)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                actual_cost = get_cost_fn(tool_name) if callable(get_cost_fn) else None
                metrics.record_prefetch(
                    tool_name,
                    cost_ms=actual_cost if actual_cost is not None else elapsed_ms,
                    hit=False,
                )

            if async_scheduler is not None:
                try:
                    loop = asyncio.get_running_loop()
                    task = loop.create_task(async_scheduler.run_blocking(_load_one))
                    self._bg_prefetch_tasks.add(task)
                    task.add_done_callback(self._bg_prefetch_tasks.discard)
                    prefetched.append(cand.name)
                except RuntimeError:
                    t = threading.Thread(target=_load_one, daemon=True, name=f"prefetch-{cand.name}")
                    t.start()
                    prefetched.append(cand.name)
                except Exception:
                    continue
            else:
                try:
                    _load_one()
                    prefetched.append(cand.name)
                except Exception:
                    continue

        return prefetched
