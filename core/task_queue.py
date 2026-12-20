"""Central FIFO queue for Jarvis background jobs (swarm runs, plugin creation, memory indexing...).

Every asynchronous task goes through ``BackgroundJobManager``: jobs wait in arrival order and at most
``MAX_WORKERS`` run at the same time. Each job exposes ``id``, ``name``, ``status`` (pending, running,
completed, failed, cancelled), ``start_time``, ``end_time``, ``progress`` (0-100) and ``current_step``,
so the HUD and Gemini Live can show/tell what is queued, running and finished.

A job function reports progress with :func:`report_progress` and may call :func:`check_cancelled`; both
work without a job handle because the running job is bound to its worker thread. Python cannot kill a
thread, so cancelling a running job is cooperative (an optional ``on_cancel`` hook, e.g. ``Supervisor.stop``,
asks it to wind down) and a job that exceeds its ``timeout`` is marked failed and releases its slot at once.
"""
from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from collections.abc import Callable

MAX_WORKERS = 2
MAX_FINISHED_KEPT = 50

PENDING, RUNNING, COMPLETED, FAILED, CANCELLED = "pending", "running", "completed", "failed", "cancelled"
ACTIVE_STATES = (PENDING, RUNNING)
FINISHED_STATES = (COMPLETED, FAILED, CANCELLED)

_local = threading.local()
_clock: Callable[[], float] = time.time


class JobCancelled(Exception):
    """Raised by :func:`check_cancelled` inside a job whose cancellation was requested."""


class Job:
    """One queued unit of work. Fields are plain attributes; mutations happen under the manager lock."""

    def __init__(self, job_id: str, name: str, func: Callable, args: tuple, *, kind: str, key: str,
                 timeout: float | None, on_cancel: Callable[[], object] | None,
                 progress_source: Callable[[], dict] | None) -> None:
        self.id = job_id
        self.name = name
        self.kind = kind
        self.key = key
        self.status = PENDING
        self.enqueued_at = _clock()
        self.start_time: float | None = None
        self.end_time: float | None = None
        self.progress = 0
        self.current_step = ""
        self.result = None
        self.error: str | None = None
        self.output: str | None = None  # file produced by the job (report, docs...), shown as a link by the UI
        self.timeout = timeout
        self.timed_out = False
        self.thread: threading.Thread | None = None
        self._func, self._args = func, args
        self._on_cancel = on_cancel
        self._progress_source = progress_source
        self._cancel = threading.Event()
        self._done = threading.Event()
        self._outcome_ok: bool | None = None  # set by mark_job(ok=False) for runs that "return" a failure

    # -- thread-like handle (keeps ``subagents._RUNS`` consumers working) ---------------------------
    def is_alive(self) -> bool:
        return self.status in ACTIVE_STATES

    def join(self, timeout: float | None = None) -> None:
        self._done.wait(timeout)

    def wait(self, timeout: float | None = None) -> bool:
        return self._done.wait(timeout)

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    @property
    def finished(self) -> bool:
        return self.status in FINISHED_STATES

    def elapsed(self, now: float | None = None) -> float:
        """Seconds spent running (0 while still queued)."""
        if self.start_time is None:
            return 0.0
        end = self.end_time if self.end_time is not None else (now if now is not None else _clock())
        return max(0.0, end - self.start_time)

    def waited(self, now: float | None = None) -> float:
        start = self.start_time if self.start_time is not None else (now if now is not None else _clock())
        return max(0.0, start - self.enqueued_at)

    def to_dict(self) -> dict:
        progress, step, extra = self.progress, self.current_step, {}
        if self.status == RUNNING and self._progress_source is not None:
            try:  # a live source (e.g. the swarm plan) is the truth while running; a broken one never breaks the UI
                live = self._progress_source() or {}
                progress = live.get("progress", progress)
                step = live.get("current_step") or step
                extra = dict(live.get("extra") or {})
            except Exception:  # noqa: BLE001
                pass
        if self.status == PENDING:
            step = step or "In attesa"
        elif self.status == RUNNING and self._cancel.is_set():
            step = "Annullamento in corso…"
        try:
            progress = max(0, min(100, int(round(float(progress)))))
        except (TypeError, ValueError):
            progress = 0
        return {
            **extra,
            "id": self.id, "job_id": self.id, "key": self.key, "name": self.name, "kind": self.kind,
            "status": self.status, "start_time": self.start_time, "end_time": self.end_time,
            "enqueued_at": self.enqueued_at, "elapsed": round(self.elapsed(), 1), "progress": progress,
            "current_step": step, "output": self.output, "error": self.error,
            "cancel_requested": self._cancel.is_set(), "timed_out": self.timed_out,
        }


