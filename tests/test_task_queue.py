from __future__ import annotations

import json
import threading
import time

import pytest

from core import task_queue as tq
from core.task_queue import BackgroundJobManager

WAIT = 5


@pytest.fixture
def manager():
    mgr = BackgroundJobManager(max_workers=2)
    yield mgr
    mgr.shutdown()


def _until(condition, timeout=WAIT):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not condition():
        time.sleep(0.01)
    return condition()


def test_jobs_start_in_fifo_order_and_respect_the_worker_limit(manager):
    gates = [threading.Event() for _ in range(4)]
    started = []

    def work(i):
        started.append(i)
        gates[i].wait(WAIT)
        return i

    jobs = [manager.enqueue(f"job {i}", work, i) for i in range(4)]
    assert _until(lambda: len(started) == 2)
    assert [j.status for j in jobs] == [tq.RUNNING, tq.RUNNING, tq.PENDING, tq.PENDING]
    assert started == [0, 1] and [j.id for j in jobs] == ["job-1", "job-2", "job-3", "job-4"]
    assert manager.snapshot()["pending"] == 2 and manager.snapshot()["running"] == 2

    gates[1].set()  # freeing one slot starts the OLDEST waiting job
    assert _until(lambda: started == [0, 1, 2])
    assert jobs[3].status == tq.PENDING
    for gate in gates:
        gate.set()
    assert all(j.wait(WAIT) for j in jobs)
    assert [j.status for j in jobs] == [tq.COMPLETED] * 4 and [j.result for j in jobs] == [0, 1, 2, 3]
    assert all(j.progress == 100 and j.end_time >= j.start_time for j in jobs)
    assert started == [0, 1, 2, 3]


def test_progress_step_failure_and_lookup(manager):
    seen = threading.Event()
    release = threading.Event()

    def work():
        tq.report_progress(42, "metà strada")
        seen.set()
        release.wait(WAIT)

    def boom():
        raise ValueError("HTTP 401 Unauthorized")

    job = manager.enqueue("lungo", work)
    assert seen.wait(WAIT)
    info = job.to_dict()
    assert (info["status"], info["progress"], info["current_step"]) == (tq.RUNNING, 42, "metà strada")
    assert manager.get_job(job.id) is job and manager.get_job("nope") is None
    release.set()
    bad = manager.enqueue("rotto", boom)
    assert job.wait(WAIT) and bad.wait(WAIT)
    assert bad.status == tq.FAILED and "HTTP 401 Unauthorized" in bad.error
    assert {j.id for j in manager.get_all_jobs()} == {job.id, bad.id}


def test_cancel_pending_job_never_runs_and_running_job_is_asked_to_stop(manager):
    release = threading.Event()
    ran = []
    stopped = []

    def blocker():
        release.wait(WAIT)

    def cooperative():
        while not tq.is_cancelled():
            time.sleep(0.01)
        tq.check_cancelled()
        ran.append("not reached")

    first = manager.enqueue("a", blocker)
    running = manager.enqueue("b", cooperative, on_cancel=lambda: stopped.append(True), key="proj")
    waiting = manager.enqueue("c", lambda: ran.append("c"))
    assert _until(lambda: running.status == tq.RUNNING)

    assert manager.cancel_job(waiting.id) is True
    assert waiting.status == tq.CANCELLED and waiting.is_alive() is False
    assert manager.cancel_job(waiting.id) is False  # already finished

    assert manager.cancel_job("proj") is True  # by key; the running job winds down cooperatively
    assert running.wait(WAIT) and running.status == tq.CANCELLED and stopped == [True]
    release.set()
    assert first.wait(WAIT)
    assert ran == []  # neither the cancelled waiting job nor the cancelled body ran to the end


def test_timeout_fails_the_job_and_releases_its_slot():
    mgr = BackgroundJobManager(max_workers=1)
    block = threading.Event()
    try:
        slow = mgr.enqueue("stuck", lambda: block.wait(WAIT), timeout=0.2)
        after = mgr.enqueue("next", lambda: "ok")
        assert slow.wait(WAIT) and slow.status == tq.FAILED and slow.timed_out and "timed out" in slow.error
        assert after.wait(WAIT) and after.status == tq.COMPLETED and after.result == "ok"
        block.set()
        assert slow.status == tq.FAILED  # the late result of the stuck worker is ignored
    finally:
        block.set()
        mgr.shutdown()


