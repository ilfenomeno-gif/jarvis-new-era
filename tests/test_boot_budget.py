"""Fase 1 & 2 CI gates: cold/warm boot budget, cache safety, multiprocessing, and [KERNEL BOOT] contract."""
from __future__ import annotations

import ast
import json
import time
from pathlib import Path

from kernel import (
    NeuralPluginRegistry,
    NeuralScheduler,
    get_kernel_metrics,
    reset_kernel_metrics,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGINS_DIR = REPO_ROOT / "plugins"
ACTIONS_DIR = REPO_ROOT / "actions"
REPO_CACHE = REPO_ROOT / "data" / "registry_cache.json"


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def test_cold_and_warm_boot_within_budget(tmp_path: Path) -> None:
    """Real scan_unified() cold boot <= 150 ms (median of 3 fresh temp caches) and warm boot <= 40 ms."""
    cold_timings_ms: list[float] = []
    last_cache_path: Path | None = None
    last_refs_count = 0

    for idx in range(3):
        reset_kernel_metrics()
        cache_path = tmp_path / f"cold_{idx}" / "registry_cache.json"
        reg = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR, cache_path=cache_path)
        t0 = time.perf_counter()
        refs = reg.scan_unified()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        cold_timings_ms.append(elapsed_ms)
        last_cache_path = cache_path
        last_refs_count = len(refs)
        assert reg.imported_names == set()

    assert last_refs_count == 166
    assert _median(cold_timings_ms) <= 150.0, f"Cold boot median too slow: {cold_timings_ms}"

    # Warm boot on the populated temp cache
    assert last_cache_path is not None and last_cache_path.exists()
    reset_kernel_metrics()
    reg_warm = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR, cache_path=last_cache_path)
    t1 = time.perf_counter()
    warm_refs = reg_warm.scan_unified()
    warm_ms = (time.perf_counter() - t1) * 1000.0

    assert len(warm_refs) == 166
    assert warm_ms <= 40.0, f"Warm boot too slow: {warm_ms:.2f}ms"
    assert get_kernel_metrics().registry_cache_hits >= 164


def test_corrupt_registry_cache_recovers_silently(tmp_path: Path) -> None:
    """Corrupted registry_cache.json recovers silently without crashing and finds all 152 tools."""
    reset_kernel_metrics()
    cache_path = tmp_path / "corrupt_cache.json"
    cache_path.write_text("{not valid json!!!", encoding="utf-8")

    reg = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR, cache_path=cache_path)
    refs = reg.scan_unified()
    assert len(refs) == 166
    assert reg.imported_names == set()

    # Also test wrong schema type (list instead of dict)
    cache_path.write_text("[]", encoding="utf-8")
    reg2 = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR, cache_path=cache_path)
    refs2 = reg2.scan_unified()
    assert len(refs2) == 166


