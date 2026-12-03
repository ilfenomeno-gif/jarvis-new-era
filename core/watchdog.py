"""Health monitoring for subprocesses explicitly owned by Jarvis."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _WatchedProcess:
    is_healthy: Callable[[], bool]
    recover: Callable[[], None]
    consecutive_failures: int = 0
    next_retry_at: float = 0.0
    tripped: bool = False
    restarts: int = 0


class ProcessWatchdog:
    def __init__(
        self,
        *,
        interval: float = 5.0,
        max_consecutive_restarts: int = 5,
        backoff_base: float = 0.0,
        max_backoff: float = 60.0,
        logger: Callable[[str], None] | None = None,
    ) -> None:
        if interval <= 0:
            raise ValueError("Watchdog interval must be positive.")
        if max_consecutive_restarts < 1:
            raise ValueError("max_consecutive_restarts must be at least 1.")
        if backoff_base < 0 or max_backoff < 0:
            raise ValueError("Backoff values must be non-negative.")
        self._interval = interval
        self._max_consecutive_restarts = max_consecutive_restarts
        self._backoff_base = backoff_base
        self._max_backoff = max_backoff
        self._logger = logger or (lambda _message: None)
        self._entries: dict[str, _WatchedProcess] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def register(
        self,
        name: str,
        is_healthy: Callable[[], bool],
        recover: Callable[[], None],
    ) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("A watchdog process name is required.")
        with self._lock:
            if clean_name in self._entries:
                raise ValueError(f"Watchdog process {clean_name!r} is already registered.")
            self._entries[clean_name] = _WatchedProcess(
                is_healthy=is_healthy,
                recover=recover,
            )

    def unregister(self, name: str) -> bool:
        with self._lock:
            return self._entries.pop(name.strip(), None) is not None

    def status(self) -> dict[str, dict[str, object]]:
        with self._lock:
            return {
                name: {
                    "consecutive_failures": entry.consecutive_failures,
                    "tripped": entry.tripped,
                    "restarts": entry.restarts,
                }
                for name, entry in self._entries.items()
            }

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="jarvis-process-watchdog",
                daemon=True,
            )
            self._thread.start()

    def _compute_backoff(self, failures: int) -> float:
        base = self._backoff_base if self._backoff_base > 0 else self._interval
        return min(self._max_backoff, base * (2 ** max(0, failures - 1)))

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            with self._lock:
                items = tuple(self._entries.items())
            for name, entry in items:
                if self._stop.is_set():
                    return
                try:
                    healthy = entry.is_healthy()
                except Exception as exc:
                    self._logger(
                        f"[WATCHDOG] Health check failed for {name}: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    continue
                if healthy:
                    with self._lock:
                        entry.consecutive_failures = 0
                        entry.next_retry_at = 0.0
                        entry.tripped = False
                    continue

                now = time.monotonic()
                with self._lock:
                    if entry.tripped or now < entry.next_retry_at:
                        continue
                    if entry.consecutive_failures >= self._max_consecutive_restarts:
                        entry.tripped = True
                        self._logger(
                            f"[WATCHDOG] Circuit breaker tripped for {name} after "
                            f"{entry.consecutive_failures} failed restarts."
                        )
                        continue
                    entry.consecutive_failures += 1
                    entry.restarts += 1
                    delay = self._compute_backoff(entry.consecutive_failures)
                    entry.next_retry_at = now + delay

                self._logger(
                    f"[WATCHDOG] Owned process {name} stopped; restarting it."
                )
                try:
                    entry.recover()
                except Exception as exc:
                    self._logger(
                        f"[WATCHDOG] Recovery failed for {name}: "
                        f"{type(exc).__name__}: {exc}"
                    )

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.0, timeout))
        with self._lock:
            if self._thread is thread and (thread is None or not thread.is_alive()):
                self._thread = None
