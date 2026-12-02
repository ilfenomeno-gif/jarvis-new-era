# 01 — Analisi Diagnostica & Mappatura Forense — JARVIS VII

- **Data analisi**: `2026-12-02`
- **Repository target**: `C:\Users\PC\Downloads\jarvis-vii-app`
- **Interprete verificato**: `C:\Users\PC\Downloads\jarvis-vii-app\.venv\Scripts\python.exe`
- **Ruolo agente**: **Diagnostico Forense** (`track_01`)
- **Prompt di riferimento applicati** (`my-prompt-library/prompts.csv`):
  - Row `1429` — `Repository Indexer Agent Role` (`for_devs=TRUE`)
  - Row `1317` — `Comprehensive Python Codebase Review - Forensic-Level Analysis Prompt` (`for_devs=FALSE`)
  - Row `1906` — `Codebase Ecosystem Atlas` (`for_devs=FALSE`)
- **Perimetro**: sola lettura sul codice e sulla telemetria (`docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md`). Nessun file di produzione modificato, nessuna esecuzione live di `diagnostics.py`, nessun segreto letto o incluso.

---

## 1. Executive Summary

JARVIS VII è un ecosistema desktop Windows-first multi-stack (Python 3.13 + PyQt6/QtWebEngine + HTML/Three.js + Node/Vite/Cesium + Rust/.NET sidecar opzionali) composto da **422 file Python di produzione** e **222 file Python di test**, orchestrato storicamente attorno a due grandi monoliti (`main.py` da `5529` LOC e `ui.py` da `5028` LOC) che nelle Fasi 3–5 hanno iniziato una scomposizione modulare verso `runtime/` (`2417` LOC) e `ui_components/` (`3381` LOC).

Accanto al runtime desktop principale coesiste un secondo nucleo architetturale esagonale headless (`kernel/`, `orchestrator/`, `adapters/`, `capabilities/`) e un microservizio FastAPI standalone (`server/`), entrambi testati offline ma **non collegati** al percorso di avvio di `main.py`.

### Conteggio Finding per Severità

| Severità | Conteggio | Sintesi dei finding principali |
|---|---:|---|
| **P0 (Critico)** | **1** | **Fallimento test sicurezza HUD Bridge in suite pytest**: `tests/test_audit_remediation.py:205` (`test_a01_hud_bridge_enforces_ephemeral_token`) fallisce su Windows con `ConnectionAbortedError: [WinError 10053]` perché `core/hud_bridge.py:238-239` invoca `send_error(403)` su `POST` senza drenare il body prima della chiusura socket. |
| **P1 (Alto)** | **7** | (1) Conflitto porta `8765` di default tra `HudBridge` (`core/hud_bridge.py:52`) e `server/app.py:144`; (2) `diagnostics.py` copre solo 7 check e ignora Ollama/Pipeline, HUD Bridge, Dashboard, n8n, SQLite WAL, sidecar e audio; (3) `jarvis.diagnostics.log` usa `FileHandler` senza rotazione (`core/logging_config.py:145`); (4) `165` blocchi `except ...: pass` silenziosi in produzione; (5) `mypy` assente nell'ambiente `.venv` e non eseguito in CI; (6) `core/llm_engine.py:171,456` solleva `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`; (7) `OutboxPoller._seen` (`core/n8n_outbox.py:73`) è in-memory illimitato (nessun bound/persistenza). |
| **P2 (Medio)** | **8** | (1) `jarvis-hud-react/` contiene solo `dist/` e `node_modules/` senza `src/` ed è disconnesso da `HudBridge`; (2) `kernel/` + `orchestrator/` + `adapters/` + `server/` non collegati a `main.py` (doppia architettura); (3) Disallineamento tool/handler (`search_memory` in `_BUILTIN_HANDLERS` assente da `TOOL_DECLARATIONS`, `save_memory` solo fastpath); (4) `824` violazioni Ruff sul codebase (solo 5 regole bloccanti in CI); (5) Drift severo in `LIMITI.md`, `PROGRESS.md`, `OPEN_QUESTIONS.md`, `CLAUDE-HUD.md`, `TEST_REPORT.md`; (6) `10` moduli candidati orfani/legacy (`actions/proactive.py`, `core/installer.py`, `core/viseme.py`, ecc.); (7) `gev_plugin.py` è l'unico plugin con `sandboxed=False` e sincronizzazione di avvio potenziale fino a 690 s; (8) Dipendenze non pinnate in `pyproject.toml` per diversi pacchetti runtime. |
| **P3 (Basso)** | **4** | (1) File spuri/storici nella root (`[NOME RACCONTO].txt`, `ada.txt`, `.gitignore.bak-20261103-230306`, `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html`); (2) `DashboardServer` in `dashboard/server.py` mostra commento docstring discordante col fallback HTTP locale (`dashboard/server.py:7` vs `dashboard/server.py:255`); (3) `core/sqlite_utils.py:25` e `core/memory_store.py:67` usano `sqlite3.connect` manuale (falsi positivi AST ma migliorabili come stile); (4) `core/plugin_loader.py` e `core/action_loader.py` hanno 106 import locali dinamici non risolti staticamente. |

### Indicatori Sintetici del Codebase (Verificati)

| Metrica | Valore Osservato | Fonte |
|---|---:|---|
| File Python di produzione | `422` | `00_TELEMETRIA_GROUND_TRUTH.md:43` |
| File Python di test (`tests/`) | `222` | `00_TELEMETRIA_GROUND_TRUTH.md:44` |
| `TOOL_DECLARATIONS` statiche (`main.py`) | `29` | `main.py:511-1183` |
| `_BUILTIN_HANDLERS` (`runtime/tool_dispatcher.py`) | `30` | `runtime/tool_dispatcher.py:731-762` |
| Azioni auto-discovered (`actions/`) | `101` (`0` invalide) | `core/action_loader.py` + verifica AST/loader |
| Plugin auto-discovered (`plugins/`) | `20` (`0` invalidi; `19` sandboxed, `1` in-process `gev`) | `core/plugin_loader.py` + verifica loader |
| Task meta-tools (`TaskOrchestrator`) | `4` (`delegate_task`, `list_tasks`, `cancel_task`, `get_task_result`) | `core/task_orchestrator.py:14-69` |
| Violazioni Ruff totali | `824` (`504` auto-fixable) | `00_TELEMETRIA_GROUND_TRUTH.md:465-466` |
| Type checker `mypy` in `.venv` | Non installato (`No module named mypy`) | `00_TELEMETRIA_GROUND_TRUTH.md:555` |
| Esito `pytest` completo | Exit code `1` (`1` FAIL: `test_a01_hud_bridge_enforces_ephemeral_token`) | `00_TELEMETRIA_GROUND_TRUTH.md:341,382-427` |

---

## 2. Mappa Completa e Verificata dei Sottosistemi (25 Sottosistemi)

L'analisi strutturale dell'albero di `C:\Users\PC\Downloads\jarvis-vii-app` identifica **25 sottosistemi** distinti (esclusi `.venv`, `node_modules`, `my-prompt-library` e cache).

