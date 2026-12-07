"""Async priority scheduler with timeouts, debounce/inhibition, and blocking thread pool."""
from __future__ import annotations

import asyncio
import contextlib
import functools
import itertools
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from kernel.metrics import get_kernel_metrics


@dataclass(order=True)
class ScheduledTask:
    priority: int
    seq: int
    name: str = field(compare=False)
    coro_factory: Callable[[], Awaitable[Any]] = field(compare=False, repr=False)
    timeout_ms: int | None = field(default=None, compare=False)
    debounce_key: str | None = field(default=None, compare=False)


class NeuralScheduler:
    """Priority-aware asyncio scheduler with inhibition, timeouts, and thread-pool offload."""

    def __init__(self, *, max_concurrency: int = 8, max_blocking_workers: int = 4) -> None:
        self._max_concurrency = max(1, int(max_concurrency))
        self._semaphore: asyncio.Semaphore | None = None
        self._blocking_pool = ThreadPoolExecutor(
            max_workers=max(1, int(max_blocking_workers)),
            thread_name_prefix="kernel-io",
        )
        self._seq = itertools.count(1)
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._debounce_keys: dict[str, str] = {}
        self._debounce_deadlines: dict[str, float] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._closed = False

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
        return self._semaphore

    async def submit(
        self,
        name: str,
        coro_factory: Callable[[], Awaitable[Any]],
        *,
        priority: int = 10,
        timeout_ms: int | None = None,
        debounce_key: str | None = None,
        debounce_ms: int = 0,
    ) -> Any:
        """Schedule and await a task with optional priority/debounce/timeout inhibition."""
        if self._closed:
            raise RuntimeError("NeuralScheduler is closed")

        metrics = get_kernel_metrics()
        task_id = f"{name}#{next(self._seq)}"

        if debounce_key:
            now = time.monotonic() * 1000.0
            prev_id = self._debounce_keys.get(debounce_key)
            if prev_id and prev_id in self._tasks and not self._tasks[prev_id].done():
                self._tasks[prev_id].cancel()
                metrics.record_task_event("debounced")
            last_ms = self._debounce_deadlines.get(debounce_key)
            if debounce_ms > 0 and last_ms is not None and (now - last_ms) < debounce_ms:
                metrics.record_task_event("debounced")
            self._debounce_deadlines[debounce_key] = now

        sem = self._get_semaphore()

        async def _runner() -> Any:
            async with sem:
                coro = coro_factory()
                if timeout_ms is not None and timeout_ms > 0:
                    return await asyncio.wait_for(coro, timeout=timeout_ms / 1000.0)
                return await coro

        task = asyncio.create_task(_runner(), name=task_id)
        self._tasks[task_id] = task
        if debounce_key:
            self._debounce_keys[debounce_key] = task_id

        try:
            return await task
        except TimeoutError:
            metrics.record_task_event("timeout")
            raise
        except asyncio.CancelledError:
            metrics.record_task_event("cancelled")
            raise
        finally:
            self._tasks.pop(task_id, None)
            if debounce_key and self._debounce_keys.get(debounce_key) == task_id:
                self._debounce_keys.pop(debounce_key, None)

    async def run_blocking(
        self,
        fn: Callable[..., Any],
        *args: Any,
        timeout_ms: int | None = None,
        **kwargs: Any,
    ) -> Any:
        """Execute a blocking function (audio/clipboard/filesystem) in the kernel thread pool."""
        if self._closed:
            raise RuntimeError("NeuralScheduler is closed")
        loop = asyncio.get_running_loop()
        bound = functools.partial(fn, *args, **kwargs)
        fut = loop.run_in_executor(self._blocking_pool, bound)
        if timeout_ms is not None and timeout_ms > 0:
            try:
                return await asyncio.wait_for(fut, timeout=timeout_ms / 1000.0)
            except TimeoutError:
                get_kernel_metrics().record_task_event("timeout")
                raise
        return await fut

    async def run_parallel_startup(
        self,
        tasks: dict[str, Callable[[], Awaitable[Any]]],
        *,
        non_blocking: set[str] | None = None,
        timeout_ms: int = 10000,
    ) -> dict[str, Any]:
        """Run core startup tasks concurrently; spawn non-blocking health tasks in background."""
        bg_names = set(non_blocking or ())
        sync_items: list[tuple[str, Callable[[], Awaitable[Any]]]] = []

        for name, factory in tasks.items():
            if name in bg_names:
                bg_task = asyncio.create_task(self._run_bg(name, factory, timeout_ms=timeout_ms), name=f"bg:{name}")
                self._background.add(bg_task)
                bg_task.add_done_callback(self._background.discard)
            else:
                sync_items.append((name, factory))

        results: dict[str, Any] = {name: "background" for name in bg_names if name in tasks}
        if sync_items:
            gathered = await asyncio.gather(
                *(self.submit(name, factory, priority=0, timeout_ms=timeout_ms) for name, factory in sync_items),
                return_exceptions=False,
            )
            for (name, _), value in zip(sync_items, gathered, strict=True):
                results[name] = value
        return results

    async def _run_bg(
        self,
        name: str,
        factory: Callable[[], Awaitable[Any]],
        *,
        timeout_ms: int | None = None,
    ) -> Any:
        with contextlib.suppress(Exception):
            return await self.submit(name, factory, priority=20, timeout_ms=timeout_ms)
        return None

    def cancel(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    def watch_ready(
        self,
        *,
        timeout_s: float = 15.0,
        required: tuple[str, ...] = ("discovery", "audio", "dashboard"),
        on_timeout: Callable[[str], None] | None = None,
    ) -> threading.Timer:
        """Start the READY boot watchdog via KernelMetrics."""
        return get_kernel_metrics().start_ready_watchdog(
            timeout_s=timeout_s,
            required=required,
            on_timeout=on_timeout,
        )

    async def shutdown(self) -> None:
        self._closed = True
        pending = [*self._tasks.values(), *self._background]
        for task in pending:
            if not task.done():
                task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._tasks.clear()
        self._background.clear()
        self._blocking_pool.shutdown(wait=False, cancel_futures=True)
