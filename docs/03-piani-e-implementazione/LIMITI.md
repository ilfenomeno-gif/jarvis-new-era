# Limiti noti e parti DA VALIDARE LIVE — JARVIS VII

> Aggiornato post-remediation Wave A–E (`feat/goal-complete-audit-remediation`). Per la mappatura completa di tutti i finding consultare [09_REMEDIATION_EXECUTION_LEDGER.md](../04-analisi-e-audit/analisi-tappeto-2026-12-02/09_REMEDIATION_EXECUTION_LEDGER.md).

## Risolti durante le Wave di Remediation (verificati offline)

- **Sandbox plugin (`core/plugin_sandbox.py`, `core/_plugin_sandbox_worker.py`)**: aggiunti Windows Job Object (`ActiveProcessLimit=4`, `JobMemoryLimit=512MB`, `KILL_ON_JOB_CLOSE`) e `install_subprocess_guards()` nel worker isolato.
- **Viseme scheduling & glance (`core/hud_bridge.py`, `ui.py`)**: cablati `HudBridge.push_visemes(text)` (emesso anche da `say(..., speak=True)`) e `HudCanvas.glance()` / `JarvisUI.glance()`.
- **Tool Server & Dashboard (`core/tool_server.py`, `dashboard/server.py`, `server/app.py`)**: default read-only su `tool_server`, security headers + upload `O_CREAT|O_EXCL` su `dashboard`, porta dedicata `8768` e token opzionale su `server/app.py`.
- **`LLMEngine.embed()` & Vision Model Resolver (`core/llm_engine.py`, `core/ollama_adapter.py`, `core/gemini_adapter.py`)**: implementati `embed()`, `LLMCapabilityError` e `resolve_vision_model()` allineato a `config/llm_policy.yaml`.
- **Ciclo vita SQLite & Thread-safety Qt (`core/memory_store.py`, `ui.py`, `actions/browser_control.py`)**: chiusura deterministica in `shutdown_runtime()`, redaction in SQLite/KG, segnali Qt thread-safe e `WeakSet` Playwright.
- **Diagnostica non distruttiva (`diagnostics.py --non-destructive`)**: controlli read-only per SQLite, porte locali, Ollama locale e leggibilità vault `SecretStore`.

## DA VALIDARE LIVE (richiedono hardware reale, GUI desktop o servizi esterni)

1. **Workflow n8n reali**: `n8n_bridge` e `n8n_outbox` sono verificati offline con mock; l'istanza `jarvis9090.app.n8n.cloud` e i workflow reali restano **DA VALIDARE LIVE** con `config/n8n.json` e segreto DPAPI.
2. **Conversazione vocale completa (Gemini Live & Pipeline locale STT→LLM→TTS)**: richiede microfono, speaker reali, API key Gemini o Ollama/Whisper/Piper locali (`barge_in` live da validare con audio reale).
3. **Overlay PyQt6 + QWebEngineView + Three.js (`viewer3d`)**: i test `viewer3d` reali su GPU/WebGL/QtWebEngine (`@pytest.mark.live`) richiedono sessione grafica desktop non headless.
4. **Docker Sandbox su demone attivo**: il check pre-pull / guardrail `DockerSandbox` va validato con Docker Desktop avviato.
5. **Dashboard LAN HTTPS & OAuth Connect Flows (Google/GitHub/Spotify)**: verifica certificato TLS self-signed su dispositivo mobile LAN e redirect OAuth PKCE live.
6. **God's Eye View (Node/Vite + Cesium `:4173`)**: verifica live del rendering mappa e dei tool MCP dal server Node locale.
7. **Sidecar nativi `.NET` / `Rust`**: verificabili solo dopo build nativa (`cargo build --release`, `dotnet build -c Release`).
8. **Type-checking statico (`mypy`)**: non installato nella `.venv` corrente (`mypy` è dichiarato in `[project.optional-dependencies].dev` di `pyproject.toml`).
