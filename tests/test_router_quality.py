"""Fase 0, 3 & 7 CI gates: unified routing quality, negative OOD precision, embeddings & bandit."""
from __future__ import annotations

import builtins
import random
import statistics
import time
from pathlib import Path

from core.action_loader import ActionRef, discover_actions, load_cached_action_tool_refs
from kernel import (
    NeuralPluginRegistry,
    PluginManifest,
    SparseNeuralRouter,
    get_kernel_metrics,
    reset_kernel_metrics,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGINS_DIR = REPO_ROOT / "plugins"
ACTIONS_DIR = REPO_ROOT / "actions"

POSITIVE_CASES: tuple[tuple[str, str, float], ...] = (
    ("che tempo fa domani", "weather_report", 0.40),
    ("che ore sono", "calendar_agenda", 0.35),
    ("quanto fa 25 per 4", "calculator", 0.35),
    ("ho fame", "calorie_counter", 0.35),
    ("fammi un riassunto di questo", "gestisci_testo", 0.35),
    ("come si scrive così", "gestisci_testo", 0.35),
)

NEGATIVE_OOD_QUERIES: tuple[str, ...] = (
    "aprila",
    "raccontami una barzelletta",
    "quanto ho speso ieri",
    "ciao come stai",
    "non so cosa fare",
    "dimmi una curiosità",
    "che senso ha la vita",
    "mi racconti qualcosa di divertente",
    "buonanotte a domani",
    "grazie mille per tutto",
)


def _load_real_unified_router() -> tuple[NeuralPluginRegistry, dict[str, PluginManifest], SparseNeuralRouter]:
    reg = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR)
    refs = reg.scan_unified()
    router = SparseNeuralRouter()
    router.index(list(refs.values()))
    return reg, refs, router


def test_fase0_unified_routing_latency_collision_and_action_ref(tmp_path: Path) -> None:
    """Fase 0: unified 152-tool routing, <= 3 ms uncached scoring, collision namespacing & ActionRef."""
    _reg, refs, router = _load_real_unified_router()
    assert len(refs) == 158

    weather = router.route("che tempo fa domani", top_k=3, threshold=0.35)
    assert weather and weather[0].name == "weather_report" and weather[0].score > 0.4

    clock = router.route("che ore sono", top_k=3, threshold=0.35)
    assert clock and clock[0].name == "calendar_agenda" and clock[0].score > 0.35

    # Uncached scoring latency across all 152 unified tools <= 3.0 ms
    queries = [q for q, _exp, _min in POSITIVE_CASES]
    latencies_ms: list[float] = []
    for idx, query in enumerate(queries):
        # Distinct context_tags guarantee uncached scoring on every iteration
        t0 = time.perf_counter()
        router.route(query, context_tags={f"probe_{idx}"}, top_k=3, threshold=0.35)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    median_ms = statistics.median(latencies_ms)
    assert median_ms <= 3.0, f"Uncached 152-tool routing too slow: {latencies_ms}"

    # Collision namespacing: plugin:<name> vs action:<name> and same-kind @stem
    plug_dir = tmp_path / "plugins"
    act_dir = tmp_path / "actions"
    plug_dir.mkdir()
    act_dir.mkdir()
    (plug_dir / "sync_tool_p.py").write_text(
        'PLUGIN = {"name": "sync_tool", "description": "Plugin sync calendario", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "p"\n',
        encoding="utf-8",
    )
    (act_dir / "sync_tool_a.py").write_text(
        'def run(parameters=None):\n    return "a"\n'
        'TOOL = {"name": "sync_tool", "description": "Action sync file", "parameters": {"type": "OBJECT", "properties": {}}, "handler": run}\n',
        encoding="utf-8",
    )
    (act_dir / "sync_tool_b.py").write_text(
        'def run(parameters=None):\n    return "b"\n'
        'TOOL = {"name": "sync_tool", "description": "Action sync cloud", "parameters": {"type": "OBJECT", "properties": {}}, "handler": run}\n',
        encoding="utf-8",
    )
    col_reg = NeuralPluginRegistry(plug_dir, actions_dir=act_dir, cache_path=tmp_path / "col_cache.json")
    col_refs = col_reg.scan_unified()
    assert "plugin:sync_tool" in col_refs
    assert "action:sync_tool" in col_refs
    assert "action:sync_tool@sync_tool_b" in col_refs

    col_router = SparseNeuralRouter()
    col_router.index(list(col_refs.values()))
    hits = col_router.route("sync calendario file cloud", top_k=5, threshold=0.0)
    hit_names = {h.name for h in hits}
    assert {"plugin:sync_tool", "action:sync_tool", "action:sync_tool@sync_tool_b"} <= hit_names

    # ActionRef + ActionRegistry.to_tool_refs() + load_cached_action_tool_refs()
    ref_obj = ActionRef(
        name="sample_action",
        description="Legge stato rete",
        file_path=str(act_dir / "sync_tool_a.py"),
        risk_class="read",
    ).to_tool_ref()
    assert ref_obj.kind == "action" and ref_obj.name == "sample_action"

    (act_dir / "ping_action.py").write_text(
        'def run(parameters=None):\n    return "pong"\n'
        'TOOL = {"name": "ping_action", "description": "Ping test action", "parameters": {"type": "OBJECT", "properties": {}}, "handler": run}\n',
        encoding="utf-8",
    )
    ar = discover_actions(act_dir, logger=lambda _m: None, cache_path=tmp_path / "act_cache.json")
    trefs = ar.to_tool_refs()
    assert "ping_action" in trefs and trefs["ping_action"].kind == "action"

    cached_refs = load_cached_action_tool_refs(act_dir, cache_path=tmp_path / "act_cache.json")
    assert "ping_action" in cached_refs
    assert "action:sync_tool" in cached_refs
    assert "action:sync_tool@sync_tool_b" in cached_refs