class BackgroundJobManager:
    """FIFO queue + bounded worker pool. Use :meth:`instance` for the process-wide queue."""

    _instance: BackgroundJobManager | None = None
    _instance_lock = threading.Lock()

    def __init__(self, max_workers: int = MAX_WORKERS, max_finished: int = MAX_FINISHED_KEPT) -> None:
        self.max_workers = max(1, int(max_workers))
        self.max_finished = max(1, int(max_finished))
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._queue: deque[Job] = deque()
        self._running: set[str] = set()
        self._seq = itertools.count(1)
        self._closed = False

    # -- singleton ------------------------------------------------------------------------------------
    @classmethod
    def instance(cls) -> BackgroundJobManager:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Drop the process-wide queue (tests): queued jobs are cancelled, running ones asked to stop."""
        with cls._instance_lock:
            old, cls._instance = cls._instance, None
        if old is not None:
            old.shutdown()

    # -- public API -----------------------------------------------------------------------------------
    def enqueue(self, name: str, func: Callable, *args, kind: str = "task", key: str | None = None,
                timeout: float | None = None, on_cancel: Callable[[], object] | None = None,
                progress_source: Callable[[], dict] | None = None, unique: bool = False) -> Job:
        """Queue ``func(*args)``. With ``unique`` an already queued/running job with the same ``key`` is returned instead."""
        with self._lock:
            if unique and key:
                existing = self._latest_by_key(key, active_only=True)
                if existing is not None:
                    return existing
            job_id = f"job-{next(self._seq)}"
            job = Job(job_id, str(name), func, args, kind=kind, key=str(key or job_id), timeout=timeout,
                      on_cancel=on_cancel, progress_source=progress_source)
            self._jobs[job_id] = job
            if self._closed:
                self._settle(job, CANCELLED, error="queue is shut down")
                return job
            self._queue.append(job)
            self._pump()
            return job

    def get_all_jobs(self) -> list[Job]:
        with self._lock:
            return list(self._jobs.values())

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(str(job_id))

    def find(self, key: str) -> Job | None:
        """The most recent job registered under ``key`` (e.g. a swarm project name)."""
        with self._lock:
            return self._latest_by_key(str(key))

    def cancel_job(self, ref: str) -> bool:
        """Cancel by job id or key. A queued job is dropped at once; a running one is asked to stop."""
        with self._lock:
            job = self._jobs.get(str(ref)) or self._latest_by_key(str(ref), active_only=True)
            if job is None or job.finished:
                return False
            if job.status == PENDING:
                try:
                    self._queue.remove(job)
                except ValueError:
                    pass
                self._settle(job, CANCELLED, error="cancelled before it started")
                return True
            self._request_stop(job)
        return True

    def snapshot(self) -> dict:
        """Counts plus every job as a dict (queue order), for the HUD and the voice tool."""
        with self._lock:
            jobs = list(self._jobs.values())
        items = [j.to_dict() for j in jobs]
        return {
            "ok": True,
            "pending": sum(1 for j in items if j["status"] == PENDING),
            "running": sum(1 for j in items if j["status"] == RUNNING),
            "finished": sum(1 for j in items if j["status"] in FINISHED_STATES),
            "jobs": items,
        }

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for job in list(self._queue):
                self._queue.remove(job)
                self._settle(job, CANCELLED, error="queue is shut down")
            for job_id in list(self._running):
                job = self._jobs.get(job_id)
                if job is not None:
                    self._request_stop(job)

    # -- internals (callers hold the lock) --------------------------------------------------------------
    def _latest_by_key(self, key: str, active_only: bool = False) -> Job | None:
        for job in reversed(list(self._jobs.values())):
            if job.key == key and (job.is_alive() or not active_only):
                return job
        return None

    def _request_stop(self, job: Job) -> None:
        job._cancel.set()
        hook = job._on_cancel
        if hook is not None:
            try:
                hook()
            except Exception:  # noqa: BLE001 - a broken stop hook must not break the queue
                pass

    def _pump(self) -> None:
        while self._queue and len(self._running) < self.max_workers:
            job = self._queue.popleft()
            if job.status != PENDING:
                continue
            job.status = RUNNING
            job.start_time = _clock()
            self._running.add(job.id)
            job.thread = threading.Thread(target=self._run_job, args=(job,), name=f"job-{job.id}-{job.kind}", daemon=True)
            job.thread.start()

    def _settle(self, job: Job, status: str, error: str | None = None) -> None:
        job.status = status
        if error and not job.error:
            job.error = error
        job.end_time = _clock()
        if status == COMPLETED:
            job.progress = 100
        self._running.discard(job.id)
        job._done.set()
        self._trim()

    def _trim(self) -> None:
        finished = [j for j in self._jobs.values() if j.finished]
        for job in finished[:max(0, len(finished) - self.max_finished)]:
            del self._jobs[job.id]

    def _run_job(self, job: Job) -> None:
        _local.job = job
        watchdog = None
        if job.timeout:
            watchdog = threading.Timer(float(job.timeout), self._expire, args=(job,))
            watchdog.daemon = True
            watchdog.start()
        status, error = COMPLETED, None
        try:
            job.result = job._func(*job._args)
        except JobCancelled:
            status = CANCELLED
        except BaseException as exc:  # noqa: BLE001 - recorded on the job, never propagated to the UI
            status, error = FAILED, f"{type(exc).__name__}: {exc}"
        finally:
            _local.job = None
            if watchdog is not None:
                watchdog.cancel()
        with self._lock:
            if job.finished:  # the watchdog already gave up on it; a late result is discarded
                return
            if job._outcome_ok is False and status == COMPLETED:
                status = FAILED
            if job._cancel.is_set() and status != FAILED:
                status = CANCELLED
            self._settle(job, status, error=error)
            self._pump()

    def _expire(self, job: Job) -> None:
        with self._lock:
            if job.status != RUNNING:
                return
            job.timed_out = True
            self._request_stop(job)
            self._settle(job, FAILED, error=f"Job timed out after {job.timeout:g}s")
            self._pump()


# -- module-level helpers ---------------------------------------------------------------------------------
def get_job_manager() -> BackgroundJobManager:
    return BackgroundJobManager.instance()


def reset_manager() -> None:
    BackgroundJobManager.reset_instance()


def current_job() -> Job | None:
    return getattr(_local, "job", None)


def report_progress(progress: float | None = None, step: str | None = None) -> None:
    """Update the running job's progress (0-100) and/or step label. No-op outside a job."""
    job = current_job()
    if job is None:
        return
    if progress is not None:
        try:
            job.progress = max(0, min(100, int(round(float(progress)))))
        except (TypeError, ValueError):
            pass
    if step is not None:
        job.current_step = str(step)[:160]


