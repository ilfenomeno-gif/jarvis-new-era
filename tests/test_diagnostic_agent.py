import json
import logging
import sys
from pathlib import Path

from core.diagnostic_agent import (
    EventRecorder,
    _correlations,
    build_report,
    classify_log_line,
    default_output_dir,
    monitor_executable,
    privacy_findings,
)
from core.diagnostic_events import emit_event
from core.log_formatter import JSONFormatter


def test_emit_event_redacts_private_values(caplog):
    logger = logging.getLogger("test.diagnostic.events")
    caplog.set_level(logging.INFO, logger=logger.name)

    emit_event(
        "llm_timeout",
        "error",
        "Authorization: Bearer abcsecret user@example.com",
        source="llm.provider",
        metrics={"timeout_ms": 1500, "api_key": "do-not-log"},
        correlation_id="command-1",
        logger=logger,
    )

    record = caplog.records[-1]
    assert record.context["kind"] == "llm_timeout"
    assert record.context["severity"] == "error"
    assert record.context["metrics"] == {
        "timeout_ms": 1500,
        "api_key": "[REDACTED]",
    }
    assert "abcsecret" not in record.getMessage()
    assert "user@example.com" not in record.getMessage()
    assert record.context["redacted"] is True
    formatted = json.loads(JSONFormatter(session_id="test-session").format(record))
    assert formatted["context"]["correlation_id"] == "command-1"
    assert formatted["component"] == "llm.provider"


def test_classify_log_line_normalizes_structured_events_and_deduplicates():
    line = json.dumps({
        "timestamp": "2026-12-05T14:30:00+00:00",
        "severity": "ERROR",
        "component": "mcp.http",
        "message": "MCP request timeout",
        "context": {
            "kind": "mcp_timeout",
            "correlation_id": "cmd-2",
            "metrics": {"timeout_ms": 5000, "token": "private"},
        },
    })
    event = classify_log_line(line)
    assert event is not None
    assert event["kind"] == "mcp_timeout"
    assert event["category"] == "mcp_tools"
    assert event["severity"] == "error"
    assert event["metrics"]["token"] == "[REDACTED]"
    assert event["redacted"] is True
    assert privacy_findings(line)[0]["kind"] == "secret_in_log"
    assert privacy_findings('{"context":{"token":"[REDACTED]"}}') == []

    recorder = EventRecorder("session-1")
    recorder.add_event(event)
    recorder.add_event(event)
    events, _ = recorder.snapshot()
    assert len(events) == 1
    assert events[0]["occurrences"] == 2


def test_monitor_executable_writes_markdown_and_json_recaps(tmp_path):
    watch_log = tmp_path / "logs" / "jarvis.session.jsonl"
    watch_log.parent.mkdir()
    watch_log.write_text("", encoding="utf-8")
    script = (
        "import json,sys,time; "
        "open(sys.argv[1], 'a', encoding='utf-8').write(json.dumps({"
        "'timestamp':'2026-12-05T14:30:00+00:00','severity':'ERROR',"
        "'component':'mcp.http','message':'MCP request timeout',"
        "'context':{'kind':'mcp_timeout','metrics':{'timeout_ms':5000}}"
        "})+'\\n'); "
        "print('finished', flush=True); time.sleep(.4); raise SystemExit(7)"
    )

    markdown_path, json_path = monitor_executable(
        Path(sys.executable),
        arguments=["-c", script, str(watch_log)],
        cwd=tmp_path,
        output_dir=tmp_path / "recaps",
        watch_log=watch_log,
        sample_interval=0.25,
        network_interval=1,
        endpoints=[],
        max_duration=5,
    )

    assert markdown_path.exists()
    assert json_path.exists()
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["exit_code"] == 7
    assert report["summary"]["samples"] >= 1
    assert any(event["kind"] == "mcp_timeout" for event in report["timeline"])
    assert any(event["kind"] == "process_exit_error" for event in report["timeline"])
    assert "Top 5 problemi" in markdown_path.read_text(encoding="utf-8")


def test_health_score_and_report_have_zero_filled_categories(tmp_path):
    recorder = EventRecorder("score-1")
    recorder.add_event({
        "kind": "crash",
        "severity": "critical",
        "category": "stability",
        "source": "test",
        "message": "app crashed",
    })
    report = build_report(
        recorder,
        executable=tmp_path / "jarvis.exe",
        started_at="2026-12-05T14:30:00+00:00",
        ended_at="2026-12-05T14:30:10+00:00",
        exit_code=1,
        environment={"os": "test"},
    )
    assert report["health_score"] == 75
    assert report["duration_sec"] == 10
    assert report["summary"]["by_category"]["network"] == 0
    assert report["privacy"]["redaction_enabled"] is True
    assert report["recommendations"][0].startswith("Esaminare la timeline")


def test_correlations_require_different_events_within_thirty_seconds():
    recorder = EventRecorder("correlation-1")
    recorder.add_event({
        "kind": "risorsa_cpu",
        "severity": "warning",
        "source": "agent",
        "message": "cpu high",
        "ts": "2026-12-05T14:30:00+00:00",
    })
    recorder.add_event({
        "kind": "ui_freeze",
        "severity": "error",
        "source": "agent",
        "message": "window hung",
        "ts": "2026-12-05T14:30:20+00:00",
    })
    events, _ = recorder.snapshot()
    assert len(_correlations(events)) == 1

    recorder.add_event({
        "kind": "ui_freeze",
        "severity": "error",
        "source": "agent",
        "message": "window hung later",
        "ts": "2026-12-05T14:40:00+00:00",
    })
    events, _ = recorder.snapshot()
    assert len(_correlations(events)) == 1


def test_default_output_path_uses_user_desktop(monkeypatch):
    monkeypatch.setenv("USERPROFILE", r"C:\Users\JarvisTest")
    assert default_output_dir() == Path(r"C:\Users\JarvisTest\Desktop\jarvis recap")