def test_fase3_similarity_modes_and_lazy_embedder_hook(monkeypatch) -> None:
    """Verify honest similarity_mode reporting, lazy embedder cache invalidation, and ImportError fallback."""
    manifests = [
        PluginManifest(
            name="weather_report",
            capabilities=("action.weather_report",),
            triggers=("meteo", "che tempo fa", "previsioni"),
            description="Previsioni meteo",
        ),
        PluginManifest(
            name="calculator",
            capabilities=("plugin.calculator",),
            triggers=("calcola", "quanto fa"),
            description="Calcoli matematici",
        ),
    ]

    # 1. Default lexical_tfidf
    r_lex = SparseNeuralRouter()
    assert r_lex.similarity_mode == "lexical_tfidf"

    # 2. Explicit custom embedder
    r_custom = SparseNeuralRouter(embedder=lambda txt: [float(len(txt)), 1.0])
    assert r_custom.similarity_mode == "embedding:custom"

    # 3. Lazy embedder hook triggered on ambiguous query, invalidates _doc_vecs/_cache and bumps _epoch
    loader_calls: list[int] = []

    def _mock_loader():
        loader_calls.append(1)

        def _embed(txt: str) -> list[float]:
            t = txt.casefold()
            if any(w in t for w in ("meteo", "tempo", "piove", "prevision")):
                return [1.0, 0.0]
            return [0.0, 1.0]

        return _embed

    r_lazy = SparseNeuralRouter(enable_embeddings=True, embedder_loader=_mock_loader)
    r_lazy.index(manifests)
    assert r_lazy.similarity_mode == "lexical_tfidf"
    assert loader_calls == []
    epoch_before = r_lazy._epoch

    # Prime lexical cache with an unambiguous query first (high score, outside lazy band)
    r_lazy.route("meteo previsioni che tempo fa", top_k=2, threshold=0.35)
    # Ambiguous query in [0.20, 0.43] (stem match "prevision" -> max_raw_score ~ 0.34) triggers lazy embedder
    hits = r_lazy.route("prevision", top_k=2, threshold=0.35)
    assert len(loader_calls) == 1
    assert r_lazy.similarity_mode == "embedding:sentence-transformers/all-MiniLM-L6-v2"
    assert r_lazy._epoch > epoch_before
    assert isinstance(r_lazy._doc_vecs["weather_report"], list)
    assert any(h.name == "weather_report" for h in hits)

    # 4. Missing sentence_transformers falls back silently to lexical_tfidf
    orig_import = builtins.__import__

    def _blocked_st_import(name, *args, **kwargs):
        if name == "sentence_transformers" or name.startswith("sentence_transformers."):
            raise ImportError("sentence_transformers not installed")
        return orig_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked_st_import)
    r_missing = SparseNeuralRouter(enable_embeddings=True)
    r_missing.index(manifests)
    _ = r_missing.route("tempo", top_k=2, threshold=0.35)
    assert r_missing.similarity_mode == "lexical_tfidf"


