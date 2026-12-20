"""Test stubs for WS-5.1 / QW-4 mini-benchmark harness.

status: unverified (not yet executed via pytest after live runner update).
"""
from __future__ import annotations

import pytest

from tests.benchmark.qw4_mini_benchmark import (
    DEFAULT_TASKS_PATH,
    aggregate_results,
    check_qa_response,
    load_tasks,
    run_benchmark,
)


def test_qw4_tasks_schema_counts() -> None:
    tasks = load_tasks(DEFAULT_TASKS_PATH)
    assert len(tasks) == 15
    cats: dict[str, int] = {}
    for t in tasks:
        cats[t["category"]] = cats.get(t["category"], 0) + 1
        assert t["status"] == "unverified"
    assert cats == {
        "qa_documentale": 5,
        "automazione_desktop": 5,
        "multi_step_tool_use": 5,
    }


def test_qw4_dry_run_is_honestly_unverified() -> None:
    tasks = load_tasks(DEFAULT_TASKS_PATH)
    report = run_benchmark(tasks, runner=None)
    assert report["status"] == "unverified"
    assert report["task_success_rate"] is None
    assert report["unverified_count"] == 15


def test_qw4_aggregate_partial_unverified_and_recovery() -> None:
    sample = [
        {"id": "DT-01", "category": "automazione_desktop", "status": "measured", "success": True, "had_error": False, "recovered": False, "latency_ms": 10.0, "tool_ms": 10.0, "llm_ms": 0.0},
        {"id": "MS-02", "category": "multi_step_tool_use", "status": "measured", "success": True, "had_error": True, "recovered": True, "latency_ms": 50.0, "tool_ms": 5.0, "llm_ms": 45.0},
        {"id": "QA-01", "category": "qa_documentale", "status": "unverified", "reason": "no_llm"},
    ]
    agg = aggregate_results(sample, embedder="hash_lexical_fallback", scope_limits=["lexical_fallback_not_neural"])
    assert agg["status"] == "partial_unverified"
    assert agg["measured_count"] == 2
    assert agg["unverified_count"] == 1
    assert agg["task_success_rate"] == 1.0
    assert agg["errored_tasks"] == 1
    assert agg["error_recovery_rate"] == 1.0
    assert agg["llm_ms_total"] == 45.0
    assert agg["tool_ms_total"] == 15.0
    assert "lexical_fallback_not_neural" in agg["scope_limits"]


def test_qw4_deterministic_qa_checker() -> None:
    ok, failed = check_qa_response("QA-02", "La porta default è 8768, sovrascritta da JARVIS_SERVER_PORT.")
    assert ok is True
    assert failed == []
    ok2, failed2 = check_qa_response("QA-02", "Non ricordo la porta.")
    assert ok2 is False
    assert "mentions_8768" in failed2


@pytest.mark.skip(reason="unverified: richiede runner live locale in .venv")
def test_qw4_live_baseline_execution() -> None:
    pass
