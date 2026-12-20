# QW-1 – Voice Mode & Telemetria OTel

- **Stato:** `unverified` (scaffolding pronto, in attesa di verifica locale in `.venv`)
- **Feature flag:** `voice.local` (`JARVIS_FLAG_VOICE_LOCAL`, **default `0` / off**)
- **Moduli:**
  - [core/voice_mode.py](../../../core/voice_mode.py)
  - [providers/voice_telemetry.py](../../../providers/voice_telemetry.py)
  - Hook minimale in [providers/stt_whisper.py](../../../providers/stt_whisper.py) (attivo solo se `JARVIS_FLAG_VOICE_LOCAL=1`)
  - Hook import in [main.py](../../../main.py) (nessuna modifica al flusso esistente)
  - Test: [tests/test_qw1_voice_mode.py](../../../tests/test_qw1_voice_mode.py)

## Acceptance Criteria (rif. Tabella §0 della Root Map v2)

Le metriche raccolte da `VoiceTelemetry` (`stt_latency`, `tts_ttfa`, `wer_sample`, `fallback_rate`, `e2e_latency`) vanno validate localmente rispetto a:
- `T-STT-WER`
- `T-STT-LAT`
- `T-TTS-TTFA`
- `T-VOICE-E2E`
- `T-VOICE-FB`

Nessuna soglia è ridefinita qui: la SSOT è `Tabella §0` in [JARVIS_VII_Analisi_e_Root_Map_v2.md](../../../JARVIS_VII_Analisi_e_Root_Map_v2.md).

## Verifica locale richiesta
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_qw1_voice_mode.py -v
```