| # | Sottosistema | Ruolo Principale | Entry Point / API Chiave | File Chiave (`path:line`) | Dipendenze Principali |
|---:|---|---|---|---|---|
| 1 | **Desktop Bootstrap & Live Core** | Avvio app, wiring dipendenze, loop sessione Gemini Live / testo | `main()` (`main.py:5376`), `JarvisLive` (`main.py:1223`) | `main.py:1-5529`, `core/windows_process_bootstrap.py` | `PyQt6`, `google-genai`, `runtime/`, `core/`, `ui.py` |
| 2 | **Runtime Loop, Audio I/O & Tool Dispatch** | Gestione sessione Live, coda FIFO con watchdog, audio stream, dispatch tool | `run_session_loop()` (`runtime/live_session.py:373`), `execute_tool_impl()` (`runtime/tool_dispatcher.py:857`) | `runtime/live_session.py`, `runtime/tool_dispatcher.py`, `runtime/command_queue.py`, `runtime/audio_io.py` | `asyncio`, `sounddevice`, `core/cancel_signal.py` |
| 3 | **Desktop UI Shell (PyQt6)** | Finestra principale, dock, stack HUD/GEV/Browser/3D, segnali thread-safe | `JarvisUI` (`ui.py:4474`), `MainWindow` (`ui.py:1056`) | `ui.py:1-5028`, `ui_components/theme.py`, `ui_components/overlays.py` | `PyQt6`, `PyQt6-WebEngine`, `core/ui_panels.py` |
| 4 | **UI Dialogs & HUD Host** | Host browser HUD/Iris, browser integrato sicuro, dialog impostazioni e connessioni | `load_hud_browser()` (`ui_components/hud_host.py:154`), `build_browser_panel()` (`ui_components/hud_host.py:189`) | `ui_components/hud_host.py`, `ui_components/settings_dialog.py`, `ui_components/connections_dialog.py` | `PyQt6-WebEngine`, `QWebChannel`, `core/browser_url.py` |
| 5 | **Web HUD Bridge & SPA 3D** | Server HTTP/SSE loopback su `:8765`, telemetria real-time, overlay Iris iframe | `HudBridge` (`core/hud_bridge.py:44`) | `core/hud_bridge.py`, `core/jarvis_hud.html` | stdlib `http.server`, `psutil`, `core/gpu_metrics.py` |
| 6 | **HUD React Artifact (Dormiente)** | Build Vite compilata non collegata al runtime corrente (manca `src/`) | `jarvis-hud-react/dist/index.html` | `jarvis-hud-react/dist/index.html:1-14` | `node_modules/` (statico) |
| 7 | **3D Holographic Viewer & Gen** | Scena Three.js/Rapier WASM in QWebChannel, export STL, generazione 3D locale/Tripo3D | `ViewerBridge` (`ui_components/hud_host.py:64`), `save_screenshot()` (`core/viewer3d.py:49`) | `core/viewer3d.py`, `core/local_3d_gen.py`, `core/local_3d_worker.py`, `core/model_gen.py`, `core/stl_export.py`, `assets/viewer3d/` | `QWebEngineView`, `trimesh`/`skimage`, Tripo3D |
| 8 | **Avatar & Viseme Engine** | Testa olografica QPainter software-rendered (`hud_style="face"`) + visemi | `core/avatar.py`, `VisemeStream` (`core/viseme.py:206`) | `core/avatar.py`, `core/avatar_mesh.py`, `core/viseme.py` | `PyQt6`, `numpy` |
| 9 | **Action Registry & Built-in Actions** | Auto-discovery AST/lazy di `actions/*.py` (`101` azioni con `TOOL`), risk class & conferma | `discover_actions()` (`core/action_loader.py`) | `core/action_loader.py`, `actions/*.py` (`142` file) | `core/harness/capabilities.py`, `core/guardrails.py` |
| 10 | **Plugin System & Sandbox** | Discovery `plugins/*.py` (`20` plugin), isolamento opzionale via sottoprocesso JSON IPC | `PluginRegistry` (`core/plugin_loader.py:52`) | `core/plugin_loader.py`, `core/plugin_sandbox.py`, `core/_plugin_sandbox_worker.py`, `plugins/*.py` | `subprocess`, `importlib.util` |
| 11 | **God's Eye View (GEV) + MCP** | Globo 3D Cesium/Vite su `:4173`, client MCP stdio (30+ tool geo/storici), layer control | `PLUGIN` (`plugins/gev_plugin.py:68`), `McpStdioClient` (`plugins/_gev_mcp_client.py`) | `plugins/gev_plugin.py`, `plugins/_gev_mcp_client.py`, `core/gev_commands.py`, `core/geo_router.py`, `core/gev_chrome.py`, `core/gev_layers.py`, `gods-eye-view-main/` | Node.js portatile `.node/node.exe`, Vite, Playwright/Chrome |
| 12 | **Brain Router & Local Providers** | Switch `gemini`/`local`/`pipeline`; adapter intercambiabili LLM/STT/TTS con retry e OTel | `BrainRouter` (`core/brain_router.py:52`), `PipelineEngine` (`providers/engine_pipeline.py`) | `core/brain_router.py`, `providers/*.py` (`12` file), `core/llm_engine.py`, `core/llm_client.py` | `httpx`, `openai`, Ollama `:11434`, Whisper, Piper, `opentelemetry-api` |
| 13 | **Intent, Tool & Prompt Routing** | Selezione tool per keyword, disambiguazione intenti gioco/file/OCR, profili prompt | `ToolRouter` (`core/tool_router.py:319`), `route_tool()` (`core/intent_router.py`) | `core/tool_router.py`, `core/intent_router.py`, `core/prompt_router.py` | Pure Python (`re`) |
| 14 | **Voice, Audio, STT/TTS & Wake Word** | Selezione device WASAPI/DirectSound/MME, dettatura, TTS locale, wake word ONNX, echo guard | `audio_devices`, `WhisperSTT`, `VoiceTransport` (`core/voice_transport.py`) | `core/stt.py`, `core/tts.py`, `core/wake_word.py`, `core/audio_devices.py`, `core/echo.py`, `core/accessibility.py`, `core/hotkey.py` | `sounddevice`, `faster-whisper`, `pyttsx3`, `openWakeWord` |
| 15 | **Memory, Config & SQLite Store** | Memoria a lungo termine JSON, config/preferenze, DB SQLite WAL pooled con checkpoint | `MemoryStore` (`core/memory_store.py:49`), `open_sqlite()` (`core/sqlite_utils.py:12`) | `memory/memory_manager.py`, `memory/config_manager.py`, `core/memory_store.py`, `core/sqlite_utils.py`, `core/pattern_learner.py` | `sqlite3`, `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` |
| 16 | **Task Orchestrator & Workers** | Delega asincrona (`writer`, `browser`), pool max 2 browser embedded, eventi verso HUD | `TaskOrchestrator` (`core/task_orchestrator.py:74`) | `core/task_orchestrator.py`, `core/task_manager.py`, `core/task_workers.py`, `core/task_worker_impl.py`, `core/task_browser_pool.py`, `core/worker_llm.py`, `core/task_runner.py` | `asyncio`, `%USERPROFILE%\.jarvis-vii\tasks.json` |
| 17 | **Hardware Symbiosis & Context** | Telemetria CPU/RAM/GPU/processi/rete/appunti/monitor, finestra attiva, personalità adattiva | `SymbiosisHub` (`core/symbiosis_hub.py:17`), `get_context_engine()` (`core/context_awareness.py`) | `core/symbiosis_hub.py`, `core/system_pulse.py`, `core/process_master.py`, `core/network_security.py`, `core/clipboard_intelligence.py`, `core/multi_monitor.py`, `core/hw_metrics.py`, `core/gpu_metrics.py`, `core/context_awareness.py`, `core/proactive_engine.py`, `core/personality_engine.py`, `core/focus_mode.py` | `psutil`, `pygetwindow`, `pywin32`, `nvidia-smi` |
| 18 | **Connectors, OAuth & Skills** | Catalogo 6 connettori esterni, OAuth loopback PKCE, `SecretStore` DPAPI, skill `SKILL.md` | `get_runtime()` (`core/jarvis_runtime.py:113`), `ConnectorRegistry` (`core/connectors.py`) | `core/jarvis_runtime.py`, `core/connectors.py`, `core/oauth_flow.py`, `core/mcp_transport.py`, `core/public_apis_catalog.py`, `core/skills.py`, `core/skill_router.py`, `connectors/catalog/*.json`, `skills/*/SKILL.md` | `SecretStore` (DPAPI), `httpx`, `public-apis-mcp` |
| 19 | **n8n Integration (Bridge, ToolServer, Outbox)** | Chiamate outbound HTTPS verso n8n, polling outbox, endpoint locale inbound `tool_server` (`:8767`) | `OutboxPoller` (`core/n8n_outbox.py:58`), `serve()` (`core/tool_server.py:158`) | `actions/n8n_bridge.py`, `core/n8n_outbox.py`, `core/tool_server.py`, `core/mcp_server.py`, `docs/n8n/` | `httpx`, `SecretStore` (`n8n:webhook`, `n8n:tool_token`) |
| 20 | **Security, Guardrails & Harness** | Policy subprocess/path/terminale, redazione segreti, `outcome` anti-injection, approval harness | `install_subprocess_guards()`, `TerminalAgent`, `HarnessRuntime` | `core/guardrails.py`, `core/secret_store.py`, `core/api_keys.py`, `core/audit_log.py`, `core/confirm.py`, `core/outcome.py`, `core/terminal_guard.py`, `core/terminal_agent.py`, `core/harness/*` | `cryptography`, `PyYAML`, `config/*.yaml` |
| 21 | **Computer Use, Browser & Gaming Agents** | Automazione desktop/browser DOM, OCR, loop agenti e agente gioco Subway Surfers | `ComputerAgent`, `ComputerLoop` (`core/computer_loop.py`), `BrowserAutomation` (`core/browser_automation.py`) | `core/computer_use.py`, `core/computer_loop.py`, `core/computer_vision.py`, `core/computer_input.py`, `core/browser_automation.py`, `core/game_loop.py`, `agents/*.py` (`12` file) | `playwright`, `pyautogui`, `pytesseract`, `mss` |
| 22 | **Remote Control, Phone & Social** | Dashboard mobile HTTPS+AES-256-GCM (`:8000`->`:8001`), bridge WS `:8766`, Telegram/Social opt-in | `DashboardServer` (`dashboard/server.py`), `start_server()` (`core/ws_server.py:280`) | `dashboard/server.py`, `dashboard/static/`, `core/ws_server.py`, `core/phone_channel.py`, `core/message_router.py`, `core/account_manager.py`, `core/social_publishers.py` | `fastapi`, `uvicorn`, `cryptography`, `websockets` |
| 23 | **Intellectual Core, Fables & Copilot** | Flussi Fables (`--simulate`/`--live`), handoff Copilot SQLite, loop critico bozze | `_handle_fables_cli()` (`main.py:5174`), `handle_copilot_handoff_cli()` | `core/internal_workflow.py`, `core/fables_live*.py`, `core/fables_world.py`, `core/copilot_bridge.py`, `core/intellectual_core.py`, `core/critic_loop.py`, `core/chat_orchestrator.py` | `MemoryStore`, SQLite |
| 24 | **Headless Kernel & Server (Disconnessi)** | Primitivi kernel async, `ConversationOrchestrator`, `AgentRegistry`, API FastAPI `/task` (`:8765`) | `Kernel` (`kernel/lifecycle.py:26`), `create_app()` (`server/app.py:41`) | `kernel/*.py`, `orchestrator/*.py`, `adapters/terminal.py`, `capabilities/*.py`, `server/*.py` | `fastapi`, `uvicorn`, `pydantic`, `sqlite3` |
| 25 | **Observability, Diagnostics & Polyglot Sidecars** | Logging multi-handler redatto, throttler, reporter, `diagnostics.py`, sidecar Rust/.NET JSON-RPC | `setup_logging()` (`core/logging_config.py:89`), `Diagnostics` (`diagnostics.py:39`), `run_optional_sidecar()` (`core/sidecar_runtime.py:216`) | `diagnostics.py`, `core/logging_config.py`, `core/log_filters.py`, `core/log_throttler.py`, `core/log_reporter.py`, `core/log_diagnostic.py`, `sidecars/*`, `benchmarks/*` | `psutil`, `requests`, Rust/Cargo, .NET 8 |

