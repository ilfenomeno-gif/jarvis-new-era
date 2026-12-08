"""Tests for Neural Kernel primitives: incremental cold/warm cache, honest metrics,
sparse routing, online learning, circuit breaker, predictive prefetch & episodic retention."""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

from core.action_loader import discover_actions
from core.plugin_loader import discover_plugins
from kernel import (
    NeuralPluginRegistry,
    NeuralScheduler,
    PluginManifest,
    SparseNeuralRouter,
    get_kernel_metrics,
    reset_kernel_metrics,
)
from memory.hierarchical import HierarchicalMemory, MemoryCache, WorkingMemory


@pytest.fixture(autouse=True)
def _reset_metrics():
    reset_kernel_metrics()
    yield
    reset_kernel_metrics()


def test_kernel_metrics_honest_phases_and_boot_summary() -> None:
    m = get_kernel_metrics()
    ready_logs: list[str] = []
    m.register_ready_callback(ready_logs.append)
    m.record_discovery(kind="actions", discovered=112, imported_at_boot=6, cache_hits=106, cache_misses=6)
    m.record_discovery(kind="plugins", discovered=20, imported_at_boot=0, cache_hits=20, cache_misses=0)
    d1 = m.mark_phase_ready("discovery")
    # Idempotency check: second call does not overwrite first timing
    assert m.mark_phase_ready("discovery") == d1
    assert m.mark_ready_if_complete() is None  # audio + dashboard still pending
    m.mark_phase_ready("dashboard")
    assert m.mark_ready_if_complete() is None  # audio still pending
    m.mark_phase_ready("audio")
    ready_ms = m.mark_ready_if_complete()
    assert ready_ms is not None
    assert len(ready_logs) == 1 and "READY=" in ready_logs[0] and "pending" not in ready_logs[0]
    m.mark_phase_ready("gev")
    m.record_command(12.0, resolved_without_llm=True)
    m.record_command(38.0, resolved_without_llm=False)

    snap = m.snapshot()
    assert snap["discovery_ms"] == d1 and snap["system_ready_ms"] == ready_ms
    assert snap["audio_ready_ms"] is not None
    assert snap["dashboard_ready_ms"] is not None
    assert snap["gev_ready_ms"] is not None
    assert snap["non_llm_resolution_rate"] == 0.5
    assert snap["avg_command_latency_ms"] == 25.0

    # Watchdog test when a critical phase hangs
    m2 = reset_kernel_metrics()
    m2.mark_phase_ready("discovery")
    timeouts: list[str] = []
    done_evt = asyncio.new_event_loop()
    try:
        import threading

        flag = threading.Event()
        m2.start_ready_watchdog(
            timeout_s=0.04,
            on_timeout=lambda msg: (timeouts.append(msg), flag.set()),
        )
        assert flag.wait(timeout=1.0)
        assert len(timeouts) == 1
        assert "READY=timeout (pending: audio, dashboard)" in timeouts[0]
        assert m2.snapshot()["ready_timed_out"] is True
    finally:
        done_evt.close()


@pytest.mark.asyncio
async def test_neural_scheduler_debounce_timeout_blocking_and_nonblocking_startup() -> None:
    sched = NeuralScheduler(max_concurrency=4, max_blocking_workers=2)
    try:
        res_block = await sched.run_blocking(lambda a, b: a + b, 40, 2)
        assert res_block == 42

        async def slow():
            await asyncio.sleep(0.5)

        with pytest.raises(TimeoutError):
            await sched.submit("slow_task", slow, timeout_ms=30)
        assert get_kernel_metrics().tasks_timed_out == 1

        ran: list[str] = []

        async def work(label: str):
            await asyncio.sleep(0.05)
            ran.append(label)
            return label

        t1 = asyncio.create_task(sched.submit("search", lambda: work("old"), debounce_key="search"))
        await asyncio.sleep(0.01)
        t2 = asyncio.create_task(sched.submit("search", lambda: work("new"), debounce_key="search"))
        with pytest.raises(asyncio.CancelledError):
            await t1
        assert await t2 == "new"
        assert ran == ["new"]
        assert get_kernel_metrics().tasks_debounced == 1

        gev_done = asyncio.Event()

        async def fast_audio():
            return "audio_ok"

        async def slow_gev():
            await asyncio.sleep(0.15)
            gev_done.set()
            return "gev_ready"

        t0 = time.monotonic()
        boot_res = await sched.run_parallel_startup(
            {"audio": fast_audio, "gev": slow_gev},
            non_blocking={"gev"},
            timeout_ms=2000,
        )
        assert (time.monotonic() - t0) < 0.1
        assert boot_res == {"audio": "audio_ok", "gev": "background"}
        await asyncio.wait_for(gev_done.wait(), timeout=1.0)
    finally:
        await sched.shutdown()