def test_no_threadpool_and_multiprocessing_pool_over_32_files(tmp_path: Path, monkeypatch) -> None:
    """kernel/registry.py must not use ThreadPoolExecutor and activates mp.Pool when > 32 uncached files."""
    reg_src = (REPO_ROOT / "kernel" / "registry.py").read_text(encoding="utf-8")
    tree = ast.parse(reg_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                assert alias.name != "ThreadPoolExecutor"
        elif isinstance(node, ast.Name):
            assert node.id != "ThreadPoolExecutor"

    plug_dir = tmp_path / "many_plugins"
    plug_dir.mkdir()
    for i in range(36):
        (plug_dir / f"plug_{i:02d}.py").write_text(
            f'PLUGIN = {{"name": "plug_{i:02d}", "description": "Synthetic plugin {i}", '
            f'"parameters": {{"type": "OBJECT", "properties": {{}}}}}}\n'
            f'def run(parameters):\n    return "ok"\n',
            encoding="utf-8",
        )

    monkeypatch.setenv("JARVIS_REGISTRY_MP", "1")
    pool_calls: list[int] = []

    import kernel.registry as reg_mod

    orig_get_context = reg_mod.mp.get_context

    def _spy_get_context(method=None):
        ctx = orig_get_context(method)

        class _CtxProxy:
            def __init__(self, inner) -> None:
                self._inner = inner

            def Pool(self, processes=None, *args, **kwargs):
                pool_calls.append(int(processes or 0))
                return self._inner.Pool(processes, *args, **kwargs)

            def __getattr__(self, item: str):
                return getattr(self._inner, item)

        return _CtxProxy(ctx)

    monkeypatch.setattr(reg_mod.mp, "get_context", _spy_get_context)

    reg = NeuralPluginRegistry(plug_dir, cache_path=tmp_path / "mp_cache.json")
    refs = reg.scan()
    assert len(refs) == 36
    assert len(pool_calls) >= 1, "Expected multiprocessing.Pool to activate for > 32 uncached files"


def test_repo_registry_cache_portability_and_counts() -> None:
    """data/registry_cache.json uses repo-relative keys, no stale app_launcher skip, and yields 152 tools."""
    assert REPO_CACHE.is_file(), "data/registry_cache.json must exist as pre-warmed build artifact"
    payload = json.loads(REPO_CACHE.read_text(encoding="utf-8"))
    entries = payload.get("entries", {})
    assert isinstance(entries, dict) and len(entries) >= 164

    for key, val in entries.items():
        assert not Path(key).is_absolute(), f"Cache key must be repo-relative, got {key!r}"
        assert "\\" not in key, f"Cache key should use POSIX separators, got {key!r}"
        if isinstance(val, dict) and "file_path" in val:
            assert not Path(val["file_path"]).is_absolute(), (
                f"Entry file_path must be repo-relative, got {val['file_path']!r}"
            )

    app_entry = entries.get("actions/app_launcher.py")
    assert isinstance(app_entry, dict)
    assert app_entry.get("skip") is not True
    assert app_entry.get("name") == "app_launcher"

    reset_kernel_metrics()
    reg = NeuralPluginRegistry(PLUGINS_DIR, actions_dir=ACTIONS_DIR)
    t0 = time.perf_counter()
    refs = reg.scan_unified()
    warm_ms = (time.perf_counter() - t0) * 1000.0
    plugins_count = sum(1 for r in refs.values() if r.kind == "plugin")
    actions_count = sum(1 for r in refs.values() if r.kind == "action")
    assert len(refs) == 166
    assert plugins_count == 34
    assert actions_count == 132
    assert "app_launcher" in refs
    assert "vscode_agent" in refs
    assert "vscode_control" in refs
    assert warm_ms <= 40.0


def test_kernel_boot_log_contract_ready_once_timeout_and_failures(tmp_path: Path) -> None:
    """Verify [KERNEL BOOT] READY emitted at most once, watchdog timeout format, and critical failure guard."""
    import threading

    # 1. Normal lifecycle: READY emitted exactly once on last required phase
    km = reset_kernel_metrics()
    emitted: list[str] = []
    km.register_ready_callback(emitted.append)
    km.record_discovery(kind="actions", discovered=132, imported_at_boot=0, cache_hits=132, cache_misses=0)
    km.record_discovery(kind="plugins", discovered=20, imported_at_boot=0, cache_hits=20, cache_misses=0)

    km.mark_phase("discovery")
    assert km.mark_ready_if_complete() is None
    assert emitted == []

    km.mark_phase("dashboard")
    assert km.mark_ready_if_complete() is None
    assert emitted == []

    km.mark_phase("audio")
    ready_ms = km.mark_ready_if_complete()
    assert ready_ms is not None
    # Subsequent completion / manual mark_ready() calls must NOT emit a second READY line
    assert km.mark_ready_if_complete() == ready_ms
    km.mark_ready()
    assert len(emitted) == 1

    log_line = emitted[0]
    assert log_line.startswith("[KERNEL BOOT] ")
    assert "discovery=" in log_line
    assert "audio=" in log_line and "audio=pending" not in log_line
    assert "dashboard=" in log_line and "dashboard=pending" not in log_line
    assert "READY=" in log_line and "pending" not in log_line

    # 2. Watchdog timeout via NeuralScheduler.watch_ready() emits exact timeout format
    km_to = reset_kernel_metrics()
    km_to.mark_phase("discovery")
    km_to.mark_phase("dashboard")
    sched = NeuralScheduler(max_concurrency=2, max_blocking_workers=1)
    timeout_msgs: list[str] = []
    evt = threading.Event()
    timer = sched.watch_ready(
        timeout_s=0.05,
        on_timeout=lambda msg: (timeout_msgs.append(msg), evt.set()),
    )
    try:
        assert evt.wait(timeout=1.5)
        assert len(timeout_msgs) == 1
        assert timeout_msgs[0] == "[KERNEL BOOT] READY=timeout (pending: audio)"
    finally:
        timer.cancel()

    # 3. Critical phase failure prevents false READY; optional dashboard failure does not deadlock
    km_fail = reset_kernel_metrics()
    fail_emitted: list[str] = []
    km_fail.register_ready_callback(fail_emitted.append)
    km_fail.mark_phase("discovery")
    km_fail.mark_phase("dashboard")
    km_fail.mark_phase_failed("audio", "no output device")
    assert km_fail.mark_ready_if_complete() is None
    km_fail.mark_ready()
    assert fail_emitted == []

    km_opt = reset_kernel_metrics()
    opt_emitted: list[str] = []
    km_opt.register_ready_callback(opt_emitted.append)
    km_opt.mark_phase("discovery")
    km_opt.mark_phase("audio")
    km_opt.mark_phase_failed("dashboard", "disabled")
    assert km_opt.mark_ready_if_complete() is not None
    assert len(opt_emitted) == 1

    # 4. Snapshot keys and main.py _hud_runtime_snapshot exposure
    snap = km.snapshot()
    for key in (
        "precision_at_k",
        "false_positive_rate",
        "prefetch_hit_ratio",
        "prefetch_wasted_ms",
        "bandit_explore_count",
        "bandit_exploit_count",
        "tool_stats",
    ):
        assert key in snap, f"Missing {key!r} in KernelMetrics.snapshot()"

    main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
    assert '"kernel_metrics": get_kernel_metrics().snapshot()' in main_src


def test_corrupt_schema_cache_entry_with_matching_stat_recovers_and_heals(tmp_path: Path) -> None:
    """BUG 1 regression: corrupt-schema cache entry matching (mtime_ns, size) falls back & heals cache."""
    plug_dir = tmp_path / "plugins"
    plug_dir.mkdir()
    alpha = plug_dir / "alpha.py"
    beta = plug_dir / "beta.py"
    alpha.write_text(
        'PLUGIN = {"name": "alpha", "description": "Alpha tool", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "a"\n',
        encoding="utf-8",
    )
    beta.write_text(
        'PLUGIN = {"name": "beta", "description": "Beta tool", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n    return "b"\n',
        encoding="utf-8",
    )

    cache_path = tmp_path / "reg_cache.json"
    reg = NeuralPluginRegistry(plug_dir, cache_path=cache_path)
    assert set(reg.scan().keys()) == {"alpha", "beta"}

    # Inject two corrupt-schema entries matching exact (mtime_ns, size) without skip=True:
    # 1) alpha: missing name/file_path; 2) beta: non-iterable capabilities=123
    raw_cache = json.loads(cache_path.read_text(encoding="utf-8"))
    entries = raw_cache["entries"]
    alpha_key = next(k for k in entries if k.endswith("alpha.py"))
    beta_key = next(k for k in entries if k.endswith("beta.py"))
    entries[alpha_key] = {
        "mtime_ns": entries[alpha_key]["mtime_ns"],
        "size": entries[alpha_key]["size"],
    }
    entries[beta_key]["capabilities"] = 123
    cache_path.write_text(json.dumps(raw_cache), encoding="utf-8")

    reset_kernel_metrics()
    reg_healed = NeuralPluginRegistry(plug_dir, cache_path=cache_path)
    healed_refs = reg_healed.scan()
    assert set(healed_refs.keys()) == {"alpha", "beta"}

    # Cache must now be healed for subsequent warm scans
    repaired_entries = json.loads(cache_path.read_text(encoding="utf-8"))["entries"]
    assert repaired_entries[alpha_key]["name"] == "alpha"
    assert isinstance(repaired_entries[beta_key]["capabilities"], list)

    reset_kernel_metrics()
    reg_warm = NeuralPluginRegistry(plug_dir, cache_path=cache_path)
    assert set(reg_warm.scan().keys()) == {"alpha", "beta"}
    assert get_kernel_metrics().registry_cache_hits == 2
    assert get_kernel_metrics().registry_cache_misses == 0