---

## 3. Matrice Stato di Salute per Sottosistema

Classificazione rigorosa basata sulle evidenze osservate nei file sorgente, nella configurazione CI (`.github/workflows/quality-tests.yml`) e nei risultati di `00_TELEMETRIA_GROUND_TRUTH.md`.

| Sottosistema | Stato Salute | Evidenze Statiche e di Test | Note / Gap Rilevati |
|---|---|---|---|
| **1. Desktop Bootstrap (`main.py`)** | **PARZIALE** | Wiring completo in `main.py:1223-1530` e `main.py:5376-5476`. `test_startup.py` in CI (`quality-tests.yml:63`). | Monolite da `5529` LOC (`974` branch); nessuna sessione Gemini Live verificata in questa analisi (`DA VALIDARE LIVE`). |
| **2. Runtime Loop & Tool Dispatcher (`runtime/`)** | **PARZIALE** | `runtime/tool_dispatcher.py:857-926` ben strutturato e coperto da test di wiring. | Disallineamento minore tra `TOOL_DECLARATIONS` (`29`) e `_BUILTIN_HANDLERS` (`30`): `search_memory` non è in `TOOL_DECLARATIONS` (`main.py`), `save_memory` è intercettato solo nel fastpath. |
| **3. Desktop UI PyQt6 (`ui.py`)** | **PARZIALE** | Architettura segnali/slot thread-safe (`ui.py:1496-1566`), estrazione parziale in `ui_components/`. | `5028` LOC residui; richiede sessione GUI interattiva reale (`QT_QPA_PLATFORM=windows`, non verificato in CI offscreen). |
| **4. UI Host & Browser Integrato (`ui_components/`)** | **DA VALIDARE LIVE** | `_SafeBrowserPage`, `_HudBrowserPage`, `ViewerBridge` implementati (`ui_components/hud_host.py:53-166`). | Caricamento QtWebEngine reale, Iris iframe (`mira-humanoid.vercel.app`) e gioco interattivo marcati `DA VALIDARE LIVE` (`OPEN_QUESTIONS.md:66-96`). |
| **5. Web HUD Bridge (`core/hud_bridge.py`)** | **ROTTO** *(test)* / **DA VALIDARE LIVE** | `HudBridge` serve `core/jarvis_hud.html` su `:8765` con token effimero (`core/hud_bridge.py:93-265`). | **P0**: `tests/test_audit_remediation.py:205` (`test_a01_hud_bridge_enforces_ephemeral_token`) fallisce su Windows con `ConnectionAbortedError: [WinError 10053]` (`00_TELEMETRIA_GROUND_TRUTH.md:382-413`). |
| **6. HUD React (`jarvis-hud-react/`)** | **ROTTO** *(disconnesso)* | Contiene solo `dist/` (`index.html`, bundle JS/CSS) e `node_modules/`. | Nessun file `src/` presente e nessun riferimento da `core/hud_bridge.py` o `ui.py`: artefatto orfano/abbandonato rispetto a `core/jarvis_hud.html`. |
| **7. 3D Viewer & Gen (`core/viewer3d.py`, `local_3d_gen.py`)** | **PARZIALE** | `save_screenshot` ora presente in `core/viewer3d.py:49` (a differenza di quanto dice `LIMITI.md:23-24`); `tests/test_viewer3d.py` presente. | Escluso dalla CI offscreen (`--ignore=tests/test_viewer3d.py` in `.github/workflows/quality-tests.yml:40`); rendering GPU/WebGL `DA VALIDARE LIVE`. |
| **8. Avatar & Viseme (`core/avatar.py`, `viseme.py`)** | **PARZIALE** | `core/avatar.py` integrato opt-in (`hud_style="face"`). | `core/viseme.py` risulta candidato orfano in `00_TELEMETRIA_GROUND_TRUTH.md:262` (`push_visemes` non cablato in `ui.py`, `LIMITI.md:15-16`). |
| **9. Action Registry (`core/action_loader.py`)** | **VALIDATO** *(offline)* | `101` azioni scoperte con `0` errori; AST static discovery con lazy load (`core/action_loader.py:216-300`); `strip_meta()` protegge schema vendor. | Esecuzione effettiva delle azioni con effetti reali su OS/rete `DA VALIDARE LIVE`. |
| **10. Plugin System (`core/plugin_loader.py`)** | **VALIDATO** *(offline)* | `20` plugin validi, `0` invalidi; default `sandboxed=True` (`core/plugin_loader.py:48`). | Confine OS sandbox non completo (`LIMITI.md:12-14`: gira sotto lo stesso utente Windows). |
| **11. GEV + MCP (`plugins/gev_plugin.py`)** | **DA VALIDARE LIVE** | `gev` configurato con `sandboxed=False`, `McpStdioClient` + Vite `:4173`; `test_gev_plugin.py` passa offline (`TEST_REPORT.md:19`). | Rendering Cesium, 30 tool MCP live, Chrome/Node runtime reale `DA VALIDARE LIVE`. Rischio attesa lunga se `node_modules` manca (`TIMEOUT` fino a 690 s documentato in `TEST_REPORT.md:54`). |
| **12. Brain Router & Providers (`providers/`)** | **PARZIALE** | `BrainRouter` (`core/brain_router.py`), `PipelineEngine` (`providers/engine_pipeline.py`), `test_provider_contracts.py`. | `core/llm_engine.py:171,456` solleva `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`. Pipeline vocale Ollama/Whisper/Piper `DA VALIDARE LIVE`. |
| **13. Intent, Tool & Prompt Routing** | **VALIDATO** *(offline)* | `core/tool_router.py` (keyword routing fail-open su tool non mappati), `core/intent_router.py`, `core/prompt_router.py`. | Copertura test dedicata passata; efficacia semantica in conversazione reale `DA VALIDARE LIVE`. |
| **14. Voice, Audio, STT/TTS & Wake Word** | **DA VALIDARE LIVE** | Discovery/probe audio fuori dal thread UI (`core/audio_devices.py`), `WhisperSTT`, `VoiceTransport`. | Microfono, backend audio Windows (WASAPI/DirectSound/MME) e OpenWakeWord ONNX `DA VALIDARE LIVE` (`OPEN_QUESTIONS.md:46-48`). |
| **15. Memory & SQLite (`core/memory_store.py`)** | **VALIDATO** *(offline)* | WAL mode, `busy_timeout=5000`, `PRAGMA foreign_keys=ON`, pool per thread con `weakref.finalize` (`core/memory_store.py:93-99`). | Eseguire verifica integrità e performance concorrente su workload reali. |
| **16. Task Orchestrator (`core/task_orchestrator.py`)** | **VALIDATO** *(offline)* | 4 meta-tool registrati in `main.py`, pool browser max 2, stato in `~/.jarvis-vii/tasks.json`. | Persistenza JSON in chiaro (`readme.md:590-592`); run reali di `writer`/`browser` `DA VALIDARE LIVE`. |
| **17. Symbiosis Hub & Context (`core/symbiosis_hub.py`)** | **PARZIALE** | Thread-safe snapshot, freshness check, privacy filtering nomi processi (`core/context_awareness.py:85-93`). | `actions/proactive.py` orfano legacy rispetto a `core/proactive_engine.py`; permessi rete Windows per alcune metriche `DA VALIDARE LIVE`. |
| **18. Connectors, OAuth & Skills (`core/connectors.py`)** | **PARZIALE** | 6 connettori in `connectors/catalog/`, 4 skill in `skills/`, OAuth PKCE loopback (`core/oauth_flow.py`), DPAPI `SecretStore`. | Flussi OAuth reali e chiamate API verso Gmail/Calendar/Spotify/Canva/Higgsfield `DA VALIDARE LIVE`. |
| **19. n8n Integration (`core/n8n_outbox.py`, `tool_server.py`)** | **PARZIALE** | `OutboxPoller` outbound-only + `tool_server.py` loopback `:8767` autenticato (`X-JARVIS-TOKEN`). | `OutboxPoller._seen` è un `set` in RAM senza limite massimo né persistenza (`core/n8n_outbox.py:73,154`); `tool_server.py` non avviato da `main.py`; workflow n8n reali `DA VALIDARE LIVE`. |
| **20. Security, Guardrails & Harness** | **VALIDATO** *(offline)* | `install_subprocess_guards()`, `TerminalGuard`, `RedactSensitiveFilter`, `core/outcome.py`, `core/harness/*`, suite `test_phase4_remediation.py`. | `eval`/`exec` ridotto a falsi positivi (`ui.py:1604` è `QMenu.exec()`), ma restano `215` chiamate `subprocess` e `165` `except: pass` da monitorare. |
| **21. Computer Use & Gaming (`core/computer_loop.py`)** | **PARZIALE** | `JARVIS_COMPUTER_LOOP=0` default; gating window/processo + emergency stop `Ctrl+Alt+Esc` (`runtime/tool_dispatcher.py:105-119`). | Test solo con mock (`readme.md:422-425,514-515`); esecuzione reale desktop/Playwright `DA VALIDARE LIVE`. |
| **22. Dashboard & WebSocket (`dashboard/server.py`, `ws_server.py`)** | **PARZIALE** | AES-256-GCM (PBKDF2 200k), bind loopback di default (`127.0.0.1`), `allow_lan` richiede TLS (`dashboard/server.py:1101-1104`). | `ws_server.py` (`:8766`) non avviato da `main.py`; `DashboardServer` in HTTPS LAN non testato su browser reale mobile (`LIMITI.md:17-18`, `DA VALIDARE LIVE`). |
| **23. Intellectual Core, Fables & Copilot** | **PARZIALE** | CLI `--simulate-fables-workflow` e `--copilot-handoff` cablate in `main.py:5174-5432`, persistenza SQLite idempotente. | Esecuzione `--live-fables-workflow` bloccata fino a mapping UI `config/fables_forms.json` (`readme.md:391-394`, `DA VALIDARE LIVE`). |
| **24. Headless Kernel & Server (`kernel/`, `orchestrator/`, `server/`)** | **PARZIALE** *(disconnesso)* | Codice pulito, ben tipizzato, `EventBus`, `Kernel`, `ConversationOrchestrator`, `AgentRegistry`, FastAPI `/health,/status,/task`. | **Sottosistema scollegato da `main.py`** (`docs/MODULE_TRIAGE.md:7-9`). `server/app.py:144` usa la porta `8765`, in collisione con `HudBridge` se eseguiti insieme sullo stesso host. |
| **25. Observability, Diagnostics & Sidecars** | **ROTTO / INCOMPLETO** | Logging redatto multi-handler (`core/logging_config.py`), `LogThrottler`, `LogDiagnostic`, `sidecars/` Rust/.NET JSON-RPC v1. | `diagnostics.py` obsoleto/incompleto (7 check); `jarvis.diagnostics.log` non ruota; `mypy` mancante; sidecars health-only e non avviati da Jarvis (`DA VALIDARE LIVE` con binari compilati). |