def test_unique_key_reuses_the_active_job_and_mark_job_flags_failures(manager):
    release = threading.Event()
    first = manager.enqueue("index", lambda: release.wait(WAIT), key="memory:index", unique=True)
    assert manager.enqueue("index", lambda: None, key="memory:index", unique=True) is first
    release.set()
    assert first.wait(WAIT)
    again = manager.enqueue("index", lambda: None, key="memory:index", unique=True)
    assert again is not first  # the old one is finished

    def soft_failure():
        tq.mark_job(ok=False, error="TAVILY_API_KEY missing", output="C:/r.md")
        return {"ok": False}

    bad = manager.enqueue("swarm", soft_failure)
    assert bad.wait(WAIT) and bad.status == tq.FAILED and bad.error == "TAVILY_API_KEY missing"
    assert bad.output == "C:/r.md" and bad.to_dict()["output"] == "C:/r.md"


def test_live_progress_source_and_snapshot_and_voice_summary(manager):
    release = threading.Event()
    job = manager.enqueue("Swarm demo", lambda: release.wait(WAIT), kind="swarm", key="demo",
                          progress_source=lambda: {"progress": 66.6, "current_step": "2/3 completati",
                                                   "extra": {"parallel": {"total": 3}}})
    second = manager.enqueue("Indicizzazione", lambda: release.wait(WAIT))
    third = manager.enqueue("Plugin meteo", lambda: None)
    assert _until(lambda: job.status == tq.RUNNING and second.status == tq.RUNNING)
    info = job.to_dict()
    assert info["progress"] == 67 and info["current_step"] == "2/3 completati" and info["parallel"] == {"total": 3}
    snap = manager.snapshot()
    assert (snap["pending"], snap["running"]) == (1, 2) and [j["status"] for j in snap["jobs"]][-1] == tq.PENDING
    text = tq.describe_queue(snap)
    assert "3 lavori in coda" in text and "2 in esecuzione" in text and "1 in attesa (Plugin meteo)" in text
    release.set()
    assert third.wait(WAIT)
    assert "Non ci sono lavori in coda" in tq.describe_queue(manager.snapshot())


def test_run_job_blocking_waits_returns_marker_and_runs_inline_when_nested():
    release = threading.Event()
    job, done = tq.run_job_blocking("rapido", lambda: 7, wait=WAIT, kind="task")
    assert done and job.result == 7 and job.status == tq.COMPLETED

    slow, done = tq.run_job_blocking("lento", lambda: release.wait(WAIT), wait=0.05)
    assert not done and slow.is_alive()
    release.set()
    assert slow.wait(WAIT)

    def outer():
        inner, finished = tq.run_job_blocking("nested", lambda: "inline", wait=0.05)
        return inner.result, finished

    job, _ = tq.run_job_blocking("outer", outer, wait=WAIT)
    assert job.result == ("inline", True)  # no second slot needed: cannot deadlock a full queue


