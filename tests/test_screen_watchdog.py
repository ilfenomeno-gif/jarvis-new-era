from types import SimpleNamespace

import pytest

from core import computer_use
from core.audit_log import AuditLog
from core.cancel_signal import CancelSignal
from core.screen_watchdog import ScreenWatchdog


class FakeObserver:
    def __init__(self, *, capture_error=None):
        self.capture_error = capture_error
        self.identities = []

    def validate_active_window(self):
        return {
            "hwnd": 17,
            "process": "notepad.exe",
            "window_title": "Notepad",
            "actual_title": "Untitled - Notepad",
        }

    def capture_validated_window(self, *, expected_identity):
        self.identities.append(expected_identity)
        if self.capture_error:
            raise self.capture_error
        return object(), {"left": 0, "top": 0, "width": 10, "height": 10}


def _watchdog(tmp_path, *, observer=None, ocr=None, **kwargs):
    return ScreenWatchdog(
        "Notepad",
        duration_seconds=kwargs.get("duration_seconds", 1),
        poll_interval_seconds=kwargs.get("poll_interval_seconds", 0.5),
        observer=observer or FakeObserver(),
        ocr=ocr or (lambda **_kwargs: [{"text": "Notepad document"}]),
        clock=kwargs.get("clock", lambda: 0),
        sleep=kwargs.get("sleep", lambda _seconds: None),
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
    )


def test_payment_indicator_stops_local_watch_and_discards_ocr_text(tmp_path):
    observer = FakeObserver()
    captures = []
    watchdog = _watchdog(
        tmp_path,
        observer=observer,
        ocr=lambda **_kwargs: (
            captures.append(True)
            or [{"text": "Enter card number and CVV"}]
        ),
    )

    result = watchdog.run()

    assert result == {
        "ok": False,
        "state": "payment_screen_stop",
        "window_title": "Notepad",
        "observations": 1,
        "message": "Rilevata una schermata potenzialmente di pagamento.",
    }
    assert captures == [True]
    audit = watchdog.audit_log.entries()
    assert audit[-1]["outcome"] == "payment_screen_stop"
    assert "card number" not in str(audit)


def test_watchdog_stops_after_the_requested_duration(tmp_path):
    clock = SimpleNamespace(value=0.0)

    def sleep(seconds):
        clock.value += seconds

    watchdog = _watchdog(
        tmp_path,
        observer=FakeObserver(),
        clock=lambda: clock.value,
        sleep=sleep,
    )

    result = watchdog.run()

    assert result["ok"] is True
    assert result["state"] == "duration_elapsed"
    assert result["observations"] == 2


def test_cancelled_watch_does_not_validate_or_capture_window(tmp_path):
    observer = SimpleNamespace(
        validate_active_window=lambda: pytest.fail("cancelled watch must stop first"),
        capture_validated_window=lambda **_kwargs: pytest.fail(
            "cancelled watch must not capture"
        ),
    )
    signal = CancelSignal()
    signal.cancel("user stop")

    result = _watchdog(tmp_path, observer=observer).run(signal)

    assert result["state"] == "cancelled"
    assert result["observations"] == 0


def test_watchdog_observes_cancellation_between_observations(tmp_path):
    clock = SimpleNamespace(value=0.0)
    signal = CancelSignal()

    def sleep(seconds):
        clock.value += seconds
        signal.cancel("user stop")

    result = _watchdog(
        tmp_path,
        observer=FakeObserver(),
        clock=lambda: clock.value,
        sleep=sleep,
    ).run(signal)

    assert result["state"] == "cancelled"
    assert result["observations"] == 1


def test_emergency_stop_does_not_inspect_or_capture_window(monkeypatch, tmp_path):
    observer = SimpleNamespace(
        validate_active_window=lambda: pytest.fail(
            "emergency-stopped watch must not inspect a window"
        ),
        capture_validated_window=lambda **_kwargs: pytest.fail(
            "emergency-stopped watch must not capture"
        ),
    )
    monkeypatch.setattr(
        "core.screen_watchdog.computer_use.emergency_stop_triggered",
        lambda: True,
    )

    result = _watchdog(tmp_path, observer=observer).run()

    assert result["state"] == "emergency_stop"
    assert result["observations"] == 0


def test_window_change_aborts_without_running_ocr(tmp_path):
    observer = FakeObserver(capture_error=PermissionError("window changed"))
    watchdog = _watchdog(
        tmp_path,
        observer=observer,
        ocr=lambda **_kwargs: pytest.fail("changed window must not be analyzed"),
    )

    with pytest.raises(PermissionError, match="window changed"):
        watchdog.run()
    assert observer.identities == [(17, "notepad.exe")]


@pytest.mark.parametrize(
    ("duration", "interval"),
    [(0, 1), (301, 1), (1, 0), (1, 11), (True, 1), (1, True)],
)
def test_watchdog_rejects_unbounded_or_invalid_timing(tmp_path, duration, interval):
    with pytest.raises(ValueError):
        _watchdog(
            tmp_path,
            duration_seconds=duration,
            poll_interval_seconds=interval,
        )


def test_watchdog_surfaces_missing_local_tesseract_before_window_access(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        computer_use,
        "configure_tesseract",
        lambda _module: (_ for _ in ()).throw(
            RuntimeError("local Tesseract executable was not found")
        ),
    )
    observer = SimpleNamespace(
        validate_active_window=lambda: pytest.fail(
            "missing OCR dependency must fail before window access"
        ),
        capture_validated_window=lambda **_kwargs: pytest.fail(
            "missing OCR dependency must not capture"
        ),
    )

    with pytest.raises(RuntimeError, match="Tesseract executable"):
        ScreenWatchdog(
            "Notepad",
            observer=observer,
            audit_log=AuditLog(tmp_path / "audit.jsonl"),
        )


def test_watchdog_stops_with_keyword_matched_while_payment_still_wins(tmp_path):
    frames = iter([[{"text": "Build Completato"}], [{"text": "Paga ora"}]])
    result = ScreenWatchdog(
        "Notepad",
        duration_seconds=1,
        poll_interval_seconds=0.5,
        observer=FakeObserver(),
        ocr=lambda **_kwargs: next(frames),
        clock=lambda: 0,
        sleep=lambda _seconds: None,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        watch_keywords=["Completato"],
    ).run()
    assert result["ok"] is True
    assert result["state"] == "keyword_matched"
    assert result["observations"] == 1
    assert "Completato" in result["message"]

    payment_first = ScreenWatchdog(
        "Notepad",
        duration_seconds=1,
        poll_interval_seconds=0.5,
        observer=FakeObserver(),
        ocr=lambda **_kwargs: [{"text": "Completato credit card billing"}],
        clock=lambda: 0,
        sleep=lambda _seconds: None,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        watch_keywords=["Completato"],
    ).run()
    assert payment_first["ok"] is False
    assert payment_first["state"] == "payment_screen_stop"
