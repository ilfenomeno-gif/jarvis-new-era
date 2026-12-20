"""OpenTelemetry-compatible voice telemetry recorder (QW-1).

status: unverified (requires local execution in .venv).
Metrics exposed: stt_latency, tts_ttfa, wer_sample, fallback_rate, e2e_latency.
Degrades safely to in-memory counters/lists when no OTel MeterProvider is configured.
"""
from __future__ import annotations

import threading
from typing import Any


class VoiceTelemetry:
    """Lightweight recorder for local-first voice pipeline metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.stt_latencies_ms: list[tuple[float, bool]] = []
        self.tts_ttfa_ms: list[float] = []
        self.wer_samples: list[float] = []
        self.e2e_latencies_ms: list[tuple[float, bool]] = []
        self._turns = 0
        self._fallbacks = 0
        self._meter = self._init_otel_meter()
        self._hist_stt = None
        self._hist_ttfa = None
        self._hist_wer = None
        self._hist_e2e = None
        self._ctr_turns = None
        self._ctr_fallbacks = None
        if self._meter is not None:
            try:
                self._hist_stt = self._meter.create_histogram("jarvis.voice.stt_latency_ms")
                self._hist_ttfa = self._meter.create_histogram("jarvis.voice.tts_ttfa_ms")
                self._hist_wer = self._meter.create_histogram("jarvis.voice.wer_sample")
                self._hist_e2e = self._meter.create_histogram("jarvis.voice.e2e_latency_ms")
                self._ctr_turns = self._meter.create_counter("jarvis.voice.turns")
                self._ctr_fallbacks = self._meter.create_counter("jarvis.voice.cloud_fallbacks")
            except Exception:  # noqa: BLE001
                self._meter = None

    @staticmethod
    def _init_otel_meter() -> Any:
        try:
            from opentelemetry import metrics

            return metrics.get_meter("jarvis.voice")
        except Exception:  # noqa: BLE001
            return None

    def record_stt_latency(self, ms: float, *, cold: bool = False) -> None:
        val = max(0.0, float(ms))
        with self._lock:
            self.stt_latencies_ms.append((val, cold))
        if self._hist_stt is not None:
            self._hist_stt.record(val, {"cold": cold})

    def record_tts_ttfa(self, ms: float) -> None:
        val = max(0.0, float(ms))
        with self._lock:
            self.tts_ttfa_ms.append(val)
        if self._hist_ttfa is not None:
            self._hist_ttfa.record(val)

    def record_wer_sample(self, wer: float) -> None:
        val = max(0.0, float(wer))
        with self._lock:
            self.wer_samples.append(val)
        if self._hist_wer is not None:
            self._hist_wer.record(val)

    def record_e2e_latency(self, ms: float, *, cold: bool = False) -> None:
        val = max(0.0, float(ms))
        with self._lock:
            self.e2e_latencies_ms.append((val, cold))
        if self._hist_e2e is not None:
            self._hist_e2e.record(val, {"cold": cold})

    def record_turn(self, *, used_cloud_fallback: bool = False) -> None:
        with self._lock:
            self._turns += 1
            if used_cloud_fallback:
                self._fallbacks += 1
        if self._ctr_turns is not None:
            self._ctr_turns.add(1)
        if used_cloud_fallback and self._ctr_fallbacks is not None:
            self._ctr_fallbacks.add(1)

    def fallback_rate(self) -> float:
        with self._lock:
            if self._turns == 0:
                return 0.0
            return self._fallbacks / self._turns

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "unverified",
                "turns": self._turns,
                "fallbacks": self._fallbacks,
                "fallback_rate": 0.0 if self._turns == 0 else self._fallbacks / self._turns,
                "stt_samples": len(self.stt_latencies_ms),
                "tts_ttfa_samples": len(self.tts_ttfa_ms),
                "wer_samples": len(self.wer_samples),
                "e2e_samples": len(self.e2e_latencies_ms),
                "otel_active": self._meter is not None,
            }

    def reset(self) -> None:
        with self._lock:
            self.stt_latencies_ms.clear()
            self.tts_ttfa_ms.clear()
            self.wer_samples.clear()
            self.e2e_latencies_ms.clear()
            self._turns = 0
            self._fallbacks = 0


VOICE_TELEMETRY = VoiceTelemetry()