def test_run_swarm_goes_through_the_queue_and_exposes_it_in_status(monkeypatch):
    from types import SimpleNamespace

    from plugins import run_swarm, subagents

    release = threading.Event()
    started = []

    class FakeSupervisor:
        roles = {"researcher": None, "implementer": None, "reviewer": None}

        def __init__(self, memory=None):
            self.stopped = False

        def stop(self):
            self.stopped = True
            release.set()

        def load_plan(self, project):
            return {}

    def fake_worker(sup, goal, project, *rest):
        started.append(project)
        release.wait(WAIT)

    monkeypatch.setattr(subagents, "Supervisor", FakeSupervisor)
    monkeypatch.setattr(subagents, "_default_memory", lambda: None)
    monkeypatch.setattr(run_swarm, "_worker", fake_worker)
    tracked = []
    player = SimpleNamespace(track_background_task=tracked.append, write_log=lambda _t: None)
    names = ["q-one", "q-two", "q-three"]
    try:
        for name in names:
            assert json.loads(run_swarm.run({"goal": "g", "project_name": name}, player=player))["ok"] is True
        jobs = [subagents._RUNS[n][1] for n in names]
        assert all(isinstance(j, tq.Job) for j in jobs) and tracked == names
        assert _until(lambda: len(started) == 2)
        assert jobs[2].status == tq.PENDING  # MAX_WORKERS = 2

        status = json.loads(run_swarm.run({"action": "status"}, player=player))
        by_name = {p["project_name"]: p["status"] for p in status["processes"]}
        assert by_name == {"q-one": "running", "q-two": "running", "q-three": "queued"}
        assert "3 lavori in coda" in status["queue"]["message"]
        queue = json.loads(run_swarm.run({"action": "queue"}, player=player))
        assert queue["pending"] == 1 and queue["running"] == 2 and "in attesa (Swarm q-three)" in queue["message"]

        assert tq.get_job_manager().cancel_job("q-three") and jobs[2].status == tq.CANCELLED
        release.set()
        assert all(j.wait(WAIT) for j in jobs)
        assert "q-three" not in started
    finally:
        release.set()
        for name in names:
            subagents._RUNS.pop(name, None)
            run_swarm._STARTED.pop(name, None)


def test_queue_status_plugin_reports_and_cancels(monkeypatch):
    from plugins import queue_status

    release = threading.Event()
    mgr = tq.get_job_manager()
    mgr.enqueue("uno", lambda: release.wait(WAIT))
    mgr.enqueue("due", lambda: release.wait(WAIT))
    waiting = mgr.enqueue("tre", lambda: None)
    try:
        assert _until(lambda: mgr.snapshot()["running"] == 2)
        out = json.loads(queue_status.run({}))
        assert out["ok"] and (out["pending"], out["running"]) == (1, 2)
        assert "Al momento ci sono 3 lavori in coda" in out["message"]
        assert json.loads(queue_status.run({"action": "cancel", "job_id": waiting.id}))["ok"] is True
        assert json.loads(queue_status.run({"action": "cancel"}))["ok"] is False
    finally:
        release.set()


def test_memory_index_runs_as_a_queued_job_with_per_file_progress(tmp_path, monkeypatch):
    from plugins import memory_rag

    monkeypatch.setattr(memory_rag, "WORKSPACE", tmp_path)
    memory_rag.reset_clients()
    memory_rag.set_embedder(memory_rag.Embedder("hash-test", memory_rag._hash_embed, 0.9))
    project = tmp_path / "Projects" / "p1"
    project.mkdir(parents=True)
    for i in range(3):
        (project / f"f{i}.md").write_text(f"contenuto del file numero {i}", encoding="utf-8")
    steps = []
    real_progress = tq.report_progress
    monkeypatch.setattr(tq, "report_progress", lambda p=None, s=None: (steps.append((p, s)), real_progress(p, s))[1])
    try:
        out = memory_rag.index_job(workspace=tmp_path, force=True)
        assert out["ok"] and out["indexed_files"] == 3
        assert [p for p, _ in steps][-1] == 100 and any(s and "3/3" in s for _, s in steps)
        job = tq.get_job_manager().find("memory:index")
        assert job.kind == "memory" and job.status == tq.COMPLETED
    finally:
        memory_rag.set_embedder(None)
        memory_rag.reset_clients()


def test_plugin_creation_goes_through_the_queue(monkeypatch):
    from plugins import self_extension

    calls = []

    def fake_create(name, description, code, player=None, **_kw):
        calls.append(tq.current_job().kind)
        tq.report_progress(60, "bozza")
        return {"ok": True, "plugin": name, "status": "active"}

    monkeypatch.setattr(self_extension, "create_plugin", fake_create)
    out = json.loads(self_extension.run({"action": "create_plugin", "plugin_name": "meteo_demo", "description": "meteo"}))
    assert out == {"ok": True, "plugin": "meteo_demo", "status": "active"}
    job = tq.get_job_manager().find("plugin:meteo_demo")
    assert calls == ["plugin"] and job.status == tq.COMPLETED and job.progress == 100