---

## 4. Diagnosi Profonda del Wiring

Il sistema presenta **tre piani di esecuzione distinti**, solo uno dei quali è attivo al lancio standard (`python main.py`):

```mermaid
flowchart TD
    User["Utente (Voce / Chat HUD / Tray / Mobile)"] --> Main["main.py (JarvisLive + main())"]
    Main --> UI["ui.py (JarvisUI / MainWindow PyQt6)"]
    UI --> HudHost["ui_components/hud_host.py"]
    HudHost --> HudBridge["core/hud_bridge.py (:8765 HTTP/SSE)"]
    HudBridge --> HudHTML["core/jarvis_hud.html (SPA + Iris iframe)"]
    HudHost --> Viewer3D["assets/viewer3d/index.html (QWebChannel)"]
    HudHost --> GEVView["QWebEngineView GEV (:4173)"]

    Main --> Runtime["runtime/ (live_session, tool_dispatcher, command_queue)"]
    Runtime --> GeminiLive["Gemini Live API (cloud audio/tool)"]
    Runtime --> BrainRouter["core/brain_router.py (Ollama /api/chat)"]
    Runtime --> Providers["providers/engine_pipeline.py (opt-in pipeline)"]

    Runtime --> ActionReg["core/action_loader.py (101 actions/*.py)"]
    Runtime --> PluginReg["core/plugin_loader.py (20 plugins/*.py)"]
    Runtime --> TaskOrch["core/task_orchestrator.py (4 meta-tools)"]
    Runtime --> Builtin["runtime/tool_dispatcher.py (30 _BUILTIN_HANDLERS)"]

    PluginReg --> GEVPlugin["plugins/gev_plugin.py (sandboxed=False)"]
    GEVPlugin --> GEVProc["gods-eye-view-main/_gev-clone (Node/Vite :4173 + MCP stdio)"]

    Main --> Dash["dashboard/server.py (:8000 -> :8001 HTTPS)"]
    Main --> RuntimeSingletons["core/jarvis_runtime.py (Connectors, Skills, Outbox)"]
    RuntimeSingletons --> Outbox["core/n8n_outbox.py (HTTPS polling)"]

    ReactHUD["jarvis-hud-react/dist (ORFANO - non servito)"] -. disconnesso .-> HudBridge
    ServerApp["server/app.py (:8765 FastAPI)"] -. disconnesso / conflitto porta .-> Main
    KernelOrch["kernel/ + orchestrator/ + adapters/"] -. disconnesso (solo test/headless) .-> Main
    WSServer["core/ws_server.py (:8766)"] -. standalone / non avviato .-> Main
    ToolServer["core/tool_server.py (:8767)"] -. standalone / non avviato .-> Main
```

