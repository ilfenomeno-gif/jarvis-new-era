import numpy as np
import sounddevice as sd

from core import audio_devices
from runtime.audio_io import _resample_int16


def test_is_loopback_input_name_matches_stereo_mix_and_ignores_microphones():
    assert audio_devices.is_loopback_input_name("Missaggio stereo (Realtek(R) Audio)") is True
    assert audio_devices.is_loopback_input_name("Stereo Mix (Realtek High Definition Audio)") is True
    assert audio_devices.is_loopback_input_name("What U Hear (Creative)") is True
    assert audio_devices.is_loopback_input_name("Microfono (Realtek HD Audio Mic input)") is False
    assert audio_devices.is_loopback_input_name("Headset Microphone") is False


def test_find_preferred_microphone_bypasses_stereo_mix_and_picks_44100_mic(monkeypatch):
    hostapis = [
        {"name": "MME"},
        {"name": "Windows WASAPI"},
    ]
    devices = [
        {"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 44100.0},
        {"name": "Missaggio stereo (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 44100.0},
        {"name": "Linea in ingresso (Realtek(R) Audio)", "hostapi": 1, "max_input_channels": 2, "default_samplerate": 44100.0},
        {"name": "Microfono (Trust GXT Microphone)", "hostapi": 1, "max_input_channels": 2, "default_samplerate": 44100.0},
    ]

    def fake_check_input_settings(*, device, samplerate, channels, dtype):
        if device == 3 and samplerate == 44100:
            return None
        raise ValueError(f"Unsupported {device} @ {samplerate}")

    monkeypatch.setattr(sd, "query_hostapis", lambda *args, **kwargs: hostapis)
    monkeypatch.setattr(sd, "query_devices", lambda *args, **kwargs: devices)
    monkeypatch.setattr(sd, "check_input_settings", fake_check_input_settings)
    monkeypatch.setattr(sd.default, "device", [1, 0])

    picked = audio_devices.find_preferred_microphone(16000)
    assert picked == (3, "Microfono (Trust GXT Microphone)", 44100)


def test_find_preferred_microphone_skips_wdm_ks_phantom_jacks(monkeypatch):
    hostapis = [
        {"name": "MME"},
        {"name": "Windows WDM-KS"},
    ]
    devices = [
        {"name": "Missaggio stereo (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 44100.0},
        {"name": "Microfono (Realtek HD Audio Mic input)", "hostapi": 1, "max_input_channels": 2, "default_samplerate": 44100.0},
    ]

    monkeypatch.setattr(sd, "query_hostapis", lambda *args, **kwargs: hostapis)
    monkeypatch.setattr(sd, "query_devices", lambda *args, **kwargs: devices)
    monkeypatch.setattr(sd, "check_input_settings", lambda **kwargs: None)
    monkeypatch.setattr(sd.default, "device", [0, 0])

    assert audio_devices.default_input_is_loopback() == "Missaggio stereo (Realtek(R) Audio)"
    assert audio_devices.find_preferred_microphone(16000) is None


def test_find_preferred_microphone_returns_none_when_default_is_real_mic(monkeypatch):
    devices = [
        {"name": "Microfono (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 48000.0},
        {"name": "Missaggio stereo (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 2, "default_samplerate": 48000.0},
    ]
    monkeypatch.setattr(sd, "query_devices", lambda *args, **kwargs: devices)
    monkeypatch.setattr(sd, "check_input_settings", lambda **kwargs: None)
    monkeypatch.setattr(sd.default, "device", [0, 1])

    assert audio_devices.default_input_is_loopback() is None
    assert audio_devices.find_preferred_microphone(16000) is None


def test_resample_int16_44100_to_16000_preserves_shape_and_peak():
    t = np.arange(2822, dtype=np.float32) / 44100.0
    wave = (np.sin(2.0 * np.pi * 440.0 * t) * 16000.0).astype(np.int16)[:, None]

    out = _resample_int16(wave, 44100, 16000)
    assert out.dtype == np.int16
    assert out.shape == (1024, 1)
    assert int(np.abs(out).max()) > 14000
