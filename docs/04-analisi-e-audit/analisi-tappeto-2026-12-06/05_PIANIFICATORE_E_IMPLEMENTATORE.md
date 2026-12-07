# 05 — Pianificatore (`pianificatore`), Implementatore (`implementare`) & `/plan` — JARVIS VII (`2026-12-06`)

- **Data**: `2026-12-06`
- **Branch / HEAD**: `feat/goal-complete-audit-remediation` @ `6a8b05c` (`fix(audio,context): use real-time sounddevice callback playback, fix 50ms premature flush, add calendar backoff`)
- **Working tree osservata**: `M memory/learned_patterns.json`, `m my-prompt-library/prompts.chat` (preesistenti, intatte)
- **Ruolo / Prospettiva**: Milestone **M3 — Planner (`pianificatore`), Implementer (`implementare`) & `/plan`** (`teamwork_implementer`)
- **Metodo di verifica**: Grounding diretto su `00_TELEMETRIA_E_REA_2026-12-06.md`, `BASELINE_TELEMETRY.md`, lettura diretta dei 9 record di `my-prompt-library/prompts.csv`, ispezione read-only di `prompts/copilot_prompt.md`, `docs/03-piani-e-implementazione/` (`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, `IMPLEMENTATION.md`, `impl/ROADMAP.md`, `impl/IMPL-ARCH-001-piattaforma-modulare.md`, `impl/PERF-POLYGLOT-000.md`, `LIMITI.md`) e verifica puntuale `file:line` / AST / grep sui sorgenti live `6a8b05c`. Zero modifiche a codice di produzione, test, configurazioni o policy.

---

## 1. Tabella Prompt `my-prompt-library` & Fonti Applicati

| `CSV Row` / Fonte | `act` / Documento | `for_devs` | `type` | Criteri Estratti & Applicati in M3 |
|---:|---|---|---|---|
| `[1420]` | `Product Planner Agent Role` | `TRUE` | `TEXT` | Scomposizione orientata ai task con ID stabili, checklist tracciabili, sequenziamento milestone, criteri di accettazione testabili e validazione edge-case/cross-cutting. |
| `[1387]` | `System Architect Agent Role` | `TRUE` | `TEXT` | Confini di servizio (DDD / bounded contexts), analisi As-Is vs Target, contratti di interfaccia, trade-off architetturali, path critico e roadmap a fasi. |
| `[524]` | `Project Evaluation for Production Decision` | `FALSE` | `TEXT` | Valutazione su 3 fronti (**Tecnico**, **Formale**, **Pratico**) con verdetto esplicito **Go / Conditional-Go / No-Go** per la produzione. |
| `[3206]` | `Monorepo Boundaries Cleanup` | `FALSE` | `TEXT` | Direzione unidirezionale delle dipendenze (`apps -> packages/services`), eliminazione cicli per estrazione, divieto di fixture cross-workspace e zero riduzione di copertura CI. |
| `[1419]` | `Post-Implementation Audit Agent Role` | `TRUE` | `TEXT` | Audit post-implementazione basato su evidenze: scope completato vs parziale/non verificato, copertura test, rischi di regressione, sicurezza e readiness operativa. |
| `[728]` | `Comprehensive Repository Audit & Remediation Prompt` | `FALSE` | `TEXT` | Mappatura sistematica difetti funzionali, di integrazione, edge-case, gestione errori (`silent_except_pass`), dipendenze circolari e debito statico. |
| `[2273]` | `Implementation Workflow` | `FALSE` | `TEXT` | Controllo stretto dello scope (*inspect before changing*, *implement narrowly*), preservazione stato repository/worktree preesistente, nessuna riduzione di test o guardrail. |
| `[1993]` | `Multi-Agent Coding Workflow & Implementation Prompt Generator` | `FALSE` | `TEXT` | Repeat-check anti-duplicazione, separazione task sequenziali vs paralleli sicuri (zero file overlap), gestione coordinata subagenti. |
| `[2084]` | `App-Builder Harness - Autonomous Coding Agent Prompts` | `FALSE` | `TEXT` | Tracciabilità end-to-end `REQ-ID -> TASK-ID -> file -> CMD -> PASS evidence`, bounded repair loop, sandbox/stop-conditions esplicite senza speculazioni. |
| `prompts/copilot_prompt.md` | `Prompt per GitHub Copilot (VS Code) — Jarvis` *(solo lettura)* | — | Policy/Bozza | Stato `# BOZZA`, vincoli SQLite interno, baseline obsoleta (`-c pytest.ini`, Ruff), stato Fasi 1–10 vs codice reale. |
| `docs/03-piani-e-implementazione/*` | `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, `ROADMAP.md`, `IMPL-ARCH-001`, `PERF-POLYGLOT-000`, `LIMITI.md` | — | Piani | Ciclo `F1→F8`, milestone esagonali `A0–A6`, gate polyglot/SQLite e perimetro `DA VALIDARE LIVE`. |

---

## 2. Production Readiness Evaluation (`[524]`, `[1387]`, `[3206]`)

### 2.1 Verdetto Globale (`[524]` — Technical / Formal / Practical)

> **Verdetto Production Decision (`2026-12-06`)**:
> - **Produzione non presidiata / server 24/7 / multi-utente**: **`NO-GO`** (bloccata da monoliti `main.py`/`ui.py`, orchestratori non convergenti, `server/app.py` disconnesso dal runtime, `181` silent catch, `viewer3d` `screenshot` rotto, `diagnostics.py` cieco sui DB reali e `copilot_prompt.md` in stato `# BOZZA`).
> - **Desktop Developer Preview presidiata su Windows 11**: **`CONDITIONAL-GO`** — condizionato alla chiusura di **H1** (isolamento test `test_gemini_chat_ui.py`, contratto `viewer3d` `screenshot`, check `diagnostics.py`, verifica live audio/GPU WebEngine).

| Fronte (`[524]`) | Stato Epistemico | Evidenza Live (`2026-12-06`) | Valutazione & Verdetto Parziale |
|---|---|---|---|
| **1. Tecnico** (Stabilità, qualità codice, performance) | `OBSERVED` | `compileall` `exit 0`; Ruff CI gate `0` errori; Ruff full **`831`** errori (`536` auto-fix); `pytest` non-live **`2699/2720` passed**, **`1` failed** (`tests/test_gemini_chat_ui.py:288`, order-dependent `#010d14` vs `#010e14`), **`20` skipped**; `181` `silent_except_pass` in `80` file prod; `main.py` (`5,774` LOC) + `ui.py` (`5,375` LOC); `assets/viewer3d/src/viewer.js` privo di `screenshot` (`EV-M0-02`). | **CONDITIONAL / DEGRADATO**: i gate critici CI e i layer core di sicurezza (`TerminalGuard`, `PluginSandbox`, `AgentOS`) funzionano, ma i due God file (`main.py`, `ui.py`), la deriva di stato globale UI nei test e il gap JS/Py `viewer3d` impediscono un `GO` pieno. |
| **2. Formale** (Documentazione, processi, allineamento requisiti) | `OBSERVED` | `prompts/copilot_prompt.md:1,33,35,79-93` è `# BOZZA`, dichiara Fasi 3–10 `DA FARE` nonostante i moduli esistano su disco, e cita `-c pytest.ini` / `pyproject.toml ha BOM` / `Ruff non installato` (tutti falsi al `2026-12-06`); `config/copilot.yaml` (`core/copilot_bridge.py:89`) assente; `IMPL-ARCH-001` fermo ad `A3.7` senza wiring Live (`A4–A6` aperti); `core/memory_store.py:80-83` ha default `JARVIS_MEMORY_POOL=1` nonostante `PERF-POLYGLOT-000.md:264` prescrivesse default `0`. | **NO-GO FORMALE**: forte **documentation-to-code drift** tra prompt/piani (`copilot_prompt.md`, `ROADMAP.md`, `IMPL-ARCH-001`, `PERF-POLYGLOT-000`) e stato reale dei sorgenti. |
| **3. Pratico** (UX, deployment, rischi operativi) | `OBSERVED` / `UNKNOWN` | `diagnostics.py --non-destructive` (`:311-342`) salta tutti i DB (`SQLite Health: SKIP`) non ispezionando `workflows.sqlite3` né `agent_os.db`, e omette `:8767`; workspace contiene **`4.49 GB`** di bloat (`my-prompt-library` `3.53 GB`, `gods-eye-view-main` `601.7 MB`, `jarvis-hud-react` `106.9 MB`); `sidecars/` (`0` binari) e flusso vocale/WebGL reale sono `DA VALIDARE LIVE`. | **NO-GO OPERATIVO** per distribuzione/deploy pulito; utilizzabile solo in ambiente dev locale presidiato dall'autore. |

---

### 2.2 Architettura As-Is vs Target (`[1387]` & `IMPL-ARCH-001`)

#### A. Fotografia Architetturale As-Is (`2026-12-06`, `OBSERVED`)

Il repository vive oggi una **doppia personalità architetturale** (monolite produttivo + isole modulari/esagonali parzialmente o per nulla collegate):

1. **Nucleo Monolitico Operativo (`main.py` + `ui.py` + `runtime/`)**:
   - `main.py` (`5,774` LOC, `JarvisLive` `4,123` LOC / `150` metodi; `_handle_local_text` a `main.py:3725` con CC=`91`, depth=`7`, churn score=`3003`; `_process_text_command` a `main.py:2599` con CC=`51`, score=`1683`) gestisce direttamente CLI, bootstrap, sessioni Gemini Live, chat locale Ollama, conferme tool, Fables CLI e lifecycle.
   - `ui.py` (`5,375` LOC, `MainWindow` `3,669` LOC / `161` metodi; `HudCanvas` `639` LOC; `JarvisUI` `574` LOC) ingloba Qt main window, `QWebEngineView` (`viewer3d`, GEV dock, browser), `HybridCenter`, `LabIDE`, `Mark-LVIII Deck`, `MemoryOverlay` e bridge thread-to-UI.
   - `runtime/` (`5` file, `2,903` LOC) estrae l'audio I/O ma resta **accoppiato al monolite**: `runtime/audio_io.py:18` importa `from runtime import get_main_module as _main`.
2. **Isole Esagonali & Nuovi Sottosistemi Non Convergenti**:
   - `kernel/` (`438` LOC: `config.py`, `dag.py`, `events.py`, `lifecycle.py`), `orchestrator/` (`320` LOC: `conversation.py`, `plugins.py`), `capabilities/` (`259` LOC: `computer.py`, `contracts.py`, `providers.py`, `terminal.py`) e `adapters/` (`34` LOC: `terminal.py`) rispettano confini puliti (`tests/test_architecture_boundaries.py`), ma **`ConversationOrchestrator` (`orchestrator/conversation.py:31`) e `DAGTaskEngine` (`kernel/dag.py:45`) hanno `0` riferimenti in produzione** (`main.py`, `ui.py`, `actions/`, `plugins/`, `dashboard/`). Solo `core/agent_bus.py:11` riusa `kernel.events` e `providers/base.py:55` re-esporta `capabilities.providers`.
   - `core/multi_agent_brain.py:243` (`MultifunctionalBrain` + `SharedBlackboard` + `BrainMemoryStore`) è stato introdotto con `ac33c41` su un secondo engine DAG asincrono **parallelo** a `kernel/dag.py:45` (`DAGTaskEngine`) e ad `agents/supervisor_agent.py:27`, ma è cablato **solo** dentro l'azione opt-in `actions/orchestrate_agents.py:70` (dietro `JARVIS_MULTI_AGENT`, mai richiamata direttamente da `main.py` o `ConversationOrchestrator`).
   - `server/app.py` (`167` LOC, FastAPI `create_app` su `:8768` con `server/queue.py` + `server/heartbeat.py` su `workflows.sqlite3`) ha **`0` riferimenti in produzione**: non esiste alcun entry point CLI/launcher da `main.py` o `pyproject.toml`.
   - `core/intellectual_core.py` (`563` LOC, Fase 1), `core/game_loop.py` (`287` LOC) + `agents/game_player_agent.py` (`83` LOC, Fase 4), `agents/social_agent.py` (`290` LOC) + `core/social_publishers.py` (`126` LOC, Fase 6), e `core/message_router.py` (`87` LOC, Fase 8) risultano **moduli isolati con `0` riferimenti in `main.py`, `actions/` o `ui.py`**.
3. **Subprogetti, Bundle & Sidecar ai Confini**:
   - `gods-eye-view-main/_gev-clone/` (`601.67 MB`): lanciato come processo Node isolato (`.node/node.exe` `91.38 MB`) su `127.0.0.1:4173` da `plugins/gev_plugin.py:29`; bundle `dist/` coerente con `src/` (`EV-M0-04`).
   - `jarvis-hud-react/dist` (`106.86 MB` con `node_modules/`): prototipo React `19.3.1` senza `src/`, **`0` import/riferimenti** nel runtime Python (`EV-M0-01`).
   - `sidecars/dotnet/` & `sidecars/rust/`: `0` binari compilati su disco, toolchain assenti (`EV-M0-06`).

#### B. Architettura Target Proposta (`[1387]` + Evoluzione `IMPL-ARCH-001`)

```text
[Client Surfaces — opzionali, zero logica conversazionale]
  ├── ui.py (slim shell) ──► ui_components/ (Mark-LVIII / NativeHUD / LabIDE / Viewer3D)
  ├── core/hud_bridge.py (SSE :8765) + core/tool_server.py (HTTP :8767)
  ├── server/app.py (FastAPI 24/7 :8768 + Heartbeat + PhoneChannel)
  └── plugins/gev_plugin.py (:4173 Node/Cesium boundary)
           │
           ▼
[Composition Root: main.py (thin CLI/args) -> kernel/bootstrap.py]
           │
           ├──► kernel/ (Lifecycle, Config, EventBus, DAGTaskEngine unificato, Audit/Observability)
           ├──► orchestrator/ (ConversationOrchestrator + Turn/Mode Policy + MultifunctionalBrain DAG)
           │         └──► capabilities/ (Contracts: LLM/STT/TTS/Engine, ToolCall, Computer, Terminal, MemoryPort)
           ├──► governance/ (Unified ActionPolicy: core/agent_os.py + core/terminal_guard.py + core/confirm.py + core/guardrails.py)
           └──► adapters/
                     ├── providers/ (Gemini Live, BrainRouter Ollama, Whisper/Piper, sidecars opt-in)
                     ├── persistence/ (MemoryStore SQLite, InternalWorkflowStore, memory_manager JSON -> adapter)
                     ├── actions/ & agents/ (ComputerAgent, TerminalAgent, Research/Coder/Debugger, Fables, CUA)
                     └── connectors/ & workflows/ (OAuth, MCP, n8n outbound opzionale)
```

**Regole di Convergenza (`[1387]`)**:
1. **Un solo motore DAG**: far convergere `core/multi_agent_brain.py` sopra `kernel/dag.py` (`DAGTaskEngine`) e collegare `agents/supervisor_agent.py` come planner strutturato opzionale, eliminando duplicazione di scheduling asincrono.
2. **Un solo `ActionPolicy` gate**: far passare ogni tool call (`ActionRegistry`, `ConversationOrchestrator`, `cua_driver`, `terminal_agent`) attraverso un'unica interfaccia `ActionAuthorizer` backed by `core/agent_os.py` + `core/terminal_guard.py` + `core/confirm.py`.
3. **Inversione delle dipendenze `runtime/`**: eliminare `from runtime import get_main_module` (`runtime/audio_io.py:18`) iniettando callback/state protocol da `kernel/bootstrap.py`.

---

### 2.3 Monorepo Boundaries Cleanup (`[3206]`)

Applicando le Hard Rules di `[3206]` (*unidirectional dependency direction*, *extract shared contracts*, *no cross-workspace test fixtures*, *never weaken CI coverage*):

| Workspace / Directory | Dimensione Live (`OBSERVED`) | Stato Attuale & Violazione Confine | Strategia Cleanup Pulita (`[3206]`) |
|---|---:|---|---|
| `my-prompt-library/` | **`3.53 GB`** (`970 MB` pack git submodule + doppi `node_modules/` + PDF/MP4 in `HEAD`) | Submodule Next.js/Prisma annidato nel repo Python; `prompts.csv` (`12.47 MB`) e `PROMPTS.md` (`12.81 MB`) gonfiano `HEAD` (`B02`); doppi `@next/swc`/`@swc/core`/Prisma inutili per il runtime Jarvis. | Trattare come **external/optional knowledge submodule**: rimuovere i doppi `node_modules/` locali non necessari al runtime Python; esportare un indice leggero read-only (o lazy-read di `prompts.csv`) senza mai importare JS/TS nel package Python; spostare eventuali eval dataset in `tests/eval/` senza fixture cross-workspace. |
| `gods-eye-view-main/` | **`601.67 MB`** (`.node/node.exe` `91.4 MB`, `eccodes.wasm` `39.6 MB`, `docs/media/*.gif`, `build/` `B04`, `9` `.glb` duplicati `dist/models` vs `public/models`) | App Vite/Cesium separata ma con `build/` committato (`B04`), GIF docs pesanti (`B02`, fino a `8.55 MB`) e duplicazione `.glb`. `plugins/gev_plugin.py` accede direttamente a file interni. | Definire un **contratto di servizio unico** (`plugins/gev_plugin.py` interagisce solo via CLI/HTTP/MCP `:4173` e manifest `dist/index.html`); rimuovere `build/` (`B04`) e GIF pesanti dalla storia/working tree in PR dedicata; tenere `npm audit --audit-level=high` attivo in `.github/workflows/quality-tests.yml:41-43`. |
| `jarvis-hud-react/` | **`106.86 MB`** (`node_modules/` `106.5 MB`, `dist/` `293.7 KB`, **nessuna `src/`**) | Dead orphan bundle (`EV-M0-01`, `B04`); `0` consumer Python; richiede ancora esclusione manuale in `pyproject.toml:113` e `quality-tests.yml:36`. | **Archiviazione / Rimozione completa**: creare tag Git storico di archivio (se desiderato), poi rimuovere `jarvis-hud-react/dist/` dal tracking Git e cancellare `jarvis-hud-react/node_modules/` dal disco, snellendo anche `--exclude` in CI. |
| `n8n-data/` | **`54.48 MB`** (`database.sqlite` `2.47 MB` + `-wal` **`4.14 MB`**) | Database locale n8n con `0` workflow utente (`EV-M0-05`) e WAL non checkpointato annidato dentro il repo sorgente. | **Esternalizzazione stato runtime**: spostare `N8N_USER_FOLDER` fuori dal repository (es. `%LOCALAPPDATA%\Jarvis VII\n8n-data`) mantenendo nel repo solo i template dichiarativi in `docs/03-piani-e-implementazione/n8n/*.json`; aggiungere `n8n-data/` a `.gitignore` e checkpointare il WAL (`PRAGMA wal_checkpoint(TRUNCATE)`). |
| `sidecars/` | **`12.1 KB`** sorgenti (`0` binari) | Sorgenti Rust/C# senza build locale (`EV-M0-06`); accoppiamento tramite solo JSON-RPC v1 loopback (`core/sidecar_runtime.py`). | Confine già **conforme a `[3206]`**: nessuna dipendenza inversa verso Python; mantenere `sidecars/smoke.py` come test contrattuale puro via JSON-RPC CLI/TCP, e attivare build gate in `.github/workflows/build-sidecars.yml` senza installare toolchain obbligatorie per il path Python base. |

---

## 3. Post-Implementation Audit (`[1419]` & `[728]`)

Valutazione oggettiva di cosa le Wave A–F (`f8626e1`) e i successivi **46 commit** (`bd4110b..6a8b05c`) hanno realmente completato rispetto a ciò che resta parziale, rotto o non verificato:

| ID | Area Audit (`[1419]`) | Severity | Stato Epistemico | Evidenza Reale `2026-12-06` (`file:line` / Evidence ID) | Impatto | Azione / Verifica |
|---|---|---:|---|---|---|---|
| `PIA-01` | Suite non-live: isolamento `test_gemini_chat_ui.py` | **P0** | `OBSERVED` | `BASELINE_TELEMETRY.md:86-92, 106-113`: in suite completa `tests/test_gemini_chat_ui.py:288` fallisce (`assert '#010d14' in '... background: #010e14; ...'`), mentre in isolamento passa (`1 passed in 0.23s`). Causa radice verificata: `tests/test_browser_url.py:213`, `tests/test_ui_panels.py:127`, `tests/test_viewer3d.py` istanziano `JarvisUI("")` -> `MainWindow.__init__()` (`ui.py:1209-1216`) legge `_read_full_config()` locale e invoca `apply_ui_accent()` (`ui_components/theme.py:52-77`), mutando globalmente `C.PANEL` (`#010d14 -> #010e14`) e `C.BORDER` (`#0d3347 -> #0d3847` con accento `#00e8ff`) senza ripristino, contaminando `MemoryOverlay` (`ui_components/overlays.py:674-675`). | Rompe il gate CI `quality-tests.yml:40` (exit code `1`) su macchine/config con `ui_color` custom e rende i test Qt order-dependent. | `IMPL-201` (H1): fixture `autouse` per isolamento config/palette `C` + `apply_ui_accent(DEFAULT_UI_COLOR)` nei test Qt. |
| `PIA-02` | Gap contratto JS↔Python `viewer3d` `screenshot` | **P1** | `OBSERVED` | `EV-M0-02` (`00_TELEMETRIA_E_REA_2026-12-06.md:258-260`): `core/viewer3d.py:35` dichiara `"screenshot": 0` in `ALLOWED`, `ui.py:4832-4846` invoca `viewer3d_call("screenshot", [])` e attende evento `"screenshot"` (`ui.py:1895`), ma `assets/viewer3d/src/viewer.js:1040-1120` e `viewer.bundle.js` espongono solo `17/18` metodi (`screenshot` assente). | Chiamata live `viewer3d_screenshot()` va in timeout (`10.0s`) con `RuntimeError("the viewer did not answer in time")` (`UNK-M0-04`). | `IMPL-202` (H1): implementare `screenshot()` in `src/viewer.js`, rebuild `viewer.bundle.js`, unit + live check. |
| `PIA-03` | `diagnostics.py --non-destructive` cieco su DB reali e porta `:8767` | **P1** | `OBSERVED` | `diagnostics.py:311-330` cerca solo `root/memory/*.sqlite3` (`[SKIP] Nessun database SQLite trovato`), ignorando `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` (`112` righe, `EV-M0-05`), `data/agent_os.db` (`2` tabelle, `0` righe) e `n8n-data/.n8n/database.sqlite` (`-wal` `4.14 MB`). `diagnostics.py:333` controlla `(8000, 8765, 8768, 4173)` ma omette `:8767` (`core/tool_server.py:26`). | Falsa sensazione di salute SQLite (`SKIP` verde) mentre n8n accumula WAL `4.14 MB` non checkpointato e `tool_server` non è monitorato. | `IMPL-203` (H1): estendere `check_sqlite_health` e `check_local_ports` in `diagnostics.py` (strictly read-only URI). |
| `PIA-04` | Drift di `prompts/copilot_prompt.md` & `config/copilot.yaml` assente | **P1** | `OBSERVED` | `prompts/copilot_prompt.md:1,33,35,75,79-93` marca `# BOZZA`, dichiara `Ruff non installato`, `pyproject.toml ha BOM: usare python -m pytest -c pytest.ini` (`pytest.ini` e BOM non esistono), e Fasi 3–10 `DA FARE` nonostante tutti i 30+ moduli target esistano su disco. Inoltre `config/copilot.yaml` (`core/copilot_bridge.py:89`) non esiste su disco (`_load_prompt_source` ripiega su `prompts/copilot_prompt.md:155`), tenendo `CopilotBridge` `BLOCKED`. | Impedisce l'handoff reale a Copilot e fornisce istruzioni di test errate agli agenti di coding (`[1993]`). | `IMPL-204` (H1) / `IMPL-215` (H4): aggiornare stato/comandi dopo revisione utente dell'header `# BOZZA`. |
| `PIA-05` | Nuovi moduli Fasi 3–10 e `kernel`/`orchestrator` non cablati | **P1** | `OBSERVED` | Scan live su `main.py`, `ui.py`, `actions/`, `plugins/`, `dashboard/`: **`0` riferimenti in produzione** per `ConversationOrchestrator`, `DAGTaskEngine`, `server.app`, `intellectual_core`, `game_loop`, `game_player_agent`, `social_agent`, `social_publishers`, `message_router`. `MultifunctionalBrain` è cablato solo nell'azione opt-in `actions/orchestrate_agents.py:70` (`JARVIS_MULTI_AGENT`). | Molte "Fasi" e pilastri di Wave E / `ac33c41` sono **testati solo con mock in isolamento**, non attivi nei flussi utente reali. | `IMPL-212`, `IMPL-213`, `IMPL-214` (H3–H4): wiring incrementale con feature flag e live verification. |
| `PIA-06` | `sidecars/` non compilati e workflow CI mai validato | **P2** | `OBSERVED` | `EV-M0-06` (`BASELINE_TELEMETRY.md:54-55, 239-244`): `rustc` e `.NET SDK` assenti; `0` binari `.exe`/`.dll` su disco; `PERF-POLYGLOT-000.md:342-344` segnala gate CI `build-sidecars.yml` non ancora confermato verde su GitHub Actions. | Test `@requires_sidecar_binary` sempre skipped localmente; impossibile misurare `Scenario C` sidecar. | `IMPL-208` (H2) & `IMPL-215` (H4): chiudere gate CI su `build-sidecars.yml` prima di qualsiasi porting hot-module. |
| `PIA-07` | Flag `JARVIS_MEMORY_POOL` promosso a `"1"` senza soak documentato | **P2** | `OBSERVED` | `core/memory_store.py:80-83` imposta default `"1"` (`pool_flag = os.environ.get("JARVIS_MEMORY_POOL", os.environ.get("JARVIS_SQLITE_POOLED", "1"))`), contraddicendo `PERF-POLYGLOT-000.md:264-270` che raccomandava di lasciare default `"0"` per almeno 14 giorni di soak (`synchronous=NORMAL`). | Rischio non osservato di crescita connessioni per-thread o crash durability trade-off sotto carico applicativo reale. | `IMPL-206` (H2): eseguire soak test multi-thread applicativo e documentare decisione in `PERF-POLYGLOT-000.md`. |
| `PIA-08` | Debito statico Ruff (`831` errori), `silent_except_pass` (`181`) e `IC03` (`6` cicli) | **P1** | `OBSERVED` | `00_TELEMETRIA_E_REA_2026-12-06.md:46-63, 164-200`: `831` errori Ruff (`536` `--fix`, `65` `SIM105`), `181` `silent_except_pass` (`127` `except Exception: pass`; picchi in `ui.py` `14`, `dashboard/server.py` `13`, `core/wake_word.py` `4`, `providers/tts_piper.py` `3`, `core/hud_bridge.py` `3`), `6` cicli `IC02/IC03` in `core/` + tangle a 6 moduli (`confirm`, `context_awareness`, `network_security`, `process_master`, `symbiosis_hub`, `system_pulse`) + SCC `actions <-> core`. | Mascheramento silenzioso di guasti in audio/UI/network, refactor fragili su `main.py`/`ui.py` e rischio circular-import in fase di refactoring. | `IMPL-204` (H1), `IMPL-205` (H2), `IMPL-209` (H3). |
| `PIA-09` | Audio I/O & Barge-In (`79379d8`, `547d817`, `6a8b05c`) non validati live | **P1** | `OBSERVED` / `UNKNOWN` | `runtime/audio_io.py` (`970` LOC) ha introdotto jitter thread adattivo e playback callback `sounddevice`, riducendo i silent catch interni a `1` (`runtime/audio_io.py:952`), ma `core/echo.py:13-16` dichiara esplicitamente: *"remains unvalidated on real hardware"*, e `LIMITI.md:17` marca voce/barge-in `DA VALIDARE LIVE`. | Possibili underrun/echo loop in ambienti reali non riproducibili nei test offline mockati. | `IMPL-205` (H2) + checklist live `DA VALIDARE LIVE` (§6). |

---

## 4. `/plan` — Roadmap Multi-Orizzonte (`H1`–`H4`)

### 4.1 Orizzonti Temporali, Milestone & Gate di Uscita

| Orizzonte | Finestra | Obiettivo Primario | Milestone & ID Backlog | Gate di Uscita Verificabile |
|---|---|---|---|---|
| **H1 — Stabilization & Hygiene** | **24–72h** | Portare la suite non-live al `100%` deterministico, chiudere i bug di contratto evidenti (`viewer3d`, `diagnostics.py`) e azzerare il debito lint auto-fixable. | `IMPL-201`, `IMPL-202`, `IMPL-203`, `IMPL-204` | `pytest -m "not live and not benchmark and not requires_sidecar_binary"` **`0 failed`** (`2720+` pass); `viewer3d.screenshot` presente in `src/viewer.js` + bundle; `diagnostics.py --non-destructive` copre `workflows.sqlite3`, `agent_os.db`, `n8n` + porta `:8767`; Ruff errors da `831` a `<=300`. |
| **H2 — Security, Observability & De-bloating** | **1–2 settimane** | Eliminare i `silent_except_pass` critici (audio/bridge/dashboard/UI), unificare l'osservabilità/persistenza e ripulire i confini monorepo (`-3.6+ GB` di bloat inutile). | `IMPL-205`, `IMPL-206`, `IMPL-207`, `IMPL-208` | `0` `except Exception: pass` ciechi in `runtime/`, `core/wake_word.py`, `providers/tts_piper.py`, `core/hud_bridge.py`, `dashboard/server.py`; `jarvis-hud-react/` archiviato e `n8n-data/` esternalizzato; soak SQLite pool completato; Ruff full `pyproject.toml` verde in CI. |
| **H3 — Architectural Convergence** | **2–4 settimane** | Spezzare i monoliti `main.py` e `ui.py`, risolvere il tangle `IC03` a 6 moduli in `core/` e far convergere i cervelli/orchestratori dietro `kernel/bootstrap.py`. | `IMPL-209`, `IMPL-210`, `IMPL-211`, `IMPL-212` | `0` cicli `IC02/IC03` in `core/` e `0` SCC `actions <-> core`; `main.py` `< 1,500` LOC (composition root delegato); `ui.py` `< 2,500` LOC e `hybrid_center.py` template separato in asset HTML/JS; `ConversationOrchestrator` + `DAGTaskEngine` + `MultifunctionalBrain` + `ActionPolicy` convergenti e testati headless. |
| **H4 — Next-Gen / Fasi 3–10 & `F1→F8` Alignment** | **Oltre 4 settimane** | Portare a `CONVALIDATA` (o archiviare/esplicitare mock) le Fasi 3–10 di `prompts/copilot_prompt.md` dentro la disciplina `F1→F8` di `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, chiudere i gate `sidecars/` e integrare `my-prompt-library` nelle eval. | `IMPL-213`, `IMPL-214`, `IMPL-215` | Ogni modulo Fase 3–10 classificato `VALIDATA` o `MOCK-ONLY` con evidenze live/test; `server/app.py` 24/7 + `phone_channel` + `terminal_guard` + `cua_driver` cablati dietro `ActionPolicy`; `build-sidecars.yml` verde in CI; `tests/eval/harness_suite.yaml` estesa con regressioni da `my-prompt-library`. |

### 4.2 DAG delle Dipendenze (`H1 → H4`)

```text
[H1: Stabilizzazione]
  IMPL-201 (Test UI Isolation) ──────────────────┐
  IMPL-202 (Viewer3D Screenshot) ────────────────┼──► [Gate H1: Suite 0 fail]
  IMPL-203 (Diagnostics DB + :8767) ─────────────┤         │
  IMPL-204 (Ruff --fix + Prompt/Config Sync) ────┘         ▼
                                                  [H2: Sicurezza, DB & Confini]
                                                    ├── IMPL-205 (Silent Catch -> Log/Metrics)
                                                    ├── IMPL-206 (Unified Persistence & Pool Soak)
                                                    ├── IMPL-207 (Monorepo De-bloat & Boundaries)
                                                    └── IMPL-208 (CI Full Ruff + Sidecars Gate)
                                                               │
                                                               ▼
                                                  [H3: Convergenza Architetturale]
                                                    ├── IMPL-209 (Break IC03 & actions<->core)
                                                    ├── IMPL-210 (Split main.py -> kernel/bootstrap) ◄── IMPL-206, IMPL-209
                                                    ├── IMPL-211 (Split ui.py & Consolidate HUD) ◄── IMPL-201, IMPL-202
                                                    └── IMPL-212 (Converge Brain + Orchestrator + Policy) ◄── IMPL-209, IMPL-210
                                                               │
                                                               ▼
                                                  [H4: Fasi 3-10, F1->F8 & Next-Gen]
                                                    ├── IMPL-213 (Wire & Validate Fasi 3-6) ◄── IMPL-212
                                                    ├── IMPL-214 (Wire & Harden Fasi 7-10: Server/Phone/CUA) ◄── IMPL-203, IMPL-212
                                                    └── IMPL-215 (Copilot Fasi/F1->F8 Sync + Sidecars P3 + Eval) ◄── IMPL-204, IMPL-208, IMPL-213, IMPL-214
```

### 4.3 Riallineamento `prompts/copilot_prompt.md` Fasi 1–10 con `F1→F8` (Senza Sovrascrivere il Prompt Ora)

> **Regola di governance**: durante questo audit `prompts/copilot_prompt.md` **non** viene modificato (`SPEC.md` §1.2). Il piano seguente definisce la riconciliazione controllata da proporre all'approvazione umana in `IMPL-204` / `IMPL-215`:

| Fase (`copilot_prompt.md`) | Moduli Live Osservati (`2026-12-06`) | Stato Reale Codice vs `copilot_prompt.md` | Azione di Riallineamento `F1→F8` |
|---|---|---|---|
| **Fase 1** (`Core intellettuale`) | `core/memory_store.py` (`519` LOC), `core/intellectual_core.py` (`563` LOC), `core/critic_loop.py` (`59` LOC) | Test unitari verdi, ma `intellectual_core` ha **`0` refs** in `main.py`/`actions/`/`ui.py`. | `F7` Convalida wiring in `main.py` / `chat_orchestrator` (`IMPL-213`). |
| **Fase 2** (`Copilot handoff`) | `core/copilot_bridge.py` (`639` LOC) | Cablato in `main.py:3263, 5666`, ma `config/copilot.yaml` assente e `prompts/copilot_prompt.md` è `# BOZZA` (`BLOCKED`). | Approvazione umana esplicita prima di rimuovere `# BOZZA` (`IMPL-204`). |
| **Fase 3** (`Fables live world`) | `core/fables_world.py` (`221`), `agents/world_designer_agent.py` (`203`), `core/fables_live_executor.py` (`711`), `core/fables_diagnoser.py` (`248`) | Tutti presenti e `main.py:3232,5478,5533` cablano `world_designer_agent` + `fables_live_executor`, ma `copilot_prompt.md:79` dice ancora `DA FARE`! | Aggiornare stato a `IMPLEMENTATA-NON-VALIDATA` e completare `F7` live con `--confirm-live` (`IMPL-213`). |
| **Fase 4** (`Subway Surf`) | `core/game_vision.py` (`202`), `core/game_input.py` (`87`), `core/game_loop.py` (`287`), `agents/game_player_agent.py` (`83`) | Tutti presenti, ma **`0` refs** in `main.py`/`actions/`/`ui.py`! | `F1/F5/F7`: collegare action opt-in dietro `Confirm` + live test (`IMPL-213`). |
| **Fase 5** (`Conversazione`) | `core/chat_orchestrator.py` (`349`), `core/chatbot_bridge.py` (`62`) | Cablati in `main.py:1621` e `actions/chatbot_plan.py`/`web_chatbot.py`; `copilot_prompt.md:83` ancora `DA FARE`. | Allineare stato e integrare con `ConversationOrchestrator` (`IMPL-212`, `IMPL-213`). |
| **Fase 6** (`Social`) | `agents/social_agent.py` (`290`), `core/social_publishers.py` (`126`), `core/account_manager.py` (`165`) | Presenti solo come interfacce/mock (`OfficialApiPublisher` richiede client); **`0` refs** in `main.py`/`actions/`. | Marcare `MOCK-ONLY` finché non esistono adapter API ufficiali autorizzati (`IMPL-213`). |
| **Fase 7** (`Server 24/7`) | `server/app.py` (`167`), `server/health.py` (`5`), `server/heartbeat.py` (`154`), `server/queue.py` (`226`) | Testati in `tests/test_server.py`, ma **`0` refs** in `main.py`/`pyproject.toml`; nessun runner 24/7 configurato. | Aggiungere entrypoint CLI `jarvis-server` collegato a `ConversationOrchestrator` + `PhoneChannel` (`IMPL-214`). |
| **Fase 8** (`Telefono`) | `core/phone_channel.py` (`208`), `core/message_router.py` (`87`) | `TelegramAdapter` presente; `message_router` ha **`0` refs** in produzione; WhatsApp ufficiale assente. | Cablare con `server/heartbeat.py` e `terminal_agent` per alert + override (`IMPL-214`). |
| **Fase 9** (`Terminale override`) | `core/terminal_agent.py` (`380`), `core/terminal_guard.py` (`263`), `config/terminal_policy.yaml` (`41`) | Cablati (`6` refs per `terminal_agent`, `2` per `terminal_guard`); verificare override chat/phone live. | Consolidare sotto unico `ActionPolicy` + audit (`IMPL-212`, `IMPL-214`). |
| **Fase 10** (`CUA / Computer`) | `core/computer_vision.py` (`141`), `core/computer_input.py` (`105`), `core/browser_automation.py` (`1092`), `agents/computer_agent.py` (`92`), `actions/cua_driver.py` (`277`) | Cablati in `main.py`, `actions/`, `core/agent_os.py`; `cua-driver.exe` esterno non verificato live. | Convergere `ComputerAgent` & `cua_driver` sotto `AgentOS` + verificare `cua-driver.exe` live (`IMPL-214`). |

---

## 5. Implementer Playbook (`[2273]`, `[1993]`, `[2084]`) — Backlog Eseguibile `IMPL-201..IMPL-215`

Ogni scheda `IMPL-2xx` rispetta i contratti di tracciabilità `[2084]`, narrow-scope `[2273]` e coordination `[1993]`, con **Stop-Conditions** vincolanti (se si verifica una stop-condition, l'agente **deve fermarsi ed escalare** invece di indovinare).

### Orizzonte H1 (24–72h — Stabilization & Hygiene)

#### `IMPL-201` — Isolamento stato globale tema `C` nei test Qt (`test_gemini_chat_ui.py`)
- **Priorità / Stato**: `P0` | `PRONTO`
- **Scope & Target Files**: `tests/conftest.py` (o fixture dedicata), `tests/test_gemini_chat_ui.py` (`:272-292`), `ui_components/theme.py` (`:52-82`), eventualmente `tests/test_browser_url.py:213`, `tests/test_ui_panels.py:127`, `tests/test_viewer3d.py`.
- **Dipendenze (DAG)**: Nessuna (root H1).
- **Precondizioni**: Baseline `pytest` e riproduzione fallimento `test_memory_rows_use_dark_background_and_escape_stored_html` note (`BASELINE_TELEMETRY.md:86-113`).
- **Step Implementativi Concreti**:
  1. Verificare in `tests/conftest.py` se esiste già un hook Qt di reset.
  2. Aggiungere una fixture `autouse=True` (o scope modulo/funzione per i test che istanziano `MainWindow`/`JarvisUI`) che salva `current_palette()` e ripristina `apply_ui_accent(DEFAULT_UI_COLOR)` nel teardown (e isola `ui._read_full_config` in test che costruiscono `JarvisUI("")` senza mock di config).
  3. Non alterare l'asserzione valida `#010d14` in `tests/test_gemini_chat_ui.py:288` (`[2273]`: non indebolire i test).
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q --tb=short -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30
  ```
  Atteso: `0 failed`, `test_memory_rows_use_dark_background_and_escape_stored_html` **PASS** sia in suite completa sia isolato.
- **Rollback**: `git revert` del commit di fixture test.
- **Stop-Conditions**:
  - Se il ripristino della palette `C` rompe test intenzionali di re-theming in `tests/test_animations.py` o `tests/test_native_ui_and_whiteboard.py`, fermarsi e separare l'isolamento `_read_full_config` dal reset globale.
  - Mai modificare `config/api_keys.json` reale dell'utente.

#### `IMPL-202` — Allineamento contratto `screenshot` in `assets/viewer3d`
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `assets/viewer3d/src/viewer.js` (`:1040-1120`), `assets/viewer3d/viewer.bundle.js`, `core/viewer3d.py` (`:35, 50-100`), `ui.py` (`:1895-1906, 4832-4846`), `tests/test_viewer3d.py`.
- **Dipendenze (DAG)**: Nessuna.
- **Precondizioni**: `node v24+` e `esbuild` presenti in `assets/viewer3d/node_modules` (`package.json` `0.25.11`); preservare `preserveDrawingBuffer` o render sincroni nel canvas Three.js per evitare PNG neri WebGL.
- **Step Implementativi Concreti**:
  1. Implementare `screenshot()` in `window.jarvisViewer` dentro `assets/viewer3d/src/viewer.js` (forzando `renderer.render(scene, camera)` se necessario, leggendo `renderer.domElement.toDataURL("image/png")` e inviando evento bridge `{ event: "screenshot", dataUrl }` — o gestendo errore esplicito `commandError` se `renderer` è null).
  2. Ricostruire `assets/viewer3d/viewer.bundle.js` tramite script build in `assets/viewer3d/package.json`.
  3. Aggiungere test di contratto statico/mock in `tests/test_viewer3d.py` che verifichi la presenza di tutti i `18` metodi `core.viewer3d.ALLOWED` in `src/viewer.js` e `viewer.bundle.js`.
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q tests/test_viewer3d.py -m "not live"
  ```
  Più verifica live desktop (`DA VALIDARE LIVE`) di `viewer3d_screenshot()` su GPU reale.
- **Rollback**: `git checkout -- assets/viewer3d/src/viewer.js assets/viewer3d/viewer.bundle.js`.
- **Stop-Conditions**:
  - Se `npm run build` / `esbuild` fallisce per mismatch Node/dipendenze o modifica il formato bundle al di fuori di `viewer.bundle.js`, fermarsi.
  - Se `toDataURL("image/png")` restituisce buffer vuoto per WebGL context loss su GPU test, marcare `DA VALIDARE LIVE` e non falsificare il test.

#### `IMPL-203` — Estensione `diagnostics.py --non-destructive` a DB reali & porta `:8767`
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `diagnostics.py` (`:311-342, 387-408`), `tests/test_phase4_remediation.py` (o nuovo test dedicato).
- **Dipendenze (DAG)**: Nessuna.
- **Precondizioni**: Policy privacy (`SPEC.md` §1.3): **strictly read-only URI `?mode=ro`**, `PRAGMA quick_check` e dimensione WAL, **zero letture di righe/payload**.
- **Step Implementativi Concreti**:
  1. Aggiornare `check_sqlite_health(root)` (`diagnostics.py:311`) per includere in modo esplicito:
     - `default_database_path()` (`%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` / `JARVIS_WORKFLOW_DB`),
     - `root / "data" / "agent_os.db"`,
     - `root / "n8n-data" / ".n8n" / "database.sqlite"` (segnalando eventuale `-wal` > `2 MB` come warning/info senza mutarlo),
     - oltre a `root / "memory" / "*.sqlite3"`.
  2. Aggiornare `check_local_ports` (`diagnostics.py:333`) includendo `8767` (`core/tool_server.py:26`, `JARVIS_TOOL_SERVER_PORT`).
  3. Aggiungere unit test con DB temporanei in `tests/` verificando assenza di scritture/WAL-creation in modalità `--non-destructive`.
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe diagnostics.py --non-destructive
  ```
  Atteso: `exit 0`, `[OK] SQLite Health` con `workflows.sqlite3:ok`, `agent_os.db:ok`, `database.sqlite:ok`, e `8767:free|listening` in `Porte Locali`.
- **Rollback**: `git checkout -- diagnostics.py`.
- **Stop-Conditions**:
  - Se `sqlite3.connect(..., uri=True)` solleva `OperationalError: attempt to write a readonly database` su DB con WAL aperto da altro processo senza `-shm`, gestire il fallback `SKIP` esplicito anziché scrivere sul DB.

#### `IMPL-204` — Bonifica Ruff auto-fixable (`536` errori) & Revisione `config/copilot.yaml` / `copilot_prompt.md`
- **Priorità / Stato**: `P1` | `CONDIZIONATO (human review per # BOZZA)`
- **Scope & Target Files**: File Python coperti da `pyproject.toml:107-125` (escludendo test critici non toccati se conflittuali), `config/copilot.yaml` (da creare solo previa decisione utente), `prompts/copilot_prompt.md` (solo dopo approvazione esplicita `# BOZZA`).
- **Dipendenze (DAG)**: `IMPL-201` (per verificare regressione su suite verde).
- **Precondizioni**: `ruff` disponibile in `.venv`; consenso esplicito dell'utente per eventuale rimozione `# BOZZA` in `prompts/copilot_prompt.md`.
- **Step Implementativi Concreti**:
  1. Eseguire `ruff check --fix` in batch controllati per categoria (`I001` `223`, `UP045` `44`, `UP017` `16`, `F541` `11`, `UP015` `9`, `UP037` `8`, `UP041` `7`, `E401` `6`, `SIM300` `5`, `UP012` `3`, `SIM114` `2`, `SIM117` `1`) + rimozione manuale sicura `F401`/`F841` verificando `compileall` e `pytest` dopo ogni batch.
  2. Separare in PR/step distinto la richiesta di revisione umana su `prompts/copilot_prompt.md`: aggiornare `CONTESTO REPO` (rimuovere `-c pytest.ini`, `BOM`, `Ruff non installato`), aggiornare tabella `STATO FASI` (`3..10` da `DA FARE` a `IMPLEMENTATA-NON-VALIDATA` / `MOCK-ONLY`) e creare `config/copilot.yaml` se approvato.
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m ruff check --statistics --exclude my-prompt-library .
  .\.venv\Scripts\python.exe -m pytest -q -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30
  ```
- **Rollback**: Commit atomici separati per Ruff auto-fix vs doc/config.
- **Stop-Conditions**:
  - **STOP OBBLIGATORIO**: NON rimuovere `# BOZZA` né modificare `prompts/copilot_prompt.md` senza conferma esplicita del proprietario del repository (`core/copilot_bridge.py:70` usa `# BOZZA` come gate di sicurezza intenzionale).
  - Non applicare `--unsafe-fixes` in blocco senza revisione diff riga per riga (specialmente su `F401` re-export in `__init__.py` o import condizionali).

---

### Orizzonte H2 (1–2 settimane — Security, Observability & De-bloating)

#### `IMPL-205` — Rimozione `silent_except_pass` critici in Audio, Bridge, Dashboard & UI
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `core/wake_word.py` (`:239, 257, 259, 292`), `providers/tts_piper.py` (`:76, 94, 165`), `runtime/audio_io.py` (`:952`), `core/tts.py` (`:349`), `core/hud_bridge.py` (`:250, 460, 513`), `dashboard/server.py` (`13` occorrenze), `ui.py` (`14` occorrenze), `core/llm_client.py` (`:315, 362, 462`).
- **Dipendenze (DAG)**: `IMPL-201`.
- **Precondizioni**: `181` occorrenze inventariate (`00_TELEMETRIA_E_REA_2026-12-06.md:165-184`); non cambiare la semantica di fallback dove intenzionale, ma sostituire `except Exception: pass` con eccezioni specifiche + `logging.debug`/`warning` rate-limited o contatori telemetrici.
- **Step Implementativi Concreti**:
  1. Audit per singolo handler nei moduli Audio/TTS (`wake_word.py`, `tts_piper.py`, `audio_io.py`, `tts.py`) e Bridge/Server (`hud_bridge.py`, `dashboard/server.py`): distinguere teardown benigno (`BrokenPipeError`, `queue.Full` -> `contextlib.suppress` mirato) da errori di runtime reali (`Exception` -> log strutturato con rate-limit e metriche errore in `core/diagnostic_events.py`).
  2. Estendere la stessa pulizia ai top-offender `actions/game_updater.py` (`11`), `actions/browser_control.py` (`10`), `ui.py` (`14`).
  3. Aggiungere test unitari per verificare che errori simulati in `wake_word` / `hud_bridge` vengano registrati senza crash né silenzio totale.
- **Verifica / Acceptance Test**:
  Conteggio AST `silent_except_pass` ridotto da `181` a `< 30` (solo `contextlib.suppress` su teardown/cleanup noti) e `pytest` non-live `0 failed`.
- **Rollback**: Revert per modulo.
- **Stop-Conditions**:
  - Se sostituire un `except ...: pass` in un callback audio real-time introduce logging sincrono su I/O disco dentro il thread callback `sounddevice`, fermarsi e usare solo contatori atomici in memoria (`_underruns` / `UiTelemetryDecoupler`).

#### `IMPL-206` — Governance Persistenza (`memory/` vs `workflows.sqlite3` vs `agent_os.db` vs `n8n` WAL) & Soak Pool SQLite
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `core/memory_store.py` (`:80-83`), `core/internal_workflow.py`, `core/agent_os.py`, `memory/memory_manager.py`, `docs/03-piani-e-implementazione/impl/PERF-POLYGLOT-000.md`.
- **Dipendenze (DAG)**: `IMPL-203`.
- **Precondizioni**: `EV-M0-05` mostra `workflows.sqlite3` (`112` righe, `8` tabelle vuote), `agent_os.db` (`0` righe), `n8n` WAL (`4.14 MB`), mentre `memory/long_term.json` resta attivo.
- **Step Implementativi Concreti**:
  1. Documentare il contratto canonico di ownership dei 4 store (nessuna fusione forzata, ma schema registry + retention policy esplicita).
  2. Eseguire soak test concorrente di `MemoryStore` (`benchmarks/bench_sqlite_concurrent.py`) + verifica crash/restart per convalidare il default `JARVIS_MEMORY_POOL=1` (`core/memory_store.py:80-83`) oppure ripristinare `"0"` finché il soak 14gg non è chiuso in `PERF-POLYGLOT-000.md:264`.
  3. Aggiungere cleanup/checkpoint controllato (`PRAGMA wal_checkpoint(TRUNCATE)`) al teardown di `MemoryStore` e per l'utility locale n8n.
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q tests/test_memory_store_pool.py tests/test_agent_os.py
  .\.venv\Scripts\python.exe benchmarks\bench_sqlite_concurrent.py --iterations-per-thread 200 --runs 3
  ```
- **Rollback**: Impostare `JARVIS_MEMORY_POOL=0` di default in `core/memory_store.py:81`.
- **Stop-Conditions**:
  - **DIVIETO ASSOLUTO**: mai migrare, troncare o cancellare `memory/long_term.json` o `workflows.sqlite3` reali dell'utente senza backup verificato e test di restore su DB temporaneo (`IMPL-ARCH-001` A4.5).

#### `IMPL-207` — De-bloating Monorepo & Enforcement Confini (`[3206]`)
- **Priorità / Stato**: `P2` | `PRONTO`
- **Scope & Target Files**: `jarvis-hud-react/` (`106.86 MB`), `my-prompt-library/` (`3.53 GB`), `gods-eye-view-main/_gev-clone/build/` (`B04`), `n8n-data/` (`54.48 MB`), `.gitignore`, `pyproject.toml`, `.github/workflows/quality-tests.yml`.
- **Dipendenze (DAG)**: `IMPL-203`.
- **Precondizioni**: `EV-M0-01`, `EV-M0-04`, `EV-M0-05`, `00_TELEMETRIA_E_REA_2026-12-06.md:201-214`.
- **Step Implementativi Concreti**:
  1. Rimuovere dal tracking Git `jarvis-hud-react/dist/` (`B04`) e rimuovere i `node_modules/` locali di `jarvis-hud-react/` dopo conferma che `0` test/script li usano.
  2. Rimuovere `gods-eye-view-main/_gev-clone/build/` (`B04`) dal tracking Git e deduplicare `public/models/*.glb` vs `dist/models/*.glb` nel build step Vite.
  3. Spostare `n8n-data/.n8n/` fuori dal repo (`%LOCALAPPDATA%\Jarvis VII\n8n-data`) aggiornando `.gitignore` e `docs/03-piani-e-implementazione/n8n/README.md`.
  4. Documentare in `.gitignore` / setup script l'esclusione di `my-prompt-library/**/node_modules/` e gestire un adapter read-only leggero per `prompts.csv`.
  5. Estendere `tests/test_architecture_boundaries.py` con check `[3206]` anti-import cross-workspace (`tests/` non deve importare fixture da `my-prompt-library` o `gods-eye-view-main`).
- **Verifica / Acceptance Test**:
  `repo_bloat.py` (`B04=0`), `tests/test_architecture_boundaries.py` verde, riduzione footprint locale `>= 2.0 GB` (rimuovendo `node_modules` inutilizzati).
- **Rollback**: Ripristino da branch/tag di archivio prima del cleanup; nessuna riscrittura distruttiva della storia Git (`git filter-repo`) senza ordine esplicito dell'utente.
- **Stop-Conditions**:
  - Se un'operazione richiede `git filter-repo` o riscrittura history su `B01`/`B02` (`402.86 MB`), **FERMARSI** e chiedere autorizzazione esplicita (`IMPLEMENTATION.md:24`).

#### `IMPL-208` — Enforcement CI Full Ruff & Gate Nativo Sidecars
- **Priorità / Stato**: `P2` | `PRONTO`
- **Scope & Target Files**: `.github/workflows/quality-tests.yml`, `.github/workflows/build-sidecars.yml`, `pyproject.toml`.
- **Dipendenze (DAG)**: `IMPL-204`, `IMPL-205`, `IMPL-207`.
- **Precondizioni**: `IMPL-204` e `IMPL-205` hanno ridotto i `SIM105`/`I001`/`F401`/`UP*` a `0` o a una baseline esplicita per file legacy.
- **Step Implementativi Concreti**:
  1. Allineare `.github/workflows/quality-tests.yml:36` affinché esegua `ruff check` con il profilo completo `pyproject.toml:120` (`E,F,I,UP,B,SIM,RUF006,S108,S602`) sui package puliti (`kernel/`, `capabilities/`, `orchestrator/`, `adapters/`, `server/`, `agents/`, `tests/`) espandendo gradualmente a `core/`, `actions/`, `ui_components/`.
  2. Verificare un run reale su GitHub Actions di `.github/workflows/build-sidecars.yml` (Rust + .NET 8 + `pytest -m requires_sidecar_binary`) per chiudere Gate 1 & Gate 2 di `PERF-POLYGLOT-000.md:334-366`.
- **Verifica / Acceptance Test**:
  CI `quality-tests.yml` e `build-sidecars.yml` entrambi verdi su GitHub Actions (`DA VALIDARE LIVE` in CI).
- **Rollback**: Ripristinare il selettore `--select` precedente in `quality-tests.yml`.
- **Stop-Conditions**:
  - `[3206]` Hard Rule 5: non disabilitare o indebolire mai un check esistente (`pip-audit`, `npm audit`, `test_phase4_remediation.py`) per far passare la CI.

---

### Orizzonte H3 (2–4 settimane — Architectural Convergence)

#### `IMPL-209` — Risoluzione `IC03` (Tangle 6 moduli in `core/`) & SCC `actions <-> core`
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `core/confirm.py` (`:113`), `core/context_awareness.py` (`:394`), `core/network_security.py` (`:1057`), `core/process_master.py` (`:24, 887`), `core/symbiosis_hub.py` (`:40, 43, 49`), `core/system_pulse.py` (`:531`), più coppie `IC02` (`connectors <-> oauth_flow`, `log_filters <-> logging_config`, `make_pc_cad <-> viewer3d`, `local_3d_gen <-> model_gen`, `harness.eval <-> harness.judge`) e `core/ -> actions/` deferred imports.
- **Dipendenze (DAG)**: `IMPL-205`.
- **Precondizioni**: `0` cicli `IC01`, `6` cicli `IC02/IC03` rilevati da `import_cycles.py` (`00_TELEMETRIA_E_REA_2026-12-06.md:190-199`).
- **Step Implementativi Concreti**:
  1. Estrarre un protocollo/porta leggera `SymbiosisContextPort` (o `EventBus` topic `symbiosis.*` in `kernel/events.py` / `capabilities/contracts.py`) così che `confirm`, `context_awareness`, `network_security`, `process_master`, `system_pulse` non importino mai `core.symbiosis_hub` (injection da `SymbiosisHub.start()`).
  2. Spezzare le 5 coppie `IC02` estraendo interfacce/costanti condivise (es. `MODELS_DIR` in `core/viewer_paths.py`, `RedactSensitiveFilter` in `core/log_filters.py` senza import inverso, `resolve_oauth_client_secret` in `core/oauth_secrets.py`).
  3. Rimuovere gli import differiti `core/ -> actions/` invertendo le dipendenze tramite registry/callback in `capabilities/`.
  4. Aggiungere asserzione in `tests/test_architecture_boundaries.py` che `IC01 == 0` e `IC03 == 0` (tangle >= 3 moduli vietati).
- **Verifica / Acceptance Test**:
  Esecuzione `import_cycles.py` (`[3163]`) con **`0` SCC** sia a livello modulo sia a livello package, più `pytest` non-live verde.
- **Rollback**: Commit separato per ciascun cluster di ciclo.
- **Stop-Conditions**:
  - Se l'inversione di `core.confirm` altera firme pubbliche usate da `actions/` o test di sicurezza (`test_phase4_remediation.py`), mantenere re-export di compatibilità temporanei.

#### `IMPL-210` — Decomposizione `main.py` (`5,774` LOC) & `kernel/bootstrap.py` (`IMPL-ARCH-001` A4)
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `main.py` (`_handle_local_text:3725`, `_process_text_command:2599`, `_route_voice_transcript:3281`, `_handle_fables_cli:5419`, `JarvisLive:1295-5417`), nuovo `kernel/bootstrap.py`, `runtime/audio_io.py` (`:18`), `tests/test_live_action_wiring.py`.
- **Dipendenze (DAG)**: `IMPL-206`, `IMPL-209`.
- **Precondizioni**: Mantenere verdi tutti i characterization test di `IMPL-ARCH-001` A3.7 (`tests/test_live_action_wiring.py`, `tests/test_headless_conversation.py`).
- **Step Implementativi Concreti**:
  1. Estrarre `kernel/bootstrap.py` (composition root puro che costruisce config, store, provider, `AgentRegistry`, `HudBridge`, `Watchdog`).
  2. Estrarre `LocalTextTurnHandler` (`_handle_local_text`, `CC=91 -> <=15` per funzione), `ConfirmationFlowManager` (`_process_text_command`), e `FablesCliRunner` (`_handle_fables_cli`) in `runtime/` o `orchestrator/`.
  3. Eliminare `from runtime import get_main_module as _main` da `runtime/audio_io.py:18` sostituendolo con un `AudioRuntimePort` esplicito passato dal bootstrap.
  4. Ridurre `main.py` a CLI parser + avvio `kernel/bootstrap.py` + signal/shutdown (`< 1,500` LOC).
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q tests/test_live_action_wiring.py tests/test_headless_conversation.py tests/test_orchestrator_agent_integration.py tests/test_terminal_plugin.py
  ```
  Più `complexity_hotspots.py` (`[3194]`): nessuna funzione in `main.py` con `CC > 15`.
- **Rollback**: Feature flag di bootstrap `JARVIS_LEGACY_BOOTSTRAP=1` fino a chiusura gate A6.
- **Stop-Conditions**:
  - **STOP**: `IMPL-ARCH-001` A4 vieta di collegare `ConversationOrchestrator` al flusso audio Gemini Live prima di avere un `ActionAuthorizer` con conferma umana equivalente al 100% in UI (`IMPL-212`).

#### `IMPL-211` — Decomposizione `ui.py` (`5,375` LOC) & Consolidamento Stack UI
- **Priorità / Stato**: `P2` | `PRONTO`
- **Scope & Target Files**: `ui.py` (`MainWindow:1103-4771`, `HudCanvas:183-821`, `JarvisUI:4782-5355`, `_on_gev_send:2931`), `ui_components/hybrid_center.py` (`1,233`-LOC inline HTML string), `ui_components/native_hud.py` (`2,325` LOC), `ui_components/mark58_deck.py` (`1,209` LOC).
- **Dipendenze (DAG)**: `IMPL-201`, `IMPL-202`.
- **Precondizioni**: `test_ui_panels.py`, `test_mark58_deck.py`, `test_native_ui_and_whiteboard.py`, `test_gemini_chat_ui.py` verdi.
- **Step Implementativi Concreti**:
  1. Estrarre `HudCanvas` (`ui.py:183-821`), `Viewer3dBridgeMixin` (`ui.py:1859-1922, 4815-4847`), `GevDockController` (`ui.py:2931`, dove `_on_gev_send` ha `CC=38`/`score=1444`), e `SettingsApplyController` (`ui.py:4378`, `_apply_name_update` `score=1140`) in moduli `ui_components/` dedicati.
  2. Estrarre l'HTML/JS inline da `ui_components/hybrid_center.py:33` (`1,233` LOC) in `assets/hybrid_center/index.html` + JS separato (testabile e lintabile).
  3. Unificare i token palette tra `ui_components/theme.py` (`C`) e `ui_components/mark58_deck.py` (`M58`) in un'unica sorgente reattiva (eliminando derive di colore come `#010d14` vs `#010e14`).
- **Verifica / Acceptance Test**:
  Suite UI offscreen (`QT_QPA_PLATFORM=offscreen`) + `tests/test_startup.py -m live` verdi; `ui.py` `< 2,500` LOC.
- **Rollback**: Mantenere re-export dei simboli pubblici (`MainWindow`, `JarvisUI`, `HudCanvas`) in `ui.py`.
- **Stop-Conditions**:
  - Se PyQt6 WebEngine (`test_viewer3d.py`) mostra crash access violation (`-1073741819`) in suite non-offscreen dopo split dei widget, verificare ownership `QObject` parent-child e lifecycle `deleteLater()` prima di procedere.

#### `IMPL-212` — Convergenza `MultifunctionalBrain`, `ConversationOrchestrator`, `DAGTaskEngine` & `ActionPolicy`
- **Priorità / Stato**: `P1` | `PRONTO`
- **Scope & Target Files**: `core/multi_agent_brain.py` (`395` LOC), `kernel/dag.py` (`143` LOC), `orchestrator/conversation.py` (`260` LOC), `orchestrator/plugins.py`, `agents/supervisor_agent.py` (`71` LOC), `core/agent_os.py` (`243` LOC), `core/terminal_guard.py`, `core/confirm.py`, `actions/orchestrate_agents.py`.
- **Dipendenze (DAG)**: `IMPL-209`, `IMPL-210`.
- **Precondizioni**: `tests/test_multi_agent_brain.py`, `tests/test_nextgen_pillars_wave_e.py`, `tests/test_agent_os.py` verdi.
- **Step Implementativi Concreti**:
  1. Adattare `MultifunctionalBrain` per usare internamente `kernel.dag.DAGTaskEngine` invece di duplicare il ciclo topologico/asyncio, preservando `SharedBlackboard` e `BrainMemoryStore`.
  2. Introdurre `kernel/action_policy.py` (`IMPL-ARCH-001` A3) che combina `AgentOS.mediate()` + `TerminalGuard` + `ActionAuthorizer` (con callback di conferma umana Qt/HUD/Chat) in un unico gate per `ConversationOrchestrator` e `ActionRegistry`.
  3. Migrare `agents/supervisor_agent.py`, `research_agent.py`, `coder_agent.py`, `debugger_agent.py` come plugin registrabili in `AgentRegistry` (`orchestrator/plugins.py`).
  4. Collegare `ConversationOrchestrator` alla chat testuale locale in `main.py` dietro flag `JARVIS_CONVERSATION_ORCHESTRATOR=1` (mantenendo Gemini Live audio path invariato finché non validato live).
- **Verifica / Acceptance Test**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -q tests/test_multi_agent_brain.py tests/test_nextgen_pillars_wave_e.py tests/test_orchestrator_agent_integration.py tests/test_agent_os.py
  ```
- **Rollback**: Disattivare `JARVIS_CONVERSATION_ORCHESTRATOR=0` per tornare al path legacy immediato.
- **Stop-Conditions**:
  - **STOP ASSOLUTO**: nessuna azione di classe `write` o `destructive` (terminale, computer input, launcher, kill process) può passare da `ConversationOrchestrator` senza test di regressione che dimostri blocco pre-conferma umana equivalente al legacy.

---

### Orizzonte H4 (Next-Gen / Fasi 3–10 & `F1→F8` Alignment)

#### `IMPL-213` — Wiring & Convalida Fasi 3–6 (`Fables`, `GameLoop`, `ChatOrchestrator + IntellectualCore`, `Social`)
- **Priorità / Stato**: `P2` | `PIANIFICATO`
- **Scope & Target Files**: `core/fables_live_executor.py`, `core/game_loop.py`, `agents/game_player_agent.py`, `core/intellectual_core.py`, `core/chat_orchestrator.py`, `agents/social_agent.py`, `core/social_publishers.py`, `actions/`.
- **Dipendenze (DAG)**: `IMPL-212`.
- **Precondizioni**: Ciclo `F1→F8` (`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`), flag di sicurezza espliciti (`--confirm-live`, `MOCK-ONLY` per social senza API ufficiali).
- **Step Implementativi Concreti**:
  1. **Fase 1+5**: collegare `IntellectualCore` dentro `ChatOrchestrator` per bozze criticate multi-turno (max 2 revisioni `CriticLoop`), con provider ricerca disattivato di default.
  2. **Fase 3**: eseguire `F7` live controllata di `FablesLiveExecutor` (`--simulate-fables-workflow` verde + `--live-fables-workflow --confirm-live` con raccolta >=3 evidenze in `workflows.sqlite3`).
  3. **Fase 4**: esporre `game_player_agent` / `GameLoop` come azione opt-in su finestra/gioco esplicito (Subway Surf / Snake lento) con stop-condition hardware `ESC` e latency benchmark.
  4. **Fase 6**: mantenere `SocialAgent` / `OfficialApiPublisher` in modalità `MOCK-ONLY` dichiarata finché non vengono configurati adapter OAuth/API ufficiali approvati (rispetto rigido ToS, zero scraping).
- **Verifica / Acceptance Test**:
  Suite mirata `test_fables_*.py`, `test_game_loop.py`, `test_chat_orchestrator.py`, `test_intellectual_core.py`, `test_social_publishers.py` verde + report `F7` live firmato.
- **Rollback**: Flag opt-in disattivabili per singola fase.
- **Stop-Conditions**:
  - **STOP**: vietato automatizzare social (Instagram/TikTok) senza API ufficiali o tentare login/scraping browser non autorizzato (`prompts/copilot_prompt.md:269`).

#### `IMPL-214` — Wiring & Hardening Fasi 7–10 (`Server 24/7`, `Telefono`, `Terminal Override`, `CUA`)
- **Priorità / Stato**: `P2` | `PIANIFICATO`
- **Scope & Target Files**: `server/app.py`, `server/heartbeat.py`, `core/phone_channel.py`, `core/message_router.py`, `core/terminal_agent.py`, `core/terminal_guard.py`, `actions/cua_driver.py`, `core/browser_automation.py`, `pyproject.toml` (`[project.scripts]`).
- **Dipendenze (DAG)**: `IMPL-203`, `IMPL-212`.
- **Precondizioni**: `IMPL-212` (`ActionPolicy` unificato), `SecretStore` leggibile (`phone:telegram:bot_token`).
- **Step Implementativi Concreti**:
  1. **Fase 7+8**: aggiungere entry point `jarvis-server = "server.app:main"` (con token obbligatorio `api_token` non opzionale in modalità daemon, bind `127.0.0.1:8768`), collegare `HeartbeatService` a `TelegramAdapter` (`core/phone_channel.py`) e `core/message_router.py` al `ConversationOrchestrator` headless (`server` non deve importare PyQt6/microfono).
  2. **Fase 9**: validare live il flusso di override temporaneo e log permanente in `workflows.sqlite3` (`terminal_overrides` attualmente `0` righe, `EV-M0-05`) per `TerminalGuard`.
  3. **Fase 10**: verificare live `cua-driver.exe` (`actions/cua_driver.py:34`) con `AgentOS` rate-limit + redaction screenshot (`_slim`) e test ToS-awareness su `BrowserAutomation`.
- **Verifica / Acceptance Test**:
  `tests/test_server.py`, `tests/test_phone_channel.py`, `tests/test_terminal_guard.py`, `tests/test_cua_driver.py` verdi + test soak 24/7 simulato con riavvio `TaskQueue`.
- **Rollback**: Non registrare servizio Windows / lasciare `jarvis-server` disabilitato di default.
- **Stop-Conditions**:
  - **STOP**: mai avviare `server/app.py` con `api_token=None` fuori da test locali controllati; mai bypassare `BUILTIN_POLICY` (`core/agent_os.py:27`) o `blocked_patterns` di `config/terminal_policy.yaml`.

#### `IMPL-215` — Governance `F1→F8`, Eval `my-prompt-library` & Sidecars Phase 3
- **Priorità / Stato**: `P3` | `PIANIFICATO`
- **Scope & Target Files**: `prompts/copilot_prompt.md` (previa approvazione), `docs/03-piani-e-implementazione/impl/ROADMAP.md`, `tests/eval/harness_suite.yaml`, `core/prompt_router.py`, `sidecars/`.
- **Dipendenze (DAG)**: `IMPL-204`, `IMPL-208`, `IMPL-213`, `IMPL-214`.
- **Precondizioni**: Tutte le metriche live audio/UI/TTFT raccolte prima di selezionare qualsiasi hot-module per `sidecars/` (`PERF-POLYGLOT-000.md:483-491`).
- **Step Implementativi Concreti**:
  1. Riallineare `prompts/copilot_prompt.md` e `ROADMAP.md` chiudendo lo stato reale di Fasi 1–10 e registrando i recap `F8`.
  2. Espandere `tests/eval/harness_suite.yaml` usando pattern di regressione strutturati da `my-prompt-library/src/lib/ai/quality-check.prompt.yml` per misurare qualità Fast/Standard/Deep (`core/prompt_router.py`).
  3. Raccogliere baseline live su `runtime/audio_io.py` (callback p95/underrun) e `cua_driver` UIA; solo se una foglia supera la soglia documentata (`>=20%` p95 gain o isolamento richiesto), avviare `PERF-POLYGLOT-000` Phase 3 su `sidecars/rust` o `sidecars/dotnet` dietro flag opt-in.
- **Verifica / Acceptance Test**:
  Suite eval deterministica verde; decision record `PERF-POLYGLOT` aggiornato con numeri live reali prima/dopo.
- **Rollback**: Tenere tutti i flag `JARVIS_POLYGLOT_*` su `0`.
- **Stop-Conditions**:
  - Vietato migrare orchestrazione, routing prompt o policy LLM in Rust/.NET (`PERF-POLYGLOT-000.md:9`).

---

## 6. Tabella Dedicata `DA VALIDARE LIVE` / `UNKNOWN`

Tutte le voci seguenti **non** sono verificabili offline in questo ambiente (`2026-12-06`) e costituiscono i prerequisiti sperimentali obbligatori per sbloccare i rispettivi gate (`H1–H4`):

| ID | Area / Oggetto (`UNKNOWN` / `DA VALIDARE LIVE`) | Origine / Evidenza | Causa Blocco Offline | Procedura Esatta di Validazione Live |
|---|---|---|---|---|
| `UNK-M3-01` | Timeout/render effettivo di `ui.py:4832` (`viewer3d_screenshot`) e WebGL/Rapier in `QWebEngineView` | `EV-M0-02`, `UNK-M0-04`, `LIMITI.md:18` | `QT_QPA_PLATFORM=offscreen` non esegue GLES3/WebGL reale (`PERF-POLYGLOT-000.md:418-438`). | Avviare sessione desktop Windows reale con GPU, eseguire `pytest -m live tests/test_viewer3d.py` e invocare `viewer3d_screenshot()` dopo `IMPL-202`. |
| `UNK-M3-02` | Latenza reale Voice-to-Action, callback `sounddevice` e Barge-In / Echo canceller | `core/echo.py:13-16`, `LIMITI.md:17`, commit `6a8b05c` | Richiede microfono, speaker e stanza acustica reali + API key Gemini Live o Ollama+Piper/Whisper attivi. | Sessione desktop interattiva con misurazione `Audio frame health` (p50/p95 callback, underrun, falsi barge-in su 30 turni). |
| `UNK-M3-03` | Esecuzione e smoke test dei binari nativi `sidecars/dotnet` e `sidecars/rust` + CI GitHub Actions | `EV-M0-06`, `UNK-M0-06`, `BASELINE_TELEMETRY.md:54-55` | `rustc` e `.NET SDK` assenti sull'host corrente (`0` binari su disco); workflow `.github/workflows/build-sidecars.yml` non verificato live. | Eseguire `build-sidecars.yml` su GitHub Actions (oppure installare `rustup` + `.NET 8 SDK` localmente) e verificare `pytest -m requires_sidecar_binary`. |
| `UNK-M3-04` | Comportamento live di `plugins/gev_plugin.py` e versione esatta di `.node/node.exe` su `:4173` | `EV-M0-04`, `UNK-M0-05`, `LIMITI.md:21` | Host Node `v24.13.1` inferiore a `engines.node >=24.14.0` in `_gev-clone/package.json:18`; processo GEV non avviato in analisi statica. | Eseguire `.\gods-eye-view-main\_gev-clone\.node\node.exe --version` e smoke test endpoint `:4173` + tool MCP in sessione live. |
| `UNK-M3-05` | Presenza ed esecuzione di `cua-driver.exe` e `AgentOS` rate-limit/policy in UI Automation reale | `actions/cua_driver.py:34`, `core/agent_os.py` | Eseguibile esterno `cua-driver.exe` non verificato in PATH/`LOCALAPPDATA`; richiede finestre desktop attive. | Verificare `cua_driver` `status` / `get_window_state` su finestra Windows di test (es. Notepad) confermando blocco di `kill_app`/`clipboard_*`. |
| `UNK-M3-06` | Approvazione umana su `prompts/copilot_prompt.md` (`# BOZZA`) & creazione `config/copilot.yaml` | `prompts/copilot_prompt.md:1,9`, `core/copilot_bridge.py:89` | Decisione di governance riservata esclusivamente all'utente proprietario. | Revisione manuale dell'utente su `prompts/copilot_prompt.md` prima di rimuovere `# BOZZA` e sbloccare `CopilotBridge`. |
| `UNK-M3-07` | Soak durability `JARVIS_MEMORY_POOL=1` (`synchronous=NORMAL`) e connettori esterni (`n8n` cloud, OAuth PKCE, Telegram) | `core/memory_store.py:80-83`, `LIMITI.md:16,20`, `EV-M0-05` | Richiede carico multi-giorno reale e credenziali DPAPI / rete esterna (mai lette né usate in audit). | Eseguire soak test applicativo multi-sessione + `diagnostics.py --skip-vision` in ambiente autenticato dall'utente. |
| `UNK-M3-08` | AST completo `jarvis-hud-react/dist/assets/index-CmsnDN1r.js` & import/export WAT dei `5` `.wasm` | `UNK-M0-01`, `UNK-M0-02`, `UNK-M0-03` | Worker JS REA OOM a `4096 MiB` sul minificato; `REA_WABT_BIN_DIRECTORY` assente; Node host `v24.13.1 < 24.15` per REA SQLite. | Installare WABT `1.0.42` e Node `>=24.15` se occorre ispezione WAT/REA nativa; per `jarvis-hud-react` è già giustificata l'archiviazione (`IMPL-207`). |