def test_fase3_positive_queries_and_10_negative_ood_gate() -> None:
    """All 6 positive queries > 0.35, 10 negative OOD queries FPR <= 10%, synthetic expense check & metrics."""
    reset_kernel_metrics()
    reg, refs, router = _load_real_unified_router()

    # Verify alias resolution for writing_assistant -> gestisci_testo
    wa_ref = reg.get("writing_assistant")
    assert wa_ref is not None and wa_ref.name == "gestisci_testo"

    pos_correct = 0
    for query, expected_tool, min_score in POSITIVE_CASES:
        hits = router.route(query, top_k=3, threshold=0.35)
        assert hits, f"Expected hit for {query!r}, got []"
        assert hits[0].name == expected_tool, (
            f"For {query!r}, expected {expected_tool!r}, got {[(h.name, h.score) for h in hits]}"
        )
        assert hits[0].score > min_score, (
            f"For {query!r}, expected score > {min_score}, got {hits[0].score}"
        )
        if hits[0].name == expected_tool:
            pos_correct += 1

    # 10 OOD negative queries at threshold=0.35 -> FPR <= 10%
    false_positives = 0
    for ood in NEGATIVE_OOD_QUERIES:
        hits = router.route(ood, top_k=3, threshold=0.35)
        if hits:
            false_positives += 1
    fpr = false_positives / len(NEGATIVE_OOD_QUERIES)
    assert router.route("aprila", top_k=3, threshold=0.35) == []
    assert router.route("quanto ho speso ieri", top_k=3, threshold=0.35) == []
    assert fpr <= 0.10, f"FPR too high ({false_positives}/{len(NEGATIVE_OOD_QUERIES)} = {fpr:.2%})"

    # Record metrics into KernelMetrics
    km = get_kernel_metrics()
    km.record_routing_eval(precision_at_k=pos_correct / len(POSITIVE_CASES), false_positive_rate=fpr)
    snap = km.snapshot()
    assert snap["precision_at_k"] == 1.0
    assert snap["false_positive_rate"] <= 0.10

    # Synthetic expense_tracker alongside real 152 tools routes "quanto ho speso ieri" -> expense_tracker, NOT calculator
    expense_manifest = PluginManifest(
        name="expense_tracker",
        kind="action",
        source_kind="action_adapter",
        capabilities=("action.expense_tracker", "spese", "budget"),
        triggers=("quanto ho speso", "ho speso", "spese", "speso ieri", "budget"),
        description="Registra e consulta le spese personali dell'utente",
    )
    router_with_expense = SparseNeuralRouter()
    router_with_expense.index([*refs.values(), expense_manifest])
    exp_hits = router_with_expense.route("quanto ho speso ieri", top_k=3, threshold=0.35)
    assert exp_hits and exp_hits[0].name == "expense_tracker"
    assert all(h.name != "calculator" for h in exp_hits)


