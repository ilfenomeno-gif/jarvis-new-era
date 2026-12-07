"""Fase 4 CI gates: cross-process router plasticity, 30-day decay, 256 KB budget & atomic checkpoints."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from kernel import PluginManifest, SparseNeuralRouter


def test_cross_process_persistence_restores_epoch_and_calculator_score(tmp_path: Path) -> None:
    """record_outcome x 20 -> save() -> fresh Python subprocess -> score > 0.6 & restored epoch."""
    state_file = tmp_path / "router_state.json"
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
    router = SparseNeuralRouter(state_path=state_file, save_every=100)
    router.index(manifests)
    for _ in range(20):
        router.record_outcome("calculator", success=True, query="25 per 4", latency_ms=2.5)
    saved_epoch = router._epoch
    assert saved_epoch >= 20
    assert router.save() is True
    assert state_file.is_file()

    payload = json.loads(state_file.read_text(encoding="utf-8"))
    assert payload["version"] == 2
    assert payload["epoch"] == saved_epoch
    assert "last_decay_ts" in payload
    assert payload["stats"]["calculator"]["success_rate"] > 0.9

    child_code = (
        "from pathlib import Path\n"
        "from kernel.registry import PluginManifest\n"
        "from kernel.router import SparseNeuralRouter\n"
        f"r = SparseNeuralRouter(state_path=Path({str(state_file)!r}))\n"
        "r.index([PluginManifest(name='calculator', capabilities=('math.eval',), "
        "triggers=('calcola',), description='Esegue calcoli matematici')])\n"
        "hits = r.route('25 per 4', top_k=3, threshold=0.0)\n"
        "assert hits and hits[0].name == 'calculator' and hits[0].score > 0.6, hits\n"
        f"assert r._epoch > {saved_epoch}, f'expected epoch > {saved_epoch}, got {{r._epoch}}'\n"
    )
    proc = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_30_day_decay_prevents_stale_pattern_dominance(tmp_path: Path) -> None:
    """After 30-day decay (halflife=7d), no tool has score > 0.9 from stale learned patterns."""
    manifests = [
        PluginManifest(
            name="tool_six_tokens",
            capabilities=("alpha.one",),
            triggers=("uno due tre quattro cinque sei",),
            description="uno due tre quattro cinque sei",
        ),
        PluginManifest(
            name="other_tool",
            capabilities=("beta.two",),
            triggers=("altro",),
            description="Altro strumento",
        ),
    ]
    router = SparseNeuralRouter(state_path=tmp_path / "decay_state.json", decay_half_life_days=7.0)
    router.index(manifests)

    six_token_query = "uno due tre quattro cinque sei"
    for _ in range(30):
        router.record_outcome("tool_six_tokens", success=True, query=six_token_query)

    before = router.route(six_token_query, top_k=2, threshold=0.0)
    assert before[0].name == "tool_six_tokens" and before[0].score > 0.9

    router.decay(halflife_days=7.0, elapsed_days=30.0)
    after = router.route(six_token_query, top_k=2, threshold=0.0)
    assert all(cand.score <= 0.9 for cand in after), f"Stale pattern still > 0.9: {after}"
    assert "tool_six_tokens" not in router._learned_tokens


def test_state_file_size_pruning_and_load_latency_budget(tmp_path: Path) -> None:
    """Heavy outcome load stays <= 256 KB on disk and load() completes in <= 10 ms."""
    state_file = tmp_path / "heavy_state.json"
    router = SparseNeuralRouter(state_path=state_file, save_every=10_000)

    # Generate heavy state (> 256 KB raw before pruning): 400 tools x 64 unique tokens
    for tool_idx in range(400):
        tname = f"synthetic_tool_{tool_idx:04d}"
        tokens = " ".join(f"tok_{tool_idx}_{j:02d}_longtokenvalue" for j in range(64))
        router.record_outcome(tname, success=True, query=tokens, latency_ms=1.0)

    assert router.save() is True
    size_bytes = state_file.stat().st_size
    assert size_bytes <= 256 * 1024, f"State file exceeded 256 KB budget: {size_bytes} bytes"

    # Measure load() latency on a full 152-tool persisted state (<= 10 ms)
    full_state_file = tmp_path / "full_152_state.json"
    full_router = SparseNeuralRouter(state_path=full_state_file, save_every=10_000)
    for tool_idx in range(152):
        tname = f"repo_tool_{tool_idx:03d}"
        tokens = " ".join(f"tok_{tool_idx}_{j:02d}_val" for j in range(20))
        full_router.record_outcome(tname, success=True, query=tokens, latency_ms=1.0)
    assert full_router.save() is True

    timings_ms: list[float] = []
    for _ in range(5):
        reader = SparseNeuralRouter()
        t0 = time.perf_counter()
        ok = reader.load(full_state_file)
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
        assert ok is True
    assert min(timings_ms) <= 10.0, f"load() exceeded 10 ms budget: {timings_ms}"


def test_periodic_checkpoint_every_50_outcomes_is_atomic(tmp_path: Path, monkeypatch) -> None:
    """Checkpoint triggers automatically every 50 outcomes using atomic .tmp + os.replace."""
    state_file = tmp_path / "checkpoint.json"
    router = SparseNeuralRouter(state_path=state_file, save_every=50)
    router.index([
        PluginManifest(
            name="calculator",
            capabilities=("math.eval",),
            triggers=("calcola",),
            description="Calcoli",
        )
    ])

    replace_calls: list[tuple[Path, Path]] = []
    orig_replace = os.replace

    def _spy_replace(src, dst):
        replace_calls.append((Path(src), Path(dst)))
        return orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", _spy_replace)

    for _ in range(49):
        router.record_outcome("calculator", success=True, query="calcola 2+2")
    assert not state_file.exists()
    assert replace_calls == []

    # 50th outcome triggers atomic checkpoint
    router.record_outcome("calculator", success=True, query="calcola 2+2")
    assert state_file.is_file()
    assert len(replace_calls) == 1
    src_path, dst_path = replace_calls[0]
    assert src_path.suffix == ".tmp"
    assert dst_path == state_file
    assert not src_path.exists()

    data = json.loads(state_file.read_text(encoding="utf-8"))
    assert data["stats"]["calculator"]["successes"] == 50


def test_concurrent_save_stress_is_atomic_and_leaves_no_tmp_files(tmp_path: Path) -> None:
    """BUG 2 regression: 4 threads x 15 concurrent save() calls succeed 60/60 with no leftover .tmp."""
    import threading

    state_file = tmp_path / "concurrent_state.json"
    router = SparseNeuralRouter(state_path=state_file, save_every=10_000)
    router.index([
        PluginManifest(
            name="calculator",
            capabilities=("math.eval",),
            triggers=("calcola",),
            description="Calcoli matematici",
        )
    ])
    for i in range(10):
        router.record_outcome("calculator", success=True, query=f"calcola {i}", latency_ms=1.5)

    barrier = threading.Barrier(4)
    results: list[bool] = []
    errors: list[BaseException] = []
    res_lock = threading.Lock()

    def _worker() -> None:
        try:
            barrier.wait(timeout=5.0)
            for _ in range(15):
                ok = router.save()
                with res_lock:
                    results.append(ok)
        except BaseException as exc:  # pragma: no cover - surfaced by assert below
            with res_lock:
                errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15.0)

    assert errors == []
    assert len(results) == 60 and all(results), f"Failed concurrent save results: {results}"

    payload = json.loads(state_file.read_text(encoding="utf-8"))
    assert payload["version"] == 2
    assert payload["stats"]["calculator"]["successes"] == 10

    reader = SparseNeuralRouter()
    assert reader.load(state_file) is True
    leftover_tmp = list(tmp_path.glob("*.tmp*"))
    assert leftover_tmp == [], f"Leftover temp files found: {leftover_tmp}"

