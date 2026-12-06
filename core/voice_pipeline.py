"""Decoupled adaptive voice pipeline: jitter ring-buffer, UI throttling & self-tuning profile."""

from __future__ import annotations

import json
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

_DEFAULT_PROFILE_PATH = Path(__file__).resolve().parent.parent / "memory" / "voice_profile.json"
_BYTES_PER_MS_24K = 48  # 24,000 Hz * 2 bytes (int16 mono) / 1000 ms


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return default


class VoiceProfileStore:
    """Persist and adapt voice latency/buffering parameters across sessions."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else _DEFAULT_PROFILE_PATH
        self._lock = threading.Lock()
        self.target_latency_ms: int = 180
        self.echo_tail_ms: int = 350
        self.mic_coalesce_bytes: int = 4096
        self.sessions_tuned: int = 0
        self.total_underruns: int = 0
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self._path.is_file():
                return
            with suppress(OSError, json.JSONDecodeError, TypeError):
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.target_latency_ms = _clamp_int(
                        data.get("target_latency_ms"), 80, 320, self.target_latency_ms
                    )
                    self.echo_tail_ms = _clamp_int(
                        data.get("echo_tail_ms"), 200, 550, self.echo_tail_ms
                    )
                    self.mic_coalesce_bytes = _clamp_int(
                        data.get("mic_coalesce_bytes"), 2048, 8192, self.mic_coalesce_bytes
                    )
                    self.sessions_tuned = max(0, int(data.get("sessions_tuned", 0) or 0))
                    self.total_underruns = max(0, int(data.get("total_underruns", 0) or 0))

    def record_turn(self, *, underruns: int, peak_latency_ms: float) -> int:
        """Self-tune target latency from observed turn underruns and return new target_ms."""
        with self._lock:
            if underruns > 0:
                self.total_underruns += int(underruns)
                self.target_latency_ms = min(320, self.target_latency_ms + 20)
            elif peak_latency_ms > 0 and self.target_latency_ms > 90:
                self.target_latency_ms = max(90, self.target_latency_ms - 5)
            return self.target_latency_ms

    def save(self) -> None:
        with self._lock:
            self.sessions_tuned += 1
            payload = {
                "target_latency_ms": self.target_latency_ms,
                "echo_tail_ms": self.echo_tail_ms,
                "mic_coalesce_bytes": self.mic_coalesce_bytes,
                "sessions_tuned": self.sessions_tuned,
                "total_underruns": self.total_underruns,
            }
            with suppress(OSError):
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class AdaptiveJitterBuffer:
    """Thread-safe PCM jitter buffer that decouples network bursts from audio hardware writes."""

    def __init__(
        self,
        *,
        target_latency_ms: int = 180,
        max_buffer_ms: int = 2500,
        chunk_bytes: int = 9600,
    ) -> None:
        self._lock = threading.Lock()
        self._data_ready = threading.Event()
        self._buf = bytearray()
        self._carry = b""
        self._target_latency_ms = _clamp_int(target_latency_ms, 80, 320, 180)
        self._max_bytes = max(chunk_bytes * 2, int(max_buffer_ms * _BYTES_PER_MS_24K))
        self._chunk_bytes = max(1024, int(chunk_bytes) - (int(chunk_bytes) % 2))
        self._primed = False
        self._turn_done = False
        self.turn_underruns = 0
        self.peak_bytes = 0
        self.dropped_overflow_bytes = 0

    @property
    def target_latency_ms(self) -> int:
        with self._lock:
            return self._target_latency_ms

    def set_target_latency_ms(self, ms: int) -> None:
        with self._lock:
            self._target_latency_ms = _clamp_int(ms, 80, 320, self._target_latency_ms)

    def put(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        with self._lock:
            if self._carry:
                self._buf.extend(self._carry)
                self._carry = b""
            self._buf.extend(pcm_bytes)
            if len(self._buf) % 2:
                self._carry = bytes((self._buf.pop(),))
            if len(self._buf) > self._max_bytes:
                excess = len(self._buf) - self._max_bytes
                excess -= excess % 2
                if excess > 0:
                    del self._buf[:excess]
                    self.dropped_overflow_bytes += excess
            if len(self._buf) > self.peak_bytes:
                self.peak_bytes = len(self._buf)
            self._data_ready.set()

    def mark_turn_done(self, done: bool = True) -> None:
        with self._lock:
            self._turn_done = bool(done)
            if done and self._buf:
                self._data_ready.set()

    def clear(self) -> int:
        with self._lock:
            dropped = len(self._buf)
            self._buf.clear()
            self._carry = b""
            self._primed = False
            self._turn_done = False
            self._data_ready.clear()
            return dropped

    def buffered_bytes(self) -> int:
        with self._lock:
            return len(self._buf)

    def wait_for_data(self, timeout: float = 0.05) -> bool:
        return self._data_ready.wait(timeout=timeout)

    def pop_batch(self, max_bytes: int | None = None) -> tuple[bytes, bool]:
        """Pop an aligned PCM batch if primed (or turn finished).

        Returns ``(pcm_bytes, is_onset)``. Empty bytes mean still priming or idle.
        """
        limit = max(1024, int(max_bytes or self._chunk_bytes))
        limit -= limit % 2
        with self._lock:
            avail = len(self._buf)
            if avail < 2:
                if self._primed and not self._turn_done:
                    self.turn_underruns += 1
                    self._primed = False
                self._data_ready.clear()
                return b"", False

            target_bytes = self._target_latency_ms * _BYTES_PER_MS_24K
            is_onset = not self._primed
            if not self._primed:
                if avail < target_bytes and not self._turn_done:
                    return b"", False
                self._primed = True

            take = min(avail, limit)
            take -= take % 2
            if take <= 0:
                return b"", False
            out = bytes(self._buf[:take])
            del self._buf[:take]
            if len(self._buf) < 2:
                self._data_ready.clear()
            return out, is_onset

    def read_callback(self, byte_count: int) -> tuple[bytes, bool, bool]:
        """Exact-length non-blocking read for real-time PortAudio output callbacks.

        Returns ``(pcm_bytes_exact_len, has_audio, is_onset)``. Outputs zero silence
        whenever still priming or recovering from a network gap so hardware clocks stay steady.
        """
        req = max(2, int(byte_count))
        req -= req % 2
        with self._lock:
            avail = len(self._buf)
            target_bytes = self._target_latency_ms * _BYTES_PER_MS_24K
            is_onset = not self._primed

            if not self._primed:
                if avail >= target_bytes or (self._turn_done and avail >= 2):
                    self._primed = True
                else:
                    return b"\x00" * req, False, False

            if avail == 0:
                if not self._turn_done:
                    self.turn_underruns += 1
                    self._primed = False
                self._data_ready.clear()
                return b"\x00" * req, False, False

            if avail >= req:
                out = bytes(self._buf[:req])
                del self._buf[:req]
                if len(self._buf) < 2:
                    self._data_ready.clear()
                return out, True, is_onset

            # Partial buffer left: pad cleanly to exact req length
            part = bytes(self._buf)
            self._buf.clear()
            self._data_ready.clear()
            if not self._turn_done:
                self.turn_underruns += 1
                self._primed = False
            return part + (b"\x00" * (req - len(part))), True, is_onset

    def finish_turn_metrics(self, profile: VoiceProfileStore | None = None) -> tuple[int, int]:
        """Reset turn counters and let VoiceProfileStore self-tune latency."""
        with self._lock:
            underruns = self.turn_underruns
            peak_ms = self.peak_bytes / float(_BYTES_PER_MS_24K)
            self.turn_underruns = 0
            self.peak_bytes = 0
            self._primed = False
            self._turn_done = False
        if profile is not None:
            new_ms = profile.record_turn(underruns=underruns, peak_latency_ms=peak_ms)
            self.set_target_latency_ms(new_ms)
            return underruns, new_ms
        return underruns, self.target_latency_ms


class UiTelemetryDecoupler:
    """Coalesce high-frequency audio meter updates so UI/HTML stalls never block audio."""

    def __init__(self, min_interval_s: float = 0.045) -> None:
        self._min_interval_s = max(0.01, float(min_interval_s))
        self._last_sent_at = 0.0
        self._last_level = -1.0
        self._lock = threading.Lock()

    def push_level(self, ui: Any, level: float) -> bool:
        now = time.monotonic()
        val = max(0.0, min(1.0, float(level)))
        with self._lock:
            if (now - self._last_sent_at) < self._min_interval_s:
                return False
            if abs(val - self._last_level) < 0.015 and val == 0.0:
                return False
            self._last_sent_at = now
            self._last_level = val
        setter = getattr(ui, "set_audio_level", None)
        if callable(setter):
            with suppress(Exception):
                setter(val)
                return True
        return False