### 4.1 Flusso Reale `main.py` ↔ `ui.py` ↔ Tool Gemini/Ollama

1. **Bootstrap (`main.py:5376-5476`)**: `main()` configura logging e subprocess guard, istanzia `JarvisUI("face.png")`, collega `actions_bridge.set_ui(ui)` (`main.py:5435-5436`), avvia il thread daemon `runner()` che attende l'API key (`ui.wait_for_api_key()`) e crea `JarvisLive(ui)`.
2. **UI ↔ Live Coupling (`main.py:1255-1264` & `main.py:1471-1496`)**: `JarvisLive.__init__` inietta direttamente decine di callback su `self.ui` (`on_text_command`, `on_remote_clicked`, `on_interrupt`, `on_voice_change`, `get_plugins`, `get_connectors`, `hud_command`) e sovrascrive `self.ui.set_state` (`main.py:1523-1529`) per propagare lo stato sia a Qt sia a `HudBridge`.
3. **Raccolta Dichiarazioni Tool (`main.py:4218-4251`)**: `_all_tool_declarations()` unisce:
   - `TOOL_DECLARATIONS` (`29` tool statici in `main.py:511-1183`)
   - `self._action_registry.get_tool_declarations()` (`101` tool da `actions/*.py`)
   - `self._plugin_registry.get_tool_declarations()` (`20` plugin da `plugins/*.py` + eventuali `extra_tool_declarations` come i ~30 tool `gev_mcp_*` di GEV)
   - `TASK_TOOL_DECLARATIONS` (`4` tool di `TaskOrchestrator`)
   Totale: **154+ dichiarazioni** (di base senza filtro, o filtrate da `ToolRouter` se `JARVIS_TOOL_ROUTING=1`). In modalità `local` (Ollama), `main.py:4267-4279` usa `select_for_request()` + `ollama_tool_declarations()` (`core/brain_router.py:22-49`).
4. **Ordine di Dispatch (`runtime/tool_dispatcher.py:885-908`)**:
   - `_apply_pre_execution_gates()` (`runtime/tool_dispatcher.py:398-424`) verifica conferme per `agent_loop`, `terminal_run`, `computer_input`, `open_app_via_terminal`, `fix_github_issue`, `shutdown_jarvis` e azioni `destructive`.
   - `_fastpath_response()` (`runtime/tool_dispatcher.py:427-453`) gestisce `save_memory` (scrittura sincrona in memoria), `terminal_run` e `open_app_via_terminal` in background.
   - Risoluzione esecutore: `_ORCHESTRATOR_TOOLS` → `_action_registry.has(name)` → `_BUILTIN_HANDLERS` → `_plugin_registry.has(name)`.
5. **Anomalia di Wiring Rilevata (`TOOL_DECLARATIONS` vs `_BUILTIN_HANDLERS`)**:
   - `search_memory` è definito in `_BUILTIN_HANDLERS` (`runtime/tool_dispatcher.py:733,460`), ma **non è dichiarato** in `TOOL_DECLARATIONS` (`main.py:511-1183`) né in `actions/` (`search_memory in actions: False`). Risultato: nessun modello (né Gemini né Ollama) riceve lo schema di `search_memory` e il relativo handler è di fatto irraggiungibile via tool call LLM.
   - `screen_process` è presente in `_BUILTIN_HANDLERS` (`runtime/tool_dispatcher.py:745`) ed escluso esplicitamente in `ToolRouter.HIDDEN_TOOLS` (`core/tool_router.py:22`), ma viene aggiunto a `_core_names` (`main.py:1406`) per evitare collisioni di nome.

### 4.2 Wiring `plugins/` ↔ `gods-eye-view-main/` ↔ `ui.py`

- **Plugin Sandbox (`core/plugin_loader.py:48,188-197`)**: tutti i plugin hanno `sandboxed = True` per default (eseguiti in sottoprocesso isolato tramite `core/plugin_sandbox.py` + `core/_plugin_sandbox_worker.py`).
- **Eccezione GEV (`plugins/gev_plugin.py:70`)**: `PLUGIN["sandboxed"] = False`. Viene eseguito in-process sul thread daemon `gev-start` (`main.py:1466-1470`) perché deve mantenere un processo Node/Vite (`gods-eye-view-main/_gev-clone` su `127.0.0.1:4173`), un client MCP stdio (`plugins/_gev_mcp_client.py`) e comunicare con `QWebEngineView` tramite segnali Qt (`_gev_send_sig`, `_gev_show_sig` in `ui.py:1510-1515`).
- **Rischio Strutturale**: come evidenziato anche in `TEST_REPORT.md:53-54`, quando `gev` è abilitato, `_build_config()` chiama `PluginRegistry.get_tool_declarations()` sincronicamente sull'event loop di sessione, e `get_extra_tool_declarations()` attende `_startup_finished` (che in teoria può attendere `INSTALL_TIMEOUT_SEC + STARTUP_TIMEOUT_SEC` se `node_modules` manca e parte `npm ci`).

### 4.3 Wiring `connectors/`, `server/`, `dashboard/`, `core/ws_server.py`, `core/tool_server.py`, `jarvis-hud-react/`