def test_neural_plugin_registry_lazy_negative_corrupt_cache_and_hot_reload(tmp_path) -> None:
    plug_dir = tmp_path / "plugins"
    calc_dir = plug_dir / "calc_lazy"
    calc_dir.mkdir(parents=True)
    (calc_dir / "manifest.toml").write_text(
        'name = "calc_lazy"\n'
        'version = "1.0"\n'
        'entry = "plugin:CalcPlugin"\n'
        'capabilities = ["math.eval"]\n'
        'triggers = ["calcola", "quanto fa"]\n'
        'priority = 5\n'
        'lazy = true\n',
        encoding="utf-8",
    )
    (calc_dir / "plugin.py").write_text(
        'class CalcPlugin:\n'
        '    name = "calc_lazy"\n'
        '    capabilities = {"math.eval"}\n'
        '    async def run(self, ctx):\n'
        '        return 42\n',
        encoding="utf-8",
    )
    # Empty directory without manifest.toml -> negative cached
    empty_dir = plug_dir / "not_a_plugin"
    empty_dir.mkdir()
    (plug_dir / "legacy_note.py").write_text(
        'PLUGIN = {"name": "legacy_note", "description": "Salva nota rapida", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n'
        '    return "ok"\n',
        encoding="utf-8",
    )

    cache_file = tmp_path / "reg_cache.json"
    reg = NeuralPluginRegistry(plug_dir, cache_path=cache_file)
    cold = reg.scan()
    assert set(cold.keys()) == {"calc_lazy", "legacy_note"}
    assert reg.imported_names == set()
    assert "plugins.legacy_note" not in sys.modules

    # Warm boot hits negative cache for not_a_plugin too -> 3 hits!
    reset_kernel_metrics()
    reg_warm = NeuralPluginRegistry(plug_dir, cache_path=cache_file)
    warm = reg_warm.scan()
    assert set(warm.keys()) == {"calc_lazy", "legacy_note"}
    assert get_kernel_metrics().registry_cache_hits == 3

    # Corrupted cache falls back silently without crashing
    cache_file.write_text("{corrupt-json", encoding="utf-8")
    reg_corrupt = NeuralPluginRegistry(plug_dir, cache_path=cache_file)
    assert set(reg_corrupt.scan().keys()) == {"calc_lazy", "legacy_note"}

    # Lazy import only on load_plugin()
    plugin_obj = reg_corrupt.load_plugin("calc_lazy")
    assert plugin_obj.name == "calc_lazy"
    assert reg_corrupt.imported_names == {"calc_lazy"}

    # Hot-reload catches updated manifest
    (calc_dir / "manifest.toml").write_text(
        'name = "calc_lazy"\n'
        'version = "2.0"\n'
        'entry = "plugin:CalcPlugin"\n'
        'capabilities = ["math.eval"]\n'
        'triggers = ["calcola", "math"]\n',
        encoding="utf-8",
    )
    diff = reg_corrupt.reload_changed()
    assert diff["updated"] == ["calc_lazy"]
    assert reg_corrupt.get("calc_lazy").version == "2.0"


