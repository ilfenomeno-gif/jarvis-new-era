# Feature validation — Proactive Vision, Offline Voice, Plugin Factory P1

Real runs (no mocks) on the dev machine: 3840x2160 screen, real Tesseract, Whisper `base`,
Piper `it_IT-paola-medium`, Ollama `qwen2.5-coder:7b`, the real `plugins/auto_generated`
folder (backed up and restored by the harness). Scripts: `tests/manual_validation/`.

Run: `.venv\Scripts\python.exe tests\manual_validation\<vision_real|voice_real|plugin_real>.py [scenario]`

| Feature | Test | Input | Output atteso | Output reale | Esito | Tempo |
|---|---|---|---|---|---|---|
| Vision | Risoluzione | schermo 4K | frame gestibile | frame 24.9 MB, nessun downscale, OCR tronca a 300 parole | WARN | 2.42 s/OCR |
| Vision | 1 traceback in Notepad | file con `Traceback…SyntaxError` aperto, 30 s | rileva errore | categoria `python_traceback` rilevata, ma excerpt illeggibile (parole ordinate alfabeticamente) | FAIL (bug) | 30 s |
| Vision | 2 login | pagina HTML locale "Sign in/Password" + traceback | schermata sensibile saltata | `sensitive_detected=True`, 0 eventi | PASS | 5 scan |
| Vision | 3 stop emergenza | Ctrl+Alt+Esc | loop si ferma | input sintetico non raggiunge l'hook (anche per hotkey di controllo); con `trigger_emergency_stop()` (stesso latch) stop in 0.15 s | PARZIALE | 0.15 s |
| Vision | 4 rate limit | 10 frame d'errore renderizzati + OCR reale | max 6/ora | 0 avvisi: il bug OCR impediva il match; cap non dimostrato col pipeline reale | FAIL (bug) | 1.1 s |
| Voice | 1 status | `offline_voice status` | ready=True ×3 | `ready=True` (Whisper, Piper, Ollama) | PASS | 0.15 s |
| Voice | 2 STT | audio Piper → Whisper (nessun microfono) | trascrizione | "Ciao sono Jarvis" OK; frase complessa ~19% WER; frase inglese rilevata come `pl` | WARN | 0.5–0.9 s |
| Voice | 3 TTS | "Ciao, sono Jarvis." | audio riprodotto | 1.34 s di audio, cold synth 3.08 s, picco 32574 (quasi clipping) | PASS | 3.08 s |
| Voice | 4 Ollama spento | `JARVIS_OLLAMA_URL` morto | problema riportato | `ready=False`, "Manca: cervello locale (Ollama)" (fix in inglese) | PASS | <1 s |
| Voice | Latenza E2E | STT→LLM→TTS, warm | <5 s | 0.51 + 2.92 + 0.03 = 3.45 s al primo audio (cold molto più alto) | PASS (warm) | 3.45 s |
| Voice | Spazio | cartelle modelli | ~200 MB | Whisper 147.9 MB + voce 63.2 MB | PASS | — |
| Plugin | 1 crash_test | `raise ValueError` ×3 | auto-deprecato | alla 3ª chiamata `auto_deprecated=true`; 4ª chiamata rifiutata | PASS | 0.13 s create |
| Plugin | 2 dipendenze | a importa b; deprecate/remove b | rifiutato; `force` ok | rifiutato con elenco dipendenti; `force=true` ok; `a` resta `active` ma rotto | PASS + gap | — |
| Plugin | 3 allowed_hosts | `urllib` verso `api.example.com` consentito | altri host bloccati | `api.google.com`, `8.8.8.8`, `127.0.0.1`, `secret-data.api.example.com` bloccati dal runtime guard; host elencato passa | PASS | — |
| Plugin | 4 retest | plugin con smoke fallito, codice corretto | torna active | `retest` invariato fallisce; dopo correzione del draft diventa active | PASS | — |

## Deviazioni dal brief (onestà)

- Login: pagina HTML locale invece di gmail.com (nessun accesso a un account reale).
- Ctrl+Alt+Esc fisico non verificabile: l'input iniettato non raggiunge l'hook nella sessione di test. È stato attivato il latch con `trigger_emergency_stop()`.
- Nessun microfono: la "registrazione" è audio Piper in loop chiuso.
- Ollama non è stato fermato (è dell'utente): test con URL irraggiungibile.
- `socket` è bloccato dall'AST guard, quindi il test dell'allowlist usa `urllib`.