| Componente | Stato Collegamento a `main.py` | Porta / Trasporto | Osservazione Forense |
|---|---|---|---|
| `core/hud_bridge.py` + `core/jarvis_hud.html` | **Collegato e avviato** (`runtime/live_session.py:121`) | `127.0.0.1:8765` (HTTP + SSE) | Serve l'HUD HTML effettivo mostrato dentro `_hud_browser_view` (`ui_components/hud_host.py:165`). |
| `jarvis-hud-react/` | **DISCONNESSO (Orfano)** | N/A | Contiene solo `dist/` precompilata e `node_modules/`, nessun `src/` nel repo, nessun riferimento da `core/` o `ui.py`. |
| `dashboard/server.py` | **Collegato e avviato** (`runtime/live_session.py:164-170`) | `8000` (HTTP redirect) / `8001` (HTTPS) | Mobile remote control con pairing key + AES-256-GCM. |
| `core/jarvis_runtime.py` (`connectors` + `skills` + `n8n_outbox`) | **Collegato e avviato** (`runtime/live_session.py:176-188`) | HTTPS outbound / `public-apis` MCP | `OutboxPoller` attivo se `config/n8n.json` ha `outbox.enabled=true`. |
| `core/tool_server.py` | **STANDALONE (non avviato da `main.py`)** | `127.0.0.1:8767` | Espone `/tools`, `/health`, `/tool/<name>` per n8n → Jarvis (solo azioni `read`/`write` non distruttive). Richiede avvio manuale separato (`python -m core.tool_server`). |
| `core/ws_server.py` | **STANDALONE (non avviato da `main.py`)** | `127.0.0.1:8766` | WebSocket autenticato per chat Gemini/plugin. Non importato da `main.py` o `ui.py`. |
| `core/mcp_server.py` | **STANDALONE (non avviato da `main.py`)** | `stdio` JSON-RPC (`PROTOCOL_VERSION = "2025-03-26"`) | Espone le azioni non distruttive come server MCP (`python -m core.mcp_server`). |
| `server/app.py` | **STANDALONE (non avviato da `main.py`)** | `127.0.0.1:8765` (FastAPI) | **Collisione di porta** con `HudBridge` (`8765`) se avviato insieme a `main.py` senza override porta. |
| `kernel/` + `orchestrator/` + `adapters/` | **DISCONNESSO (solo headless/test)** | In-process async | Architettura pulita alternativa a `JarvisLive` (`docs/MODULE_TRIAGE.md:7-8`), non ancora integrata nel runtime desktop. |

---

## 5. Analisi del Drift: Documentazione vs Codice Attuale (Post-Phase 5)

Il confronto diretto tra i documenti nella root/`docs/` e i sorgenti attuali evidenzia un **drift significativo** dovuto alle numerose fasi incrementali e fusioni storiche (Mark-LII → Mark-LIV → Mark-LVI → JARVIS VII Phases 1–5):

| Documento | Affermazione nella Documentazione | Realtà Verificata nel Codice Attuale | Tipo di Drift |
|---|---|---|---|
| `LIMITI.md:23-25` | *"3 test viewer3d rossi (preesistenti nella baseline origin/main): `ui.py` chiama `core.viewer3d.save_screenshot` che non esiste"* | `core/viewer3d.py:49` **implementa** `save_screenshot(data_url, output_dir=None) -> Path`, e `tests/test_viewer3d.py:313-385` la testa con 4 test dedicati. | **Falso / Obsoleto** (bug già risolto nel codice, documento non aggiornato) |
| `LIMITI.md:30` | *"README root di B obsoleto sulle skill"* | `readme.md` è già stato sostituito dal README di JARVIS VII, e `skills/` + `core/skills.py` + `actions/use_skill.py` sono integrati. | **Storico / Confuso** |
| `CLAUDE-HUD.md:58-120` | Elenca ~56 moduli in `core/` (es. `core/avatar.py` "nessun riferimento", `core/mcp_server.py`, ecc.) e ~43 file in `actions/`. | `core/` contiene ora **180 file Python** (`45.052` LOC) e `actions/` **142 file Python** (`20.631` LOC, `101` tool `TOOL`). | **Fortemente obsoleto** (fotografia pre-Fase 3/4/5) |
| `PROGRESS.md:1-135` & `OPEN_QUESTIONS.md:1-118` | Tracciano ancora M0–M4 su `ilfenomeno-gif/jarvis-ultimate` (`feat/m00-repo-discovery` .. `feat/m4-gpu-monitor`), finestra `JARVIS — MARK LII`, baseline `125 passed`. | Il repo è `jarvis-vii-app` post-Phase 5 (`1de9761`), finestra rinominata in `"JARVIS VII · IRIS"` (`ui_components/hud_host.py:177`), suite test da 222 file (`tests/`). | **Fotografia storica disallineata** |
| `IMPLEMENTATION.md:3-15` | Riporta repo `jarvis-new-gen` (`Mark-LIV-main/`) e nota Fase 1 del `2026-10-28` con `596 passed` senza TTS locale. | Esistono ora `providers/tts_piper.py`, `providers/tts_elevenlabs.py`, `providers/tts_system.py`, `providers/engine_pipeline.py` (Phase 3–5). | **Parzialmente superato** |
| `TEST_REPORT.md:3-65` | Descrive `jarvis-new-era` @ `677f153`, branch `fix/log-redaction`, "solo 8 test suite mirati". | Il repo attuale ha raggiunto commit `1de9761` (*complete phase 5 core mechanics upgrade*), con `tests/test_phase4_remediation.py` e `tests/test_phase5_mechanics.py`. | **Fotografia intermedia superata** |
| `docs/REPO_MAP.md:133-147` | Descrive `JARVIS_MEMORY_POOL` (sottinteso `0` default: *"il default `0` conserva connessioni per operazione"*). | `core/memory_store.py:55-58` imposta il default a **`"1"`** (`os.environ.get("JARVIS_MEMORY_POOL", os.environ.get("JARVIS_SQLITE_POOLED", "1"))`), quindi il pooling SQLite è **attivo di default**. | **Drift tecnico pericoloso** (default invertito rispetto alla doc) |
| `dashboard/server.py:7` vs `:255` | Docstring modulo (`:7`): *"the server refuses to start without TLS rather than quietly serving in clear."* | `_ensure_certs()` (`:255`) ritorna `False` lasciando HTTP in chiaro su `127.0.0.1` (`:1111-1112`), e rifiuta solo `allow_lan=True` senza TLS (`:1101-1104`). | **Incoerenza docstring interna** |
| `readme.md:460` vs `core/hud_bridge.py:52` | Documenta `python -m server.app` su `127.0.0.1:8765` e `HudBridge` su `127.0.0.1:8765` (`readme.md:135`). | Entrambi i server usano la porta **`8765`** come default hardcodato senza avviso di conflitto nella documentazione. | **Conflitto non documentato** |

---

## 6. Inventario delle Criticità Diagnostiche, Osservabilità & Qualità Statica

### 6.1 Bug Riprodotto dalla Telemetria — Fallimento `test_a01_hud_bridge_enforces_ephemeral_token` (P0)