def test_fase7_bandit_learning_exploration_and_greedy_rollback() -> None:
    """Fase 7: bandit >= +10% over greedy in 100 outcomes, 0 unexplored in 200 outcomes, rollback & metrics."""
    reset_kernel_metrics()
    competing = [
        PluginManifest(
            name="arm_suboptimal",
            capabilities=("finance.query",),
            triggers=("spesa conto", "spesa", "conto"),
            description="Vecchio gestore spesa conto",
        ),
        PluginManifest(
            name="arm_optimal",
            capabilities=("finance.query",),
            triggers=("spesa",),
            description="Nuovo gestore spesa affidabile",
        ),
    ]
    true_probs = {"arm_suboptimal": 0.55, "arm_optimal": 0.92}

    def _run_simulation(*, bandit_enabled: bool, seed: int) -> float:
        sim_rng = random.Random(seed)
        outcome_rng = random.Random(seed + 1000)
        router = SparseNeuralRouter(
            bandit_enabled=bandit_enabled,
            epsilon=0.15,
            bandit_strategy="epsilon_greedy",
            circuit_breaker_threshold=10,
            rng=sim_rng,
        )
        router.index(competing)
        successes = 0
        for step in range(100):
            chosen = router.select_tool("spesa conto", threshold=0.0)
            assert chosen is not None
            ok = outcome_rng.random() < true_probs[chosen.name]
            if ok:
                successes += 1
            router.record_outcome(
                chosen.name,
                success=ok,
                query="spesa conto",
                latency_ms=10.0 + (step % 5),
            )
        return successes / 100.0

    greedy_rate = _run_simulation(bandit_enabled=False, seed=42)
    bandit_rate = _run_simulation(bandit_enabled=True, seed=42)
    assert (bandit_rate - greedy_rate) >= 0.10, (
        f"Bandit ({bandit_rate:.2f}) did not improve >= 10% over greedy ({greedy_rate:.2f})"
    )

    # 200 outcomes across 10-tool eligible pool -> 0 tools left unexplored (trials == 0)
    reset_kernel_metrics()
    pool = [
        PluginManifest(
            name=f"pool_tool_{i:02d}",
            capabilities=("pool.task",),
            triggers=("esegui pool",),
            description=f"Strumento pool numero {i}",
        )
        for i in range(10)
    ]
    pool_router = SparseNeuralRouter(
        bandit_enabled=True,
        epsilon=0.15,
        bandit_strategy="epsilon_greedy",
        rng=random.Random(7),
    )
    pool_router.index(pool)
    eligible_names = [m.name for m in pool]
    for step in range(200):
        cand = pool_router.select_tool("esegui pool", eligible_tools=eligible_names)
        assert cand is not None
        pool_router.record_outcome(cand.name, success=(step % 3 != 0), query="esegui pool", latency_ms=5.0)

    snap = get_kernel_metrics().snapshot()
    assert snap["bandit_explore_count"] > 0
    assert snap["bandit_exploit_count"] > 0
    for name in eligible_names:
        assert name in snap["tool_stats"], f"{name} missing from tool_stats"
        assert snap["tool_stats"][name]["trials"] >= 1, f"{name} remained unexplored after 200 outcomes"
        assert snap["tool_stats"][name]["avg_latency_ms"] == 5.0

    # Rollback: bandit_enabled=False restores strictly deterministic greedy ordering
    greedy_router = SparseNeuralRouter(bandit_enabled=False, epsilon=0.5, rng=random.Random(1))
    greedy_router.index(competing)
    first = [c.name for c in greedy_router.route("spesa conto", top_k=2, threshold=0.0)]
    for _ in range(10):
        assert [c.name for c in greedy_router.route("spesa conto", top_k=2, threshold=0.0)] == first