def is_cancelled() -> bool:
    job = current_job()
    return bool(job is not None and job.cancel_requested)


def check_cancelled() -> None:
    if is_cancelled():
        raise JobCancelled()


def mark_job(ok: bool | None = None, error: str | None = None, output: str | None = None) -> None:
    """Record the real outcome of the running job: ``ok=False`` makes it end as failed even if the function returns."""
    job = current_job()
    if job is None:
        return
    if ok is not None:
        job._outcome_ok = ok
    if error:
        job.error = str(error)[:300]
    if output:
        job.output = str(output)


def run_job_blocking(name: str, func: Callable, *args, wait: float = 60.0, player=None, **options) -> tuple[Job, bool]:
    """Run ``func`` through the queue and wait up to ``wait`` seconds. Returns (job, finished).

    A caller that is itself a queued job runs ``func`` inline: waiting on a queue slot that its own
    job occupies could stall both. With a ``player`` the HUD shows a live row for the job while it waits.
    """
    if current_job() is not None:
        job = Job("inline", name, func, args, kind=options.get("kind", "task"), key=str(options.get("key") or name),
                  timeout=None, on_cancel=None, progress_source=None)
        job.result = func(*args)
        job.status = COMPLETED
        job._done.set()
        return job, True
    job = get_job_manager().enqueue(name, func, *args, **options)
    if player is not None:
        track_in_ui(player, job.key)
    return job, job.wait(wait)


def track_in_ui(player, key: str) -> None:
    """Ask the HUD to show a live row for the job (it marshals itself onto the Qt thread). Best effort."""
    track = getattr(player, "track_background_task", None)
    if callable(track):
        try:
            track(key)
        except Exception:  # noqa: BLE001 - the UI is optional, never fail a job for it
            pass


def _fmt_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def describe_queue(snapshot: dict | None = None) -> str:
    """Italian sentence for the voice: how many jobs are running/queued and what they are."""
    snap = snapshot or get_job_manager().snapshot()
    jobs = snap.get("jobs") or []
    running = [j for j in jobs if j["status"] == RUNNING]
    pending = [j for j in jobs if j["status"] == PENDING]
    if not running and not pending:
        return "Non ci sono lavori in coda in questo momento."
    parts = []
    if running:
        parts.append(f"{len(running)} in esecuzione (" + "; ".join(
            f"{j['name']}, {j['progress']}%, {_fmt_elapsed(j['elapsed'])}" for j in running) + ")")
    if pending:
        parts.append(f"{len(pending)} in attesa (" + "; ".join(j["name"] for j in pending) + ")")
    total = len(running) + len(pending)
    noun = "lavoro" if total == 1 else "lavori"
    return f"Al momento ci sono {total} {noun} in coda: " + ", ".join(parts) + "."