- **Evidenza**: `00_TELEMETRIA_GROUND_TRUTH.md:382-413` (`FAILED tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token` -> `ConnectionAbortedError: [WinError 10053] Connessione interrotta dal software del computer host` alla riga `tests/test_audit_remediation.py:205`).
- **Analisi della Causa Radice**:
  In `tests/test_audit_remediation.py:193-206`, il test esegue una `POST` su `/api/chat` con `data=b'{"text":"hi"}'` (`Content-Length: 13`) e senza `X-HUD-Token`.
  In `core/hud_bridge.py:236-239`:
  ```python
  def do_POST(self):
      if not self._host_ok() or not self._api_authorized():
          return self.send_error(403)
  ```
  `BaseHTTPRequestHandler.send_error(403)` invia gli header `403` e ritorna immediatamente **senza leggere i 13 byte dal socket `self.rfile`**, dopodiché `ThreadingHTTPServer` chiude il socket TCP. Su Windows Winsock, se il client (`http.client` / `urllib`) non ha ancora completato lo svuotamento o riceve `RST` prima di leggere la risposta HTTP, `recv_into` solleva `WinError 10053` (`ConnectionAbortedError`) invece di `HTTPError(403)`.
- **Impatto**: la suite completa `pytest` esce con exit code `1` (anche se `quality-tests.yml` esegue comunque i gate su Windows).

### 6.2 Lacune di `diagnostics.py` (P1)

L'ispezione integrale di `diagnostics.py:1-366` mostra che lo script di diagnostica è limitato e disallineato rispetto all'ecosistema post-Phase 5:
1. **Copertura ristretta a soli 7 check** (`diagnostics.py:324-332`): `Google Gmail`, `Google Calendar`, `GitHub`, `Spotify`, `Vision`, `Terminale`, `App Launcher`.
2. **Sottosistemi critici NON diagnosticati**:
   - Nessun check su **Ollama / local LLM** (`OLLAMA_URL`, modello `qwen2.5:7b` configurato) né sui `providers/` (Whisper STT, Piper TTS).
   - Nessun check su **n8n Bridge / Outbox** (`config/n8n.json`, segreto `n8n:webhook`, endpoint `tool_server` `:8767`).
   - Nessun check su **`HudBridge`** (`core/jarvis_hud.html`, conflitto porta `8765`) o **Dashboard HTTPS** (`config/certs/jarvis.crt`, porta `8000/8001`).
   - Nessun check sull'**integrità SQLite** (`workflows.sqlite3`, `PRAGMA quick_check`, WAL) né su **GEV** (`_gev-clone/.node/node.exe`, `node_modules`).
   - Nessun check su **Audio I/O** (dispositivi WASAPI/DirectSound/MME) o **OpenWakeWord** (modello ONNX).
3. **Effetti collaterali in esecuzione normale (`diagnostics.py:3-4,281-306`)**: lancia davvero `notepad.exe` sul desktop dell'utente (e non lo chiude dopo la verifica del PID!) e invia uno screenshot reale a Gemini Vision se non si passa `--skip-vision`.

### 6.3 Osservabilità & Logging (`core/logging_config.py`, `core/log_reporter.py`, `core/log_diagnostic.py`)

- **Punti forti verificati**:
  - Redazione sensibile multi-livello in `RedactSensitiveFilter` (`core/logging_config.py:23-52`) e `SensitiveDataFilter` (`core/log_filters.py:58-79`) con redazione di header auth, Bearer, token, password, audio/pcm/image e base64 > 200 char.
  - Throttling dei messaggi ripetuti in `LogThrottler` (`core/log_throttler.py:11-78`) con TTL per livello (`WARNING: 30s`, `ERROR: 5s`, `NOTICE: 60s`) e flush periodico.
  - Log strutturato JSONL (`jarvis.session.jsonl`) consumabile da `LogDiagnostic.generate_report()` (`core/log_diagnostic.py:15-53`).
- **Criticità osservate**:
  1. **`jarvis.diagnostics.log` senza rotazione (`core/logging_config.py:145`)**: usa `logging.FileHandler` anziché `RotatingFileHandler`, a differenza di `jarvis.log` (`10MB x 5`), `jarvis.session.jsonl` (`50MB x 3`) e `jarvis.external.log` (`5MB x 2`). In esecuzioni prolungate con errori frequenti il file cresce senza limite.
  2. **`LogReporter` disabilitato di default (`main.py:5391-5393`)**: gli snapshot periodici ogni 300 s partono solo se `JARVIS_LOG_REPORT=1`.
  3. **`print()` residui fuori dal logger**: numerosi moduli (`main.py`, `plugins/gev_plugin.py:211`, `dashboard/server.py:203`, `core/tool_server.py:161`) usano ancora `print(...)` diretti anziché il logger strutturato, sfuggendo a `RedactSensitiveFilter` e `jarvis.session.jsonl` (particolarmente inutile quando avviato con `pythonw.exe`).
  4. **Tracciamento OpenTelemetry solo passivo**: `providers/` emette span `voice.turn`/`voice.stt`/`voice.llm`/`voice.tts`, ma `opentelemetry-sdk` è solo nelle `dev` dependencies (`pyproject.toml:76`) e nessun `TracerProvider` è configurato a runtime (`readme.md:126-128`).

### 6.4 Qualità Statica, Error Handling & Moduli Orfani