def test_router_honest_mode_online_learning_circuit_breaker_and_prefetch(tmp_path) -> None:
    manifests = [
        PluginManifest(
            name="calculator",
            capabilities=("math.eval",),
            triggers=("calcola", "quanto fa", "aritmetica", "calcoli"),
            description="Esegue calcoli matematici ed espressioni aritmetiche",
        ),
        PluginManifest(
            name="calendar_agenda",
            capabilities=("calendar.event",),
            triggers=("ricorda", "agenda", "appuntamento", "calendario"),
            description="Gestione calendario agenda e promemoria",
        ),
        PluginManifest(
            name="kasa_smart_home",
            capabilities=("iot.light",),
            triggers=("accendi", "spegni", "luce", "lampada"),
            description="Controllo luci e prese smart Kasa",
        ),
        PluginManifest(
            name="broken_plug",
            capabilities=("math.eval",),
            triggers=("25 per 4", "rotto"),
            description="Plugin instabile di test",
        ),
    ]
    router = SparseNeuralRouter(circuit_breaker_threshold=3, circuit_cooldown_s=0.15)
    assert router.similarity_mode == "lexical_tfidf"
    router.index(manifests)

    # 1. Ambiguous query "25 per 4" starts low for calculator, then 20 successes boost score > 0.6
    before = next((c.score for c in router.route("25 per 4", threshold=0.0) if c.name == "calculator"), 0.0)
    for _ in range(20):
        router.record_outcome("calculator", success=True, query="25 per 4")
    after_hits = router.route("25 per 4", top_k=3, threshold=0.0)
    calc_after = next(c for c in after_hits if c.name == "calculator")
    assert calc_after.score > 0.6 and calc_after.score > before

    # 2. Circuit breaker disables plugin after 3 consecutive failures, re-enables after cooldown + success
    for _ in range(3):
        router.record_outcome("broken_plug", success=False)
    assert router.is_circuit_open("broken_plug") is True
    assert all(c.name != "broken_plug" for c in router.route("25 per 4 rotto", threshold=0.0))

    time.sleep(0.18)
    assert router.is_circuit_open("broken_plug") is False
    router.record_outcome("broken_plug", success=True)
    assert "broken_plug" not in router.open_circuits()

    # 3. Predictive prefetch from WorkingMemory pre-loads top-K matching plugins
    plug_dir = tmp_path / "prefetch_plugs"
    plug_dir.mkdir()
    (plug_dir / "calculator.py").write_text(
        'PLUGIN = {"name": "calculator", "description": "Calcoli matematici", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "ok"\n',
        encoding="utf-8",
    )
    reg = NeuralPluginRegistry(plug_dir, cache_path=tmp_path / "pf_cache.json")
    reg.scan()
    router.index(reg.list_manifests())
    wm = WorkingMemory(maxlen=5)
    wm.push("turn", "devo calcolare alcuni conti matematici")
    prefetched = router.prefetch_from_working([m.content for m in wm.recent()], reg, top_k=1, threshold=0.1)
    assert prefetched == ["calculator"]
    assert "calculator" in reg.imported_names


def test_unified_toolref_covers_plugins_and_actions_lazily(tmp_path) -> None:
    """Unified ToolRef registry covers both plugins/ AND actions/ with zero eager imports."""
    reg = NeuralPluginRegistry(
        Path("plugins"),
        actions_dir=Path("actions"),
        cache_path=tmp_path / "unified_reg_cache.json",
    )
    all_refs = reg.scan_unified()
    plugin_count = sum(1 for r in all_refs.values() if r.kind == "plugin")
    action_count = sum(1 for r in all_refs.values() if r.kind == "action")
    assert plugin_count == 24
    assert action_count >= 90
    assert reg.imported_names == set()

    router = SparseNeuralRouter()
    router.index(list(all_refs.values()))
    assert router.similarity_mode == "lexical_tfidf"

    weather_hits = router.route("che tempo fa domani", top_k=3, threshold=0.25)
    assert any(c.name == "weather_report" for c in weather_hits)
    assert all_refs["weather_report"].kind == "action"

    calc_hits = router.route("quanto fa 25 per 4", top_k=3, threshold=0.25)
    assert calc_hits[0].name == "calculator"
    assert all_refs["calculator"].kind == "plugin"

    # Negative OOD precision check at calibrated threshold 0.35
    for ood in ("aprila", "raccontami una barzelletta", "quanto ho speso ieri"):
        assert router.route(ood, top_k=3, threshold=0.35) == []

    # Lazy loading on first action call imports weather_report only when invoked
    handler = reg.load_tool("weather_report")
    assert callable(handler)
    assert "weather_report" in reg.imported_names


