"""Thread-safe neural kernel telemetry: discovery vs audio/dashboard/gev/READY phases & watchdog."""
from __future__ import annotations

import contextlib
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class KernelMetrics:
    boot_started_at: float = field(default_factory=time.perf_counter)
    boot_ready_ms: float = 0.0
    discovery_ms: float | None = None
    audio_ready_ms: float | None = None
    dashboard_ready_ms: float | None = None
    gev_ready_ms: float | None = None
    system_ready_ms: float | None = None
    ready_timed_out: bool = False
    ready_timeout_pending: tuple[str, ...] = ()
    actions_discovered: int = 0
    actions_imported_at_boot: int = 0
    plugins_discovered: int = 0
    plugins_imported_at_boot: int = 0
    registry_cache_hits: int = 0
    registry_cache_misses: int = 0
    commands_total: int = 0
    commands_resolved_without_llm: int = 0
    router_cache_hits: int = 0
    router_cache_misses: int = 0
    memory_cache_hits: int = 0
    memory_cache_misses: int = 0
    tasks_timed_out: int = 0
    tasks_cancelled: int = 0
    tasks_debounced: int = 0
    precision_at_k: float = 0.0
    false_positive_rate: float = 0.0
    prefetch_attempts: int = 0
    prefetch_hits: int = 0
    bandit_explore_count: int = 0
    bandit_exploit_count: int = 0

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._latencies_ms: deque[float] = deque(maxlen=200)
        self._ready_callbacks: list[Callable[[str], None]] = []
        self._watchdog_timer: threading.Timer | None = None
        self._failed_phases: dict[str, str] = {}
        self._prefetched_tools: dict[str, dict[str, Any]] = {}
        self._tool_import_costs: dict[str, float] = {}
        self._tool_stats: dict[str, dict[str, Any]] = {}

    def mark_boot_started(self) -> None:
        with self._lock:
            self._cancel_watchdog_locked()
            self.boot_started_at = time.perf_counter()
            self.boot_ready_ms = 0.0
            self.discovery_ms = None
            self.audio_ready_ms = None
            self.dashboard_ready_ms = None
            self.gev_ready_ms = None
            self.system_ready_ms = None
            self.ready_timed_out = False
            self.ready_timeout_pending = ()
            self._failed_phases.clear()

    def _cancel_watchdog_locked(self) -> None:
        if self._watchdog_timer is not None:
            self._watchdog_timer.cancel()
            self._watchdog_timer = None

    def cancel_watchdog(self) -> None:
        with self._lock:
            self._cancel_watchdog_locked()

    def register_ready_callback(self, cb: Callable[[str], None]) -> Callable[[], None]:
        with self._lock:
            if cb not in self._ready_callbacks:
                self._ready_callbacks.append(cb)

        def _unregister() -> None:
            with self._lock:
                if cb in self._ready_callbacks:
                    self._ready_callbacks.remove(cb)

        return _unregister

    _CRITICAL_PHASES = frozenset({"discovery", "audio"})

    def mark_phase(self, phase: str) -> float:
        """Alias for mark_phase_ready(phase)."""
        return self.mark_phase_ready(phase)

    def mark_ready(self) -> float:
        """Alias for mark_phase_ready('ready')."""
        return self.mark_phase_ready("ready")

    def mark_phase_failed(self, phase: str, reason: str = "") -> None:
        """Record a phase failure or disabled optional service cleanly."""
        key = str(phase or "").strip().casefold()
        if not key:
            return
        with self._lock:
            self._failed_phases[key] = str(reason or "failed")

    def mark_phase_ready(self, phase: str) -> float:
        """Record phase completion once (idempotent); subsequent calls keep the first timing."""
        elapsed = round((time.perf_counter() - self.boot_started_at) * 1000.0, 2)
        key = str(phase or "").strip().casefold()
        emit_summary: str | None = None
        callbacks: list[Callable[[str], None]] = []
        result = elapsed

        with self._lock:
            if key == "discovery":
                self._failed_phases.pop("discovery", None)
                if self.discovery_ms is None:
                    self.discovery_ms = elapsed
                    self.boot_ready_ms = elapsed
                result = self.discovery_ms
            elif key == "audio":
                self._failed_phases.pop("audio", None)
                if self.audio_ready_ms is None:
                    self.audio_ready_ms = elapsed
                result = self.audio_ready_ms
            elif key == "dashboard":
                self._failed_phases.pop("dashboard", None)
                if self.dashboard_ready_ms is None:
                    self.dashboard_ready_ms = elapsed
                result = self.dashboard_ready_ms
            elif key == "gev":
                self._failed_phases.pop("gev", None)
                if self.gev_ready_ms is None:
                    self.gev_ready_ms = elapsed
                result = self.gev_ready_ms
            elif key in {"ready", "system"}:
                if any(crit in self._failed_phases for crit in self._CRITICAL_PHASES):
                    return self.system_ready_ms if self.system_ready_ms is not None else 0.0
                if self.system_ready_ms is None:
                    self.system_ready_ms = elapsed
                    self._cancel_watchdog_locked()
                    emit_summary = self._format_boot_summary_locked()
                    callbacks = list(self._ready_callbacks)
                result = self.system_ready_ms

        if emit_summary is not None:
            for cb in callbacks:
                with contextlib.suppress(Exception):
                    cb(emit_summary)
        return result

    def mark_ready_if_complete(
        self,
        *,
        required: tuple[str, ...] = ("discovery", "audio", "dashboard"),
    ) -> float | None:
        """Finalize READY idempotently once all required phases have completed (optional failed phases do not deadlock)."""
        with self._lock:
            if self.system_ready_ms is not None:
                return self.system_ready_ms
            phase_map = {
                "discovery": self.discovery_ms,
                "audio": self.audio_ready_ms,
                "dashboard": self.dashboard_ready_ms,
                "gev": self.gev_ready_ms,
            }
            for name in required:
                if name in self._failed_phases:
                    if name in self._CRITICAL_PHASES:
                        return None
                    # Optional phase (e.g. dashboard) failed/disabled: does not deadlock startup
                    continue
                if phase_map.get(name) is None:
                    return None
        return self.mark_phase_ready("ready")

    def start_ready_watchdog(
        self,
        *,
        timeout_s: float = 15.0,
        required: tuple[str, ...] = ("discovery", "audio", "dashboard"),
        on_timeout: Callable[[str], None] | None = None,
    ) -> threading.Timer:
        """Emit an honest timeout marker if critical startup phases haven't completed in time."""
        delay = max(0.01, float(timeout_s))

        def _fire() -> None:
            msg: str | None = None
            with self._lock:
                if self.system_ready_ms is not None:
                    return
                phase_map = {
                    "discovery": self.discovery_ms,
                    "audio": self.audio_ready_ms,
                    "dashboard": self.dashboard_ready_ms,
                    "gev": self.gev_ready_ms,
                }
                pending = tuple(
                    name
                    for name in required
                    if phase_map.get(name) is None
                    and (name not in self._failed_phases or name in self._CRITICAL_PHASES)
                )
                self.ready_timed_out = True
                self.ready_timeout_pending = pending
                self._watchdog_timer = None
                msg = f"[KERNEL BOOT] READY=timeout (pending: {', '.join(pending) or 'unknown'})"
            if msg and on_timeout is not None:
                with contextlib.suppress(Exception):
                    on_timeout(msg)

        with self._lock:
            self._cancel_watchdog_locked()
            timer = threading.Timer(delay, _fire)
            timer.daemon = True
            timer.name = "kernel-ready-watchdog"
            self._watchdog_timer = timer
            timer.start()
            return timer

    def mark_boot_ready(self) -> float:
        return self.mark_phase_ready("discovery")

    def record_discovery(
        self,
        *,
        kind: str,
        discovered: int,
        imported_at_boot: int,
        cache_hits: int = 0,
        cache_misses: int = 0,
    ) -> None:
        with self._lock:
            if kind == "actions":
                self.actions_discovered = int(discovered)
                self.actions_imported_at_boot = int(imported_at_boot)
            elif kind == "plugins":
                self.plugins_discovered = int(discovered)
                self.plugins_imported_at_boot = int(imported_at_boot)
            self.registry_cache_hits += max(0, int(cache_hits))
            self.registry_cache_misses += max(0, int(cache_misses))

    def record_command(self, latency_ms: float, *, resolved_without_llm: bool = False) -> None:
        with self._lock:
            self.commands_total += 1
            if resolved_without_llm:
                self.commands_resolved_without_llm += 1
            self._latencies_ms.append(max(0.0, float(latency_ms)))

    def record_router_cache(self, *, hit: bool) -> None:
        with self._lock:
            if hit:
                self.router_cache_hits += 1
            else:
                self.router_cache_misses += 1

    def record_memory_cache(self, *, hit: bool) -> None:
        with self._lock:
            if hit:
                self.memory_cache_hits += 1
            else:
                self.memory_cache_misses += 1

    def record_task_event(self, event: str) -> None:
        with self._lock:
            if event == "timeout":
                self.tasks_timed_out += 1
            elif event == "cancelled":
                self.tasks_cancelled += 1
            elif event == "debounced":
                self.tasks_debounced += 1

    def record_routing_eval(self, *, precision_at_k: float, false_positive_rate: float) -> None:
        with self._lock:
            self.precision_at_k = round(max(0.0, min(1.0, float(precision_at_k))), 4)
            self.false_positive_rate = round(max(0.0, min(1.0, float(false_positive_rate))), 4)

    def record_prefetch(self, tool_name: str, *, cost_ms: float, hit: bool = False) -> None:
        key = str(tool_name or "").strip()
        if not key:
            return
        cost = max(0.0, float(cost_ms))
        with self._lock:
            entry = self._prefetched_tools.get(key)
            if entry is None:
                self._prefetched_tools[key] = {"cost_ms": cost, "used": bool(hit)}
                self.prefetch_attempts += 1
                if hit:
                    self.prefetch_hits += 1
            else:
                if entry["cost_ms"] <= 0.0 and cost > 0.0:
                    entry["cost_ms"] = cost
                if hit and not entry["used"]:
                    entry["used"] = True
                    self.prefetch_hits += 1

    def mark_prefetch_used(self, tool_name: str) -> None:
        key = str(tool_name or "").strip()
        if not key:
            return
        with self._lock:
            entry = self._prefetched_tools.get(key)
            if entry is not None and not entry["used"]:
                entry["used"] = True
                self.prefetch_hits += 1

    def record_tool_import(self, tool_name: str, cost_ms: float) -> None:
        key = str(tool_name or "").strip()
        if not key:
            return
        cost = round(max(0.0, float(cost_ms)), 3)
        with self._lock:
            self._tool_import_costs[key] = cost

    def record_bandit_decision(self, *, explored: bool) -> None:
        with self._lock:
            if explored:
                self.bandit_explore_count += 1
            else:
                self.bandit_exploit_count += 1

    def record_tool_outcome(
        self,
        tool_name: str,
        *,
        success: bool,
        latency_ms: float | None = None,
    ) -> None:
        key = str(tool_name or "").strip()
        if not key:
            return
        lat = max(0.0, float(latency_ms)) if latency_ms is not None else None
        with self._lock:
            st = self._tool_stats.setdefault(
                key,
                {
                    "successes": 0,
                    "failures": 0,
                    "latency_sum_ms": 0.0,
                    "latency_count": 0,
                },
            )
            if success:
                st["successes"] += 1
            else:
                st["failures"] += 1
            if lat is not None:
                st["latency_sum_ms"] += lat
                st["latency_count"] += 1

    @staticmethod
    def _rate(hits: int, misses: int) -> float:
        total = hits + misses
        return round(hits / total, 4) if total > 0 else 0.0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            lats = list(self._latencies_ms)
            avg_lat = round(sum(lats) / len(lats), 2) if lats else 0.0
            non_llm_rate = (
                round(self.commands_resolved_without_llm / self.commands_total, 4)
                if self.commands_total > 0
                else 0.0
            )
            prefetch_hit_ratio = (
                round(self.prefetch_hits / self.prefetch_attempts, 4)
                if self.prefetch_attempts > 0
                else 0.0
            )
            prefetch_wasted_ms = round(
                sum(entry["cost_ms"] for entry in self._prefetched_tools.values() if not entry["used"]),
                3,
            )
            tool_stats_out: dict[str, dict[str, Any]] = {}
            for name, st in self._tool_stats.items():
                succ = int(st["successes"])
                fail = int(st["failures"])
                total = succ + fail
                lcount = int(st["latency_count"])
                row: dict[str, Any] = {
                    "successes": succ,
                    "failures": fail,
                    "trials": total,
                    "success_rate": round(succ / total, 4) if total > 0 else 0.0,
                    "avg_latency_ms": round(st["latency_sum_ms"] / lcount, 3) if lcount > 0 else 0.0,
                }
                if name in self._tool_import_costs:
                    row["import_cost_ms"] = self._tool_import_costs[name]
                tool_stats_out[name] = row

            return {
                "boot_ready_ms": self.boot_ready_ms,
                "discovery_ms": self.discovery_ms,
                "audio_ready_ms": self.audio_ready_ms,
                "dashboard_ready_ms": self.dashboard_ready_ms,
                "gev_ready_ms": self.gev_ready_ms,
                "system_ready_ms": self.system_ready_ms,
                "ready_timed_out": self.ready_timed_out,
                "ready_timeout_pending": list(self.ready_timeout_pending),
                "actions_discovered": self.actions_discovered,
                "actions_imported_at_boot": self.actions_imported_at_boot,
                "plugins_discovered": self.plugins_discovered,
                "plugins_imported_at_boot": self.plugins_imported_at_boot,
                "registry_cache_hits": self.registry_cache_hits,
                "registry_cache_misses": self.registry_cache_misses,
                "registry_cache_hit_rate": self._rate(self.registry_cache_hits, self.registry_cache_misses),
                "commands_total": self.commands_total,
                "commands_resolved_without_llm": self.commands_resolved_without_llm,
                "non_llm_resolution_rate": non_llm_rate,
                "avg_command_latency_ms": avg_lat,
                "router_cache_hits": self.router_cache_hits,
                "router_cache_misses": self.router_cache_misses,
                "router_cache_hit_rate": self._rate(self.router_cache_hits, self.router_cache_misses),
                "memory_cache_hits": self.memory_cache_hits,
                "memory_cache_misses": self.memory_cache_misses,
                "memory_cache_hit_rate": self._rate(self.memory_cache_hits, self.memory_cache_misses),
                "tasks_timed_out": self.tasks_timed_out,
                "tasks_cancelled": self.tasks_cancelled,
                "tasks_debounced": self.tasks_debounced,
                "precision_at_k": self.precision_at_k,
                "false_positive_rate": self.false_positive_rate,
                "prefetch_attempts": self.prefetch_attempts,
                "prefetch_hits": self.prefetch_hits,
                "prefetch_hit_ratio": prefetch_hit_ratio,
                "prefetch_wasted_ms": prefetch_wasted_ms,
                "bandit_explore_count": self.bandit_explore_count,
                "bandit_exploit_count": self.bandit_exploit_count,
                "tool_stats": tool_stats_out,
            }

    @staticmethod
    def _fmt_ms(val: float | None, fallback: str = "pending") -> str:
        return f"{val:.1f}ms" if val is not None else fallback

    def _format_boot_summary_locked(self) -> str:
        disc = self.discovery_ms if self.discovery_ms is not None else self.boot_ready_ms
        total_cache = self.registry_cache_hits + self.registry_cache_misses
        ready_str = (
            f"timeout({','.join(self.ready_timeout_pending)})"
            if self.ready_timed_out and self.system_ready_ms is None
            else self._fmt_ms(self.system_ready_ms)
        )
        audio_fb = "failed" if "audio" in self._failed_phases else "pending"
        dash_fb = "failed" if "dashboard" in self._failed_phases else "pending"
        gev_fb = "failed" if "gev" in self._failed_phases else "bg"
        return (
            f"[KERNEL BOOT] discovery={disc:.1f}ms | "
            f"audio={self._fmt_ms(self.audio_ready_ms, audio_fb)} | "
            f"dashboard={self._fmt_ms(self.dashboard_ready_ms, dash_fb)} | "
            f"gev={self._fmt_ms(self.gev_ready_ms, gev_fb)} | "
            f"READY={ready_str} | "
            f"actions={self.actions_discovered} (eager={self.actions_imported_at_boot}) | "
            f"plugins={self.plugins_discovered} (eager={self.plugins_imported_at_boot}) | "
            f"cache={self.registry_cache_hits}/{total_cache}"
        )

    def format_boot_summary(self) -> str:
        with self._lock:
            return self._format_boot_summary_locked()


_METRICS_LOCK = threading.Lock()
_METRICS: KernelMetrics | None = None


def get_kernel_metrics() -> KernelMetrics:
    global _METRICS
    with _METRICS_LOCK:
        if _METRICS is None:
            _METRICS = KernelMetrics()
        return _METRICS


def reset_kernel_metrics() -> KernelMetrics:
    global _METRICS
    with _METRICS_LOCK:
        if _METRICS is not None:
            _METRICS.cancel_watchdog()
        _METRICS = KernelMetrics()
        return _METRICS
