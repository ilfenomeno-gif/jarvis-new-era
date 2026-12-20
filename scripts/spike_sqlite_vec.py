"""ADR-002 local spike script for sqlite-vec validation.

status: unverified (requires local execution in Windows .venv with sqlite-vec installed).
Does NOT execute PyInstaller; performs only a static check on jarvis.spec.py.
Outputs structured JSON to stdout.
"""
from __future__ import annotations

import json
import math
import random
import sqlite3
import statistics
import struct
import sys
import time
from pathlib import Path

DIM = 384          # aligned with ONNX MiniLM 384-dim embeddings
NUM_VECTORS = 10_000
NUM_QUERIES = 100
TOP_K = 5
T_MEM_LAT_P95_MS = 100.0  # Tabella §0 SSOT threshold


def _pack_f32(vec: list[float]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def _random_unit_vector(rng: random.Random, dim: int = DIM) -> list[float]:
    vec = [rng.gauss(0.0, 1.0) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_values) - 1)))
    idx = max(0, min(len(sorted_values) - 1, idx))
    return sorted_values[idx]


def _check_spec_static(repo_root: Path) -> tuple[bool, str]:
    spec_path = repo_root / "jarvis.spec.py"
    if not spec_path.is_file():
        return False, "jarvis.spec.py non trovato nella root del repository"
    text = spec_path.read_text(encoding="utf-8", errors="replace").lower()
    has_ref = ("sqlite_vec" in text) or ("sqlite-vec" in text)
    if has_ref:
        return True, "riferimento a sqlite-vec/sqlite_vec presente in jarvis.spec.py"
    return (
        False,
        "jarvis.spec.py non contiene riferimenti a sqlite_vec/sqlite-vec "
        "(aggiungere collect_binaries/binaries se si adotta Opzione B)",
    )


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    result: dict[str, object] = {
        "status": "unverified_until_local_run",
        "load_ok": False,
        "insert_ok": False,
        "benchmark_cold_ms": None,
        "benchmark_p50_ms": None,
        "benchmark_p95_ms": None,
        "benchmark_mean_ms": None,
        "spec_ok": False,
        "spec_note": "",
        "warning": None,
        "verdict": "fail",
    }

    # 4) Static check on jarvis.spec.py (does not require sqlite_vec or PyInstaller)
    spec_ok, spec_note = _check_spec_static(repo_root)
    result["spec_ok"] = spec_ok
    result["spec_note"] = spec_note

    # 1) Import sqlite_vec and verify extension load on Windows + Python
    try:
        import sqlite_vec  # type: ignore[import-not-found]
    except ImportError:
        result["error"] = "pip install sqlite-vec in .venv"
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1

    try:
        conn = sqlite3.connect(":memory:")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        vec_version = conn.execute("SELECT vec_version()").fetchone()[0]
        result["vec_version"] = str(vec_version)
        result["load_ok"] = True
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"caricamento estensione sqlite-vec fallito: {type(exc).__name__}: {exc}"
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1

    # 2) Create vec0 virtual table and insert 10,000 random 384-dim vectors
    rng = random.Random(42)
    try:
        conn.execute(f"CREATE VIRTUAL TABLE docs USING vec0(embedding float[{DIM}])")
        batch = [(i, _pack_f32(_random_unit_vector(rng))) for i in range(1, NUM_VECTORS + 1)]
        conn.executemany("INSERT INTO docs(rowid, embedding) VALUES (?, ?)", batch)
        conn.commit()
        count = conn.execute("SELECT count(*) FROM docs").fetchone()[0]
        result["insert_ok"] = count == NUM_VECTORS
        result["inserted_count"] = int(count)
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"creazione/inserimento vec0 fallito: {type(exc).__name__}: {exc}"
        print(json.dumps(result, indent=2, ensure_ascii=False))
        conn.close()
        return 1

    # 3) Benchmark KNN on 100 random queries vs T-MEM-LAT (<= 100 ms)
    try:
        cold_q = _pack_f32(_random_unit_vector(rng))
        tc0 = time.perf_counter()
        conn.execute(
            "SELECT rowid, distance FROM docs WHERE embedding MATCH ? ORDER BY distance LIMIT ?",
            (cold_q, TOP_K),
        ).fetchall()
        cold_ms = (time.perf_counter() - tc0) * 1000.0

        latencies_ms: list[float] = []
        for _ in range(NUM_QUERIES):
            q = _pack_f32(_random_unit_vector(rng))
            t0 = time.perf_counter()
            conn.execute(
                "SELECT rowid, distance FROM docs WHERE embedding MATCH ? ORDER BY distance LIMIT ?",
                (q, TOP_K),
            ).fetchall()
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        latencies_sorted = sorted(latencies_ms)
        p50 = _percentile(latencies_sorted, 50.0)
        p95 = _percentile(latencies_sorted, 95.0)
        mean = statistics.fmean(latencies_sorted)

        result["benchmark_cold_ms"] = round(cold_ms, 3)
        result["benchmark_p50_ms"] = round(p50, 3)
        result["benchmark_p95_ms"] = round(p95, 3)
        result["benchmark_mean_ms"] = round(mean, 3)
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"benchmark KNN fallito: {type(exc).__name__}: {exc}"
        print(json.dumps(result, indent=2, ensure_ascii=False))
        conn.close()
        return 1
    finally:
        conn.close()

    p95_val = float(result["benchmark_p95_ms"])  # type: ignore[arg-type]
    passed = bool(
        result["load_ok"]
        and result["insert_ok"]
        and (p95_val <= T_MEM_LAT_P95_MS)
    )
    if passed and not result["spec_ok"]:
        result["warning"] = (
            "sqlite-vec funziona; aggiunta a jarvis.spec.py è step di implementazione "
            "di Opzione B, non blocker della scelta."
        )
    result["verdict"] = "pass" if passed else "fail"
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