def test_router_plasticity_cross_process_persistence_and_decay(tmp_path) -> None:
    """Verify record_outcome x20 -> save() -> fresh subprocess -> score > 0.6, plus decay."""
    import subprocess

    state_file = tmp_path / "router_plasticity.json"
    manifests = [
        PluginManifest(
            name="calculator",
            capabilities=("math.eval",),
            triggers=("calcola", "quanto fa", "aritmetica"),
            description="Esegue calcoli matematici",
        ),
        PluginManifest(
            name="calendar_agenda",
            capabilities=("calendar.event",),
            triggers=("agenda", "appuntamento"),
            description="Gestione agenda",
        ),
    ]
    router = SparseNeuralRouter(state_path=state_file, save_every=10)
    router.index(manifests)
    for _ in range(20):
        router.record_outcome("calculator", success=True, query="25 per 4")
    assert state_file.exists()

    # Load from a brand-new Python subprocess and score ambiguous "25 per 4"
    code = (
        "from pathlib import Path\n"
        "from kernel.registry import PluginManifest\n"
        "from kernel.router import SparseNeuralRouter\n"
        f"r = SparseNeuralRouter(state_path=Path({str(state_file)!r}))\n"
        "r.index([PluginManifest(name='calculator', capabilities=('math.eval',), "
        "triggers=('calcola',), description='Calcoli matematici')])\n"
        "hits = r.route('25 per 4', top_k=3, threshold=0.0)\n"
        "print(hits[0].name, hits[0].score)\n"
        "assert hits[0].name == 'calculator' and hits[0].score > 0.6\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout

    # Decay reduces old reinforced weights cleanly
    before_score = router.route("25 per 4", top_k=1, threshold=0.0)[0].score
    router.apply_decay(elapsed_days=28.0, half_life_days=14.0)
    after_score = router.route("25 per 4", top_k=1, threshold=0.0)[0].score
    assert after_score < before_score


def test_hierarchical_memory_retention_compaction_and_prompt(tmp_path) -> None:
    mem = HierarchicalMemory(db_path=tmp_path / "ep.db", working_size=4, retention_days=7.0, max_episodic_rows=3)
    try:
        now = time.time()
        # Insert 2 expired rows (> 7 days old) + 5 recent rows -> compaction leaves 3 rows
        mem.episodic.append("old", "expired 1", ts=now - 10 * 86400)
        mem.episodic.append("old", "expired 2", ts=now - 9 * 86400)
        for i in range(5):
            mem.episodic.append("recent", f"fresh item {i}", ts=now - (5 - i))

        deleted = mem.compact(now=now)
        assert deleted == 4  # 2 expired + 2 oldest over max_rows=3
        kept = mem.episodic.recent(limit=10)
        assert [r["content"] for r in kept] == ["fresh item 4", "fresh item 3", "fresh item 2"]

        mem.remember("code", "Fix audio buffer jitter", index_semantic=True)
        assert mem.semantic.is_built is False
        ctx1 = mem.build_prompt_context("audio jitter", max_chars=400)
        assert mem.semantic.is_built is True
        assert "audio" in ctx1.casefold()
        ctx2 = mem.build_prompt_context("audio jitter", max_chars=400)
        assert ctx2 == ctx1 and get_kernel_metrics().memory_cache_hits >= 1

        cache = MemoryCache(capacity=8, ttl_seconds=60.0)
        cache.set("k1", {"v": 1})
        assert cache.get("k1") == {"v": 1}
    finally:
        mem.close()


def test_warm_ast_disk_cache_and_corrupt_fallback(tmp_path) -> None:
    act_dir = tmp_path / "actions"
    act_dir.mkdir()
    (act_dir / "sample_act.py").write_text(
        'def run(parameters=None):\n    return "ok"\n'
        'TOOL = {"name": "sample_act", "description": "Sample", "parameters": {"type": "OBJECT", "properties": {}}, "risk_class": "read", "handler": run}\n',
        encoding="utf-8",
    )
    act_cache = tmp_path / "act_cache.json"
    ar_cold = discover_actions(act_dir, logger=lambda _m: None, cache_path=act_cache)
    assert "sample_act" in ar_cold.names()

    reset_kernel_metrics()
    ar_warm = discover_actions(act_dir, logger=lambda _m: None, cache_path=act_cache)
    assert "sample_act" in ar_warm.names() and get_kernel_metrics().registry_cache_hits >= 1

    # Corrupt cache silent recovery
    act_cache.write_text("NOT_JSON", encoding="utf-8")
    ar_recovered = discover_actions(act_dir, logger=lambda _m: None, cache_path=act_cache)
    assert "sample_act" in ar_recovered.names()

    plug_dir = tmp_path / "plugins"
    plug_dir.mkdir()
    (plug_dir / "sample_plug.py").write_text(
        'PLUGIN = {"name": "sample_plug", "description": "Sample", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "ok"\n',
        encoding="utf-8",
    )
    plug_cache = tmp_path / "plug_cache.json"
    pr_cold = discover_plugins(plug_dir, core_tool_names=set(), logger=lambda _m: None, cache_path=plug_cache)
    assert "sample_plug" in pr_cold._plugins

    reset_kernel_metrics()
    pr_warm = discover_plugins(plug_dir, core_tool_names=set(), logger=lambda _m: None, cache_path=plug_cache)
    assert "sample_plug" in pr_warm._plugins and get_kernel_metrics().registry_cache_hits >= 1


def test_predictive_prefetch_gating_latency_and_metrics(tmp_path: Path, monkeypatch) -> None:
    """Fase 5: gate prefetch on score > 0.5 & import_cost > 15ms, slash first_call_latency <= 60%, track wasted ms."""
    import types

    reset_kernel_metrics()
    monkeypatch.setitem(sys.modules, "numpy", types.ModuleType("numpy"))

    plug_dir = tmp_path / "pf_plugins"
    plug_dir.mkdir()
    (plug_dir / "heavy_alpha.py").write_text(
        "import time\n"
        "import numpy\n"
        "time.sleep(0.025)\n"
        'PLUGIN = {"name": "heavy_alpha", "description": "Analisi matrice numerica pesante", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "alpha"\n',
        encoding="utf-8",
    )
    (plug_dir / "heavy_beta.py").write_text(
        "import time\n"
        "import numpy\n"
        "time.sleep(0.025)\n"
        'PLUGIN = {"name": "heavy_beta", "description": "Elaborazione segnale spettrale pesante", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "beta"\n',
        encoding="utf-8",
    )
    (plug_dir / "heavy_unused.py").write_text(
        "import time\n"
        "import numpy\n"
        "time.sleep(0.016)\n"
        'PLUGIN = {"name": "heavy_unused", "description": "Modello predittivo meteorologico remoto", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "unused"\n',
        encoding="utf-8",
    )
    (plug_dir / "light_gamma.py").write_text(
        'PLUGIN = {"name": "light_gamma", "description": "Controllo stato veloce leggero", '
        '"parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "gamma"\n',
        encoding="utf-8",
    )

    # Ensure clean sys.modules for synthetic plugins
    for mod_key in ("plugins.heavy_alpha", "plugins.heavy_beta", "plugins.heavy_unused", "plugins.light_gamma"):
        sys.modules.pop(mod_key, None)

    reg = NeuralPluginRegistry(plug_dir, cache_path=tmp_path / "pf_cache.json")
    refs = reg.scan()
    assert refs["heavy_alpha"].estimated_import_cost_ms > 15.0
    assert refs["light_gamma"].estimated_import_cost_ms <= 15.0

    router = SparseNeuralRouter()
    router.index(list(refs.values()))

    # 1. Lightweight tool (cost <= 15 ms) is gated out even when score > 0.5
    assert router.prefetch_from_working(["controllo stato veloce leggero"], reg, top_k=2) == []
    assert "light_gamma" not in reg.imported_names

    # 2. Non-prefetched baseline first-call latency on heavy_beta
    t_cold0 = time.perf_counter()
    beta_fn = reg.load_tool("heavy_beta")
    non_prefetched_ms = (time.perf_counter() - t_cold0) * 1000.0
    assert beta_fn({}) == "beta"

    # 3. Prefetched heavy_alpha -> first_call_latency <= 60% of non_prefetched_ms & hit_ratio == 1.0
    prefetched = router.prefetch_from_working(["analisi matrice numerica pesante"], reg, top_k=2)
    assert prefetched == ["heavy_alpha"]
    assert get_kernel_metrics().snapshot()["prefetch_hit_ratio"] == 0.0

    t_pf0 = time.perf_counter()
    alpha_fn = reg.load_tool("heavy_alpha")
    first_call_ms = (time.perf_counter() - t_pf0) * 1000.0
    assert alpha_fn({}) == "alpha"
    assert first_call_ms <= 0.60 * non_prefetched_ms

    snap_hit = get_kernel_metrics().snapshot()
    assert snap_hit["prefetch_hit_ratio"] == 1.0
    assert snap_hit["prefetch_wasted_ms"] < 20.0

    # 4. Misprediction case: unused prefetch tracks wasted_ms < 20 ms and causes no regression on light_gamma
    reset_kernel_metrics()
    sys.modules.pop("plugins.heavy_unused", None)
    sys.modules.pop("plugins.light_gamma", None)
    reg2 = NeuralPluginRegistry(plug_dir, cache_path=tmp_path / "pf_cache2.json")
    reg2.scan()
    router2 = SparseNeuralRouter()
    router2.index(reg2.list_manifests())

    t_light_base = time.perf_counter()
    _ = reg2.load_tool("light_gamma")
    base_light_ms = (time.perf_counter() - t_light_base) * 1000.0

    mispredicted = router2.prefetch_from_working(["modello predittivo meteorologico remoto"], reg2, top_k=1)
    assert mispredicted == ["heavy_unused"]
    t_route_after = time.perf_counter()
    _ = router2.route("analisi matrice numerica pesante", top_k=2, threshold=0.35)
    route_after_ms = (time.perf_counter() - t_route_after) * 1000.0

    snap_miss = get_kernel_metrics().snapshot()
    assert snap_miss["prefetch_hit_ratio"] == 0.0
    assert snap_miss["prefetch_wasted_ms"] < 20.0
    assert route_after_ms < 5.0 and base_light_ms < 10.0


def test_kernel_end_to_end_benchmark_under_30s(tmp_path: Path) -> None:
    """Repeatable end-to-end Neural Kernel benchmark (scan + route + decay + prefetch + memory) < 30 s."""
    import random

    reset_kernel_metrics()
    t_total_start = time.perf_counter()

    # 1. Cold + warm unified scan across repo plugins/ and actions/
    t_cold = time.perf_counter()
    reg_cold = NeuralPluginRegistry(
        Path("plugins"),
        actions_dir=Path("actions"),
        cache_path=tmp_path / "bench_cache.json",
    )
    cold_refs = reg_cold.scan_unified()
    cold_ms = (time.perf_counter() - t_cold) * 1000.0

    t_warm = time.perf_counter()
    reg_warm = NeuralPluginRegistry(
        Path("plugins"),
        actions_dir=Path("actions"),
        cache_path=tmp_path / "bench_cache.json",
    )
    warm_refs = reg_warm.scan_unified()
    warm_ms = (time.perf_counter() - t_warm) * 1000.0
    assert len(cold_refs) == 155 and len(warm_refs) == 155
    assert cold_ms <= 150.0, f"Cold boot exceeded 150ms budget: {cold_ms:.2f}ms"
    assert warm_ms <= 40.0, f"Warm boot exceeded 40ms budget: {warm_ms:.2f}ms"

    # 2. 152-tool routing positive + negative OOD check
    router = SparseNeuralRouter(
        state_path=tmp_path / "bench_router.json",
        bandit_enabled=False,
        rng=random.Random(123),
    )
    router.index(list(warm_refs.values()))
    t_route = time.perf_counter()
    pos_hits = router.route("che tempo fa domani", top_k=3, threshold=0.35)
    route_ms = (time.perf_counter() - t_route) * 1000.0
    assert pos_hits and pos_hits[0].name == "weather_report" and route_ms <= 3.0
    assert router.route("aprila", top_k=3, threshold=0.35) == []

    # 3. Plasticity + 30-day decay
    for _ in range(20):
        router.record_outcome("calculator", success=True, query="25 per 4", latency_ms=1.5)
    assert router.save() is True
    router.decay(halflife_days=7.0, elapsed_days=30.0)
    decayed = router.route("25 per 4", top_k=2, threshold=0.0)
    assert all(c.score <= 0.9 for c in decayed)

    # 4. Cognitive memory cycle
    mem = HierarchicalMemory(db_path=tmp_path / "bench_mem.db", working_size=6, max_episodic_rows=50)
    try:
        mem.remember("audio", "Calibrazione microfono studio completata", persist=True, index_semantic=True)
        mem.remember("system", "Controllo salute dischi completato", persist=True, index_semantic=True)
        ctx = mem.build_prompt_context("microfono studio", max_chars=400)
        assert len(ctx) <= 400 and "microfono" in ctx.casefold()
    finally:
        mem.close()

    total_s = time.perf_counter() - t_total_start
    assert total_s < 30.0, f"End-to-end kernel benchmark exceeded 30s: {total_s:.2f}s"