- **`165` blocchi `except ...: pass` silenziosi in produzione** (`00_TELEMETRIA_GROUND_TRUTH.md:209-240`), concentrati soprattutto in `ui.py`, `actions/browser_control.py`, `actions/computer_settings.py` e `actions/code_helper.py` (es. `ui.py:1965` nella lettura di `api_keys.json` per camera index, `core/n8n_outbox.py:165,180`).
- **Ruff (`824` errori totali, `00_TELEMETRIA_GROUND_TRUTH.md:430-466`)**: la CI (`.github/workflows/quality-tests.yml:36`) controlla solo 5 regole critiche (`F821,B023,RUF006,S108,S602`), lasciando passare `143` import inutilizzati (`F401`), `212` blocchi import non ordinati (`I001`), `64` `SIM105`, `19` `B904` (`raise` senza `from`), `10` `F841` (variabili inutilizzate, es. `actions/code_helper.py:672`), `3` `B023` (chiusure in loop).
- **Type safety non verificata (`mypy` assente)**: `pyproject.toml:125-139` configura `[tool.mypy]` su 9 package e `pyproject.toml:73` elenca `mypy>=1.11` in `[project.optional-dependencies].dev`, ma `.venv` non ha `mypy` installato (`00_TELEMETRIA_GROUND_TRUTH.md:555`) e la CI non esegue alcun step `mypy`.
- **Stub incompleti in produzione**: `core/llm_engine.py:171,456` solleva `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`.
- **Moduli candidati orfani / legacy (`00_TELEMETRIA_GROUND_TRUTH.md:249-262`)**:
  - `actions/proactive.py` (`ProactiveEngine 2.0` legacy, sostituito da `core/proactive_engine.py` usato in `main.py:109`).
  - `core/installer.py` (`MARK XL — Dependency auto-installer`, sostituito da `core/dependency_installer.py` importato in `main.py:122`).
  - `core/gev_layers.py` (`GEV_LAYER_IDS` duplicati rispetto a `_GEV_LAYERS` in `ui.py:83` — solo riferimento a livello di dizionario parallelo).
  - `core/viseme.py` (`VisemeStream` pronto ma `push_visemes` non collegato in `ui.py`, confermato da `LIMITI.md:15-16`).
  - `core/_plugin_sandbox_worker.py` (invocato dinamicamente come script da `core/plugin_sandbox.py`, quindi falso positivo dell'analisi import statici).
  - `core/safe_calculator.py` (invocato via `subprocess` con `[sys.executable, "-I", "-S", ...]` da `core/coder_agent.py:272`, falso positivo dell'analisi import statici).
  - `benchmarks/bench_*.py` (4 script benchmark CLI eseguiti manualmente).
- **`OutboxPoller._seen` non limitato (`core/n8n_outbox.py:73,154`)**: insieme `set[str]` in RAM che cresce indefinitamente per tutta la vita del processo e si azzera al riavvio (possibile ri-consegna di eventi vecchi al riavvio).

---

## 7. `DA VALIDARE LIVE`

Le seguenti aree **non possono essere certificate** staticamente né tramite suite `pytest` offscreen/mockata e richiedono validazione manuale/live su macchina target Windows con credenziali, hardware e display reali:

1. **Connessione Gemini Live API & Audio Full-Duplex** (`DA VALIDARE LIVE`):
   - Autenticazione con chiave reale, disponibilità effettiva del modello `models/gemini-2.5-flash-native-audio-preview-12-2025` (o `JARVIS_LIVE_MODEL`), latenza vocale, barge-in e riproduzione su driver Windows (`WASAPI`/`DirectSound`/`MME`).
2. **Motore Pipeline Locale (Ollama + Whisper + Piper)** (`DA VALIDARE LIVE`):
   - Switch `"passa al cervello locale"` / `provider_mode="pipeline"`, TTFT reale di `qwen2.5:7b` su GPU/CPU locale, trascrizione `faster-whisper` e sintesi `tts_piper`.
3. **GUI PyQt6 + QtWebEngine + HUD 3D + Iris (`mira-humanoid.vercel.app`)** (`DA VALIDARE LIVE`):
   - Avvio con `QT_QPA_PLATFORM=windows`, verifica visiva di `core/jarvis_hud.html` su `:8765`, animazione splash 705 nodi, comando *"Iris rivelati"* / *"Iris nasconditi"* con auto-click `ENTER` nell'iframe cross-origin, e i test esclusi dalla CI (`tests/test_viewer3d.py`, `tests/test_ui_panels.py`).
4. **Browser Integrato (`M1`–`M3`) & Computer Use** (`DA VALIDARE LIVE`):
   - Caricamento live in `_SafeBrowserPage`, `click_link`, `press_key` su giochi reali (`isTrusted`), lettura vocale `read_page` tramite `pyttsx3` senza sovrapposizione audio Gemini, ed esecuzione `ComputerLoop` (`JARVIS_COMPUTER_LOOP=1`) su finestre reali.
5. **GEV (`gods-eye-view-main`) + 30 Tool MCP** (`DA VALIDARE LIVE`):
   - Avvio di Vite `:4173` con Node portatile `.node/node.exe`, handshake MCP stdio, apertura globo Cesium e comandi geografici/storici in app reale.
6. **n8n Cloud (`jarvis9090.app.n8n.cloud`) & `OutboxPoller`** (`DA VALIDARE LIVE`):
   - Chiamate reali `n8n_bridge` con `config/n8n.json` e segreto DPAPI `n8n:webhook`, verifica polling `OutboxPoller`, ed eventuale esposizione locale di `core/tool_server.py` (`:8767`).
7. **Connettori OAuth Reali & Dashboard HTTPS su LAN** (`DA VALIDARE LIVE`):
   - Flussi `oauth_flow.py` verso Google Workspace (Gmail/Calendar), Spotify, Canva, Higgsfield; pairing QR da smartphone reale su HTTPS `:8001` con certificati self-signed generati in `config/certs/`.
8. **Sidecar Nativi Rust / .NET (`sidecars/`)** (`DA VALIDARE LIVE`):
   - Compilazione e handshake JSON-RPC v1 con binari nativi reali (`JARVIS_POLYGLOT_RUST=1` / `JARVIS_POLYGLOT_DOTNET=1`).

---

## 8. Raccomandazioni Prioritarie per il Master Report

### P0 — Bloccante (Fix Immediato)
1. **Ripristinare il `test_a01_hud_bridge_enforces_ephemeral_token` in `core/hud_bridge.py`**: in `Handler.do_POST()` (`core/hud_bridge.py:238-239`), prima di restituire `403`, drenare con sicurezza fino a `_MAX_BODY` byte da `self.rfile` (o inviare `Connection: close` dopo aver letto il payload piccolo) per evitare il TCP `RST` / `WinError 10053` su Windows e riportare `pytest` al 100% verde.

### P1 — Alta Priorità (Questo Sprint)
2. **Disambiguare le porte di default tra `HudBridge` (`:8765`) e `server/app.py` (`:8765`)**: assegnare a `server/app.py:144` una porta dedicata (es. `8768` o variabile d'ambiente `JARVIS_SERVER_PORT`) e documentare chiaramente la mappa delle porte (`8765` HUD, `8766` WS, `8767` ToolServer, `8768` Server API, `8000/8001` Dashboard, `4173` GEV).
3. **Aggiornare ed estendere `diagnostics.py`**: aggiungere flag `--non-destructive` (che non lasci `notepad.exe` aperto né chiami Vision a pagamento se non richiesto) ed estendere i check a Ollama (`:11434`), `MemoryStore` SQLite (`PRAGMA quick_check`), certificati Dashboard, stato `config/n8n.json` e runtime Node GEV.
4. **Ruotare `jarvis.diagnostics.log` (`core/logging_config.py:145`)**: sostituire `logging.FileHandler` con `RotatingFileHandler` (`maxBytes`, `backupCount`) coerente con gli altri 3 log file.
5. **Chiudere `TODO ADAPTER-EMBED` (`core/llm_engine.py:171,456`)** o esplicitare a livello di capability/health check quando gli embedding non sono supportati senza rischiare `NotImplementedError` a runtime.
6. **Limitare `OutboxPoller._seen` (`core/n8n_outbox.py:73`)**: usare una `collections.deque(maxlen=1000)` (o tabella SQLite `seen_events`) per evitare crescita illimitata della RAM e duplicati post-restart.
7. **Installare e integrare `mypy` nella pipeline CI** (`.github/workflows/quality-tests.yml`), iniziando dai package `kernel/`, `orchestrator/`, `runtime/` e `providers/`.

### P2 — Media Priorità (Prossimo Sprint)
8. **Consolidare l'architettura o dichiarare il piano di migrazione**: decidere il destino di `kernel/`, `orchestrator/`, `adapters/` e `server/` rispetto a `JarvisLive` in `main.py` (es. migrare gradualmente la chat testuale locale su `ConversationOrchestrator`).
9. **Bonificare `jarvis-hud-react/` e i moduli orfani/legacy**: archiviare o rimuovere `jarvis-hud-react/` (privo di `src/` e non servito), `actions/proactive.py`, `core/installer.py`, e allineare `core/gev_layers.py` con `ui.py:83`.
10. **Allineare `TOOL_DECLARATIONS` e `_BUILTIN_HANDLERS`**: dichiarare `search_memory` in `TOOL_DECLARATIONS` o rimuovere l'handler morto in `runtime/tool_dispatcher.py:460,733`.
11. **Allineamento documentale post-Phase 5**: archiviare o aggiornare `LIMITI.md`, `PROGRESS.md`, `OPEN_QUESTIONS.md`, `CLAUDE-HUD.md`, `TEST_REPORT.md` e correggere `docs/REPO_MAP.md:145` sul default `JARVIS_MEMORY_POOL=1`.
12. **Ridurre i `165` `except ...: pass` e i `824` warning Ruff**: partire dai blocchi `except Exception: pass` critici in `ui.py`, `core/n8n_outbox.py` e `actions/browser_control.py` sostituendoli con logging esplicito o `contextlib.suppress` mirati.

### P3 — Bassa Priorità (Debito Tecnico / Igiene)
13. **Pulizia file spuri in root**: rimuovere/archiviare `[NOME RACCONTO].txt`, `ada.txt`, `.gitignore.bak-20261103-230306` e `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html`.
14. **Allineare la docstring di `dashboard/server.py:7`** al comportamento reale loopback HTTP vs `allow_lan` TLS-obbligatorio.
