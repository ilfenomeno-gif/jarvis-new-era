# 03 — Audit Ottimizzazione, Performance, Dead Code & Refactoring di JARVIS VII

- **Data analisi**: `2026-12-02`
- **Repository analizzato**: `C:\Users\PC\Downloads\jarvis-vii-app`
- **Ruolo specialista**: Ottimizzatore, Performance Tuning & Dead Code Surgeon (`track_03`)
- **Metodologie e Prompt applicati (`my-prompt-library/prompts.csv`)**:
  - Riga `1406` — `Optimization Auditor Agent Role` (`for_devs=TRUE`)
  - Riga `1407` — `Performance Tuning Agent Role` (`for_devs=TRUE`)
  - Riga `1312` — `Dead Code Surgeon - Phased Codebase Audit & Cleanup Roadmap` (`for_devs=FALSE`)
  - Riga `1423` — `Refactoring Expert Agent Role` (`for_devs=TRUE`)
- **Telemetria di riferimento**: [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md)

---

## 1. Executive Summary

L'analisi statica e le misurazioni di import/discovery in sola lettura su **422 file Python di produzione** (più `222` file in `tests/`) mostrano che JARVIS VII ha già beneficiato di importanti interventi di modularizzazione e lazy-loading recenti (commit `f78ac4e`, `eed2f43`, `c3aaade`, `029c09a`), portando il discovery AST di `actions/` a **99 azioni lazy su 101** (`171.8 ms`) e quello di `plugins/` a **20 plugin validi con 0 import eager** (`24.9 ms`).

Tuttavia permangono **colli di bottiglia architetturali e residui di codice morto ad alto ROI**:
1. **Telemetria hardware ridondante (3-4 loop paralleli)**: `HardwareMetricsService` (avviato già all'import di [ui.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L138)), `HudBridge._stats_loop` ([core/hud_bridge.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L447-L492)), `SystemPulse` ([core/system_pulse.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/system_pulse.py#L30-L141)) e `actions/system_monitor.py` ([actions/system_monitor.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/system_monitor.py#L28-L111)) eseguono letture duplicate di CPU/RAM/rete/GPU/temperatura WMI, con un payload combinato SSE serializzato ogni **1.0s** tramite `SymbiosisHub.get_hud_state()`.
2. **Import eager e side-effect al boot**: `import main` carica **527 moduli Python** in **`508.5 ms`** (misurato offline in `.venv`) e `JarvisLive.__init__` istanzia persino `MockChatbot` + `MemoryStore()` SQLite in produzione ([main.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L1386-L1388)).
3. **Artefatti Dead Code ad alto peso**: la directory [jarvis-hud-react/](file:///C:/Users/PC/Downloads/jarvis-vii-app/jarvis-hud-react) occupa **101.91 MB (6.554 file)** senza alcun sorgente `src/` né alcun riferimento runtime; inoltre `ui.py:1682` contiene codice morto (`restoreGeometry` dopo `return`) che impedisce il ripristino della geometria della finestra.
4. **God Files e alta complessità ciclomatica**: `main.py` (`5.529` LOC, `974` branch) e `ui.py` (`5.028` LOC, `551` branch) concentrano logica di routing, sessione, stato e presentazione, insieme a funzioni oltre i 70-100 branch (`gev_plugin.py:824`, `dashboard/server.py:616`, `main.py:3557`, `core/oauth_flow.py:263`).

### Riepilogo Conteggio Finding

| Severità | Conteggio | Scope principale |
|---|---:|---|
| **P0 — Critico** | **3** | Triplo polling hardware/WMI+SSE, I/O sincrono su event loop `async`, `jarvis-hud-react` (101.91 MB) + `ui.py:1682` dead flow |
| **P1 — Alto** | **8** | Cold-import `main.py` (527 moduli), fallback eager `action_loader`, `MockChatbot` in prod, JSON memory `fsync` senza cache, proliferazione thread, moduli orfani (`proactive.py`, `installer.py`, `gev_layers.py`, `viseme.py`), debris root, God Files |
| **P2 — Medio** | **6** | Allocazioni `HudCanvas._step` 60 Hz, letture HTML/YAML non cachate, `143` import inutilizzati (`F401`), doppio stack Playwright (`browser_automation` vs `browser_control`), moduli root chat UI, stack periferici disaccoppiati |
| **P3 — Basso** | **3** | Triage falsi positivi verificati (`_plugin_sandbox_worker.py`, `safe_calculator.py`, `QMenu.exec`), warning NumPy 2.5 in `skimage`, directory storiche/dati (`GEV-Jarvis-Project/`, `logs/`, `n8n-data/`) |
| **Totale** | **20** | Tutti verificati su sorgente e telemetria reale |

---

## 2. Baseline Misurata & Architettura Runtime Attuale

Le seguenti metriche sono state rilevate in sola lettura tramite `.venv\Scripts\python.exe` e dai dati di [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md):

| Metrica Baseline | Valore Misurato | Fonte / Comando di Verifica |
|---|---:|---|
| File Python produzione / test | `422` / `222` | `00_TELEMETRIA_GROUND_TRUTH.md:43-44` |
| Cold import `main` | `508.5 ms` (`527` moduli caricati) | Misurazione diretta read-only `.venv` (`import main`) |
| Import `core.stt` | `110.8 ms` | Misurazione diretta read-only `.venv` |
| Import `ui` (con `PyQt6` + `WebEngine` + `_SysMetrics`) | `86.5 ms` (`WebEngineWidgets`: `46.5 ms`) | Misurazione diretta read-only `.venv` |
| Import `core.hud_bridge` | `65.5 ms` | Misurazione diretta read-only `.venv` |
| Import `core.proactive_engine` | `26.3 ms` | Misurazione diretta read-only `.venv` |
| `core.action_loader` import + `discover_actions` | `143.6 ms` + `171.8 ms` (`101` valide: `99` lazy, `2` eager, `8` fallback AST) | Misurazione diretta read-only `.venv` |
| `core.plugin_loader.discover_plugins` | `24.9 ms` (`20` validi, `0` caricati eager, `19` sandboxed) | Misurazione diretta read-only `.venv` |
| Errori Ruff statici | `824` (`143` `F401`, `212` `I001`, `118` `E701`, `64` `SIM105`, `10` `F841`) | `00_TELEMETRIA_GROUND_TRUTH.md:430-467` |
| Impronta disco `jarvis-hud-react/` | `101.91 MB` (`6.554` file) | Scansione filesystem read-only |
| Impronta disco `gods-eye-view-main/` | `573.80 MB` (`11.555` file) | Scansione filesystem read-only |
| Impronta disco `assets/` / `tests/` / `.venv/` | `42.84 MB` / `35.60 MB` / `2324.00 MB` | Scansione filesystem read-only |

```mermaid
flowchart LR
    subgraph Boot["Boot Eager (main.py + ui.py)"]
        M["main.py (5529 LOC)"] -->|"import top-level (508.5 ms, 527 mod)"| U["ui.py (5028 LOC)"]
        U -->|"import-time line 138"| HWM["HardwareMetricsService (1.5s loop + WMI)"]
        M -->|"JarvisLive.__init__"| AL["action_loader (99 lazy / 8 fallback)"]
        M -->|"JarvisLive.__init__"| PL["plugin_loader (20 AST, 0 loaded)"]
        M -->|"JarvisLive.__init__"| CH["ChatOrchestrator(MockChatbot) -> SQLite"]
    end
    subgraph RuntimeLoops["Loop & Thread Concorrenti a Regime"]
        HWM -->|"ogni 1.5s"| UIPaint["HudCanvas._step() (60Hz logic / 30Hz paint)"]
        HB["HudBridge._stats_loop (1.0s)"] -->|"SSE JSON + psutil.pids()"| SH["SymbiosisHub.get_hud_state()"]
        SP["SystemPulse (5.0s)"] --> SH
        PM["ProcessMaster"] --> SH
        NS["NetworkSecurity (30s)"] --> SH
        MM["MultiMonitor (3s)"] --> SH
        CA["ContextAwareness"] --> PE["ProactiveEngine (30s)"]
    end
```

---

## 3. Audit Ottimizzazione & Performance Tuning (`1406` & `1407`)

### 3.1 Colli di Bottiglia Critici e Alti (CPU, I/O, Event Loop, Memoria)

#### [PERF-P0-01] Quadruplicazione telemetria hardware e polling ridondante (1.0s / 1.5s / 5.0s)
- **Evidenze**:
  - [ui.py:138-139](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L138-L139): `_metrics = _SysMetrics()` istanzia `HardwareMetricsService` **a import-time**, avviando subito un thread daemon ogni `1.5s` ([core/hw_metrics.py:192-221](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hw_metrics.py#L192-L221)). Ad ogni tick su Windows, `_get_temp()` chiama `read_temperature_celsius()` ([core/hw_metrics.py:154-186](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hw_metrics.py#L154-L186)) che tenta `psutil.sensors_temperatures()` (fallendo e catturando l'eccezione ogni 1.5s) e poi apre una connessione COM `wmi.WMI(namespace="root/wmi").MSAcpi_ThermalZoneTemperature()`.
  - [core/hud_bridge.py:270,447-492](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L270): il thread `hud-stats` esegue ogni **1.0s** un secondo campionamento completo (`psutil.cpu_percent`, `virtual_memory`, `boot_time`, `len(psutil.pids())`, `disk_usage`, `net_io_counters`, `read_max_temperature_celsius`, `read_nvidia_gpu_metrics()`) e invoca `self.symbiosis_provider()` -> `SymbiosisHub.get_hud_state()` ([main.py:1487](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L1487), [core/symbiosis_hub.py:172-190](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/symbiosis_hub.py#L172-L190)), che acquisisce lock su 4 moduli, copia snapshot, ordina la lista processi per CPU e serializza JSON su SSE.
  - [core/system_pulse.py:36,133,257-480](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/system_pulse.py#L36): `SystemPulse` esegue un terzo campionamento completo ogni **5.0s** (inclusa enumerazione partizioni disco, batteria, GPU VRAM, `len(psutil.pids())` e WMI temperatura).
  - [actions/system_monitor.py:28-111](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/system_monitor.py#L28-L111): reimplementa per la quarta volta `_nvml_gpu()`, `_get_gpu_usage()` e `_get_cpu_temp()` invece di delegare a `core/hw_metrics.py`.
- **Impatto**: CPU background costante, contention sui lock di `SymbiosisHub`, leak/overhead COM WMI su Windows ogni 1.5s e 5.0s anche quando nessun pannello HUD/monitor è aperto.
- **Rimedio**:
  - Unificare `HardwareMetricsService` e `HudBridge._stats_loop` per consumare lo snapshot di `SystemPulse` (single producer, multi-consumer con `snapshot()` già lock-free/copy-light), eliminando il thread in `ui.py:138` a import-time (avvio lazy in `MainWindow.__init__` / `JarvisLive`).
  - Memoizzare la disponibilità di `psutil.sensors_temperatures()` e `wmi` dopo il primo fallimento per evitare `import wmi` / COM query fallite a ripetizione.
  - Ridurre `HudBridge._stats_loop` da `1.0s` a `2.0-3.0s` (o push delta-only quando i client SSE sono `0`!). Guardare `if not self._clients: wait(interval)` evita serializzazioni JSON e chiamate `symbiosis_provider()` a vuoto quando nessun client è connesso!

#### [PERF-P0-02] Operazioni I/O sincrone su Event Loop `async` e mancato connection pooling HTTP
- **Evidenze**:
  - [dashboard/server.py:958-972](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L958-L972): `async def list_files(req: Request)` chiama `self._uploads_dir.iterdir()` e `p.stat()` due volte per file in modo sincrono sul thread dell'event loop FastAPI/uvicorn.
  - [dashboard/server.py:906-912](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L906-L912): `async def upload_file` esegue `while dest.exists():` sincrono sul thread event loop.
  - [core/brain_router.py:97-102](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/brain_router.py#L97-L102): `_stream_ollama()` usa `with httpx.stream("POST", ...)` creando un nuovo `httpx.Client` (nuova connessione TCP + pool) a ogni turno conversazionale locale invece di riusare un client persistente con keep-alive.
  - [core/local_rag.py:114-162,180-209](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/local_rag.py#L114-L162): `search()` senza `root_id` chiama `_authorized_roots()` -> `_authorized_root()` che rilegge `rag_allowlist.json` da disco e percorre tutte le `parents` per verificare reparse point ad ogni singola query.
- **Impatto**: Stalli sull'event loop condiviso di `dashboard/server.py` (WebSocket audio telefono + SSE) e latenza extra di handshake TCP/filesystem sulle query locali.
- **Rimedio**: Spostare `list_files` / `dest.exists()` in `asyncio.to_thread(...)`; riusare un `httpx.Client` singleton con timeout configurato in `BrainRouter`; cachare l'allowlist di `LocalRAG` con controllo `(st_mtime_ns, st_size)`.

#### [PERF-P1-01] Cold-import di `main.py` (527 moduli, `508.5 ms`) e catena eager in `JarvisLive.__init__`
- **Evidenze**:
  - [main.py:61-181](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L61-L181): nonostante il pattern `_LAZY_MODULE_ATTRS` ([main.py:5477-5508](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L5477-L5508)), `main.py` importa eager a livello modulo `core.stt` (`110.8 ms`), `ui` (`86.5 ms`, che importa `PyQt6.QtWebEngineWidgets` `46.5 ms` e `core.browser_automation`), `core.hud_bridge` (`65.5 ms`), `core.proactive_engine` (`26.3 ms`), `core.accessibility`, `core.guardrails`, `core.oauth_flow` (via `ui.py:60`), ed esegue `LIVE_MODEL = resolve_live_model(API_CONFIG_PATH)` ([main.py:181](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L181)).
  - Con `python main.py --check-startup` ([main.py:54-56](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L54-L56)) il check esce prima degli import, ma per `JarvisUI` o import da test/CLI (`from runtime import get_main_module`), vengono caricati tutti i 527 moduli.
- **Impatto**: Rallentamento cold-boot desktop e memoria RSS iniziale elevata anche quando funzioni come STT locale, WebEngine GEV, OAuth o `BrowserAutomation` non sono ancora usate.
- **Rimedio**: Spostare `core.stt`, `core.hud_bridge`, `core.proactive_engine`, `core.browser_automation` e `core.oauth_flow` in import lazy dentro `JarvisLive` / metodi UI che li utilizzano (es. `show_hud_browser` / `begin_oauth`), riducendo i moduli caricati al boot di ~35-45%.

#### [PERF-P1-02] Fallback eager su 8 azioni in `core/action_loader.py` + `find_spec()` su tutte le 101 azioni
- **Evidenze**:
  - Misurazione diretta su `discover_actions('actions')`: `143.6 ms` di import + `171.8 ms` di scansione (`315.4 ms` totali).
  - `dynamic_fallbacks = ['app_launcher.py', 'idea_delete.py', 'idea_list.py', 'idea_remind.py', 'idea_research.py', 'idea_save.py', 'idea_update.py', 'ui_layout.py']`:
    - [actions/app_launcher.py:635](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/app_launcher.py#L635) usa `} if enabled() else None` che `_eval_static_ast` non risolve staticamente (`_DYNAMIC_TOOL`), forzando l'import eager di `app_launcher.py` (635 LOC + dipendenze Windows/registry).
    - [actions/ui_layout.py:87-89](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/ui_layout.py#L87-L89) usa `_NAMES` e `", ".join(WORKSPACES)` importato da `core.ui_panels`, forzando l'import eager.
    - I 6 file `actions/idea_*.py` (es. [actions/idea_save.py:4](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/idea_save.py#L4)) scrivono `FEATURE_FLAG = _idea_common.FEATURE_FLAG` (`ast.Attribute`), causando l'import eager di tutti e 6 i moduli **anche quando `JARVIS_IDEA_INCUBATOR` è disattivato**!
  - [core/action_loader.py:320-342](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/action_loader.py#L320-L342): `_check_unconditional_imports()` chiama `importlib.util.find_spec(pkg)` per ogni import top-level di tutte le ~99 azioni statiche ad ogni avvio, anche per pacchetti stdlib o già verificati.
- **Rimedio**: Usare stringhe letterali `FEATURE_FLAG = "JARVIS_IDEA_INCUBATOR"` nei 6 file `idea_*.py`; spostare `enabled()` in `FEATURE_FLAG` o attributo statico in `app_launcher.py`; rendere statici i valori enum in `ui_layout.py`; e saltare `find_spec()` in `_check_unconditional_imports` per `sys.stdlib_module_names` + cachare i `pkg` già verificati in un `set[str]` locale alla chiamata `discover_actions`.

#### [PERF-P1-03] Istanziazione di `MockChatbot` e apertura `MemoryStore` SQLite in produzione in `JarvisLive.__init__`
- **Evidenze**:
  - [main.py:1343,1386-1388](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L1343): `from core.chatbot_bridge import MockChatbot` ... `self._chat_orchestrator = ChatOrchestrator(chatbots={"MockChatbot": MockChatbot()})`.
  - [core/chat_orchestrator.py:72-84](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/chat_orchestrator.py#L72-L84): `ChatOrchestrator.__init__` apre/inizializza `MemoryStore()` (4 `CREATE TABLE IF NOT EXISTS` + `PRAGMA journal_mode = WAL`) ed esegue `recall("session", ...)` su SQLite al boot anche se l'utente non userà mai il planner chatbot.
- **Rimedio**: Rimuovere `MockChatbot` dall'inizializzazione di produzione (o renderlo lazy on-demand dietro flag esplicito `JARVIS_ENABLE_CHATBOT_MOCK=1`).

#### [PERF-P1-04] Cache mancante e `os.fsync()` sincrono in `memory/memory_manager.py`
- **Evidenze**:
  - [memory/memory_manager.py:112-127](file:///C:/Users/PC/Downloads/jarvis-vii-app/memory/memory_manager.py#L112-L127): `load_memory()` rilegge e parsa `memory/long_term.json` da disco ad ogni chiamata (`search_memory`, `update_memory`, `format_memory_for_prompt`).
  - [memory/memory_manager.py:28-40](file:///C:/Users/PC/Downloads/jarvis-vii-app/memory/memory_manager.py#L28-L40): `load_user_profile()` rilegge `config/user_profile.json` ad ogni chiamata; in [core/proactive_engine.py:180-181](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/proactive_engine.py#L180-L181) viene invocato ad ogni `tick()` (ogni 30s).
  - [memory/memory_manager.py:151-178](file:///C:/Users/PC/Downloads/jarvis-vii-app/memory/memory_manager.py#L151-L178): `_trim_to_limit()` serializza `json.dumps(memory)` (fino a 200 KB) prima di ogni salvataggio e `save_memory()` ([memory/memory_manager.py:181-204](file:///C:/Users/PC/Downloads/jarvis-vii-app/memory/memory_manager.py#L181-L204)) esegue `json.dumps(..., indent=2)` + `os.fsync()` sincrono.
- **Rimedio**: Introdurre una cache in-RAM indicizzata su `stat().st_mtime_ns` e `st_size` per `load_memory()` e `load_user_profile()`; evitare `json.dumps(memory)` dentro `_trim_to_limit()` finché `len(payload)` non è calcolato una sola volta in `save_memory()`.

#### [PERF-P1-05] Proliferazione di thread daemon ad-hoc senza `ThreadPoolExecutor` limitato
- **Evidenze**:
  - Oltre **15 thread daemon fissi** attivi a regime (elencati via `git grep -n "threading.Thread"`): `HardwareMetricsService`, `hud-http`, `hud-stats`, `jarvis-system-pulse`, `ProcessMaster`, `symbiosis-clipboard`, `NetworkSecurityMonitor`, `MultiMonitorManager`, `context-awareness`, `proactive-engine`, `n8n-outbox`, `jarvis-scheduler`, `ProcessWatchdog`, `task-runner`, `tool_server`, `jarvis-command-fifo`, `runner_thread`.
  - Inoltre **16+ call-site** creano thread non limitati one-shot per richieste/comandi/TTS: [main.py:359,1466,1939,2724,2733,2848,2982,3026,3281,3522,4603,5167](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L359) e [ui.py:3881,4073,4325,4375](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L3881).
- **Rimedio**: Sostituire i thread one-shot con un `ThreadPoolExecutor(max_workers=8, thread_name_prefix="jarvis-bg")` gestito nel lifecycle di `JarvisLive` (con shutdown deterministico), e consolidare i loop di telemetria hardware.

#### [PERF-P2-01] `HudCanvas._step()` a 60 Hz (`17 ms`) con riallocazione liste particelle e `QTimer` layout
- **Evidenze**:
  - [ui.py:213-215,293-431](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L213-L215): `_tmr` scatta ogni `17 ms` (~59 Hz) chiamando `_step()` che ricrea due liste (`self._pulses = [...]` e `self._particles = [[...] for ...]`) e invoca `self._hud_animator.update(now, _allow_reload=False)` anche quando la finestra è minimizzata o coperta dal tab GEV (`_gev_view_stack`).
  - [ui.py:1582-1584,1659-1671](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L1582-L1584): `_layout_timer` scatta ogni `5000 ms`, chiama `saveState()` + `saveGeometry()` + `repr(sorted(...))` per confronto fingerprint anche se nessun evento resize/move/panel si è verificato.
- **Rimedio**: Sospendere `_tmr` quando `not self.isVisible()` o quando il tab GEV a schermo intero copre il canvas; sostituire il polling `5000 ms` di `_persist_layout` con debounce su `resizeEvent`/`moveEvent`/cambio pannello.

#### [PERF-P2-02] Ricostruzione ripetuta di `SecretStore` e policy YAML in `core/llm_engine.py`
- **Evidenze**:
  - [core/llm_engine.py:48-56,89-105](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/llm_engine.py#L48-L56): `LLMEngine.__init__()` legge e parsa `config/llm_policy.yaml` ad ogni istanziazione; `_resolve_key()` istanzia `SecretStore(config/secrets.json)` (con lettura e decrittazione disco) ad ogni chiamata di esecuzione LLM.
  - [core/llm_engine.py:170-171,456](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/llm_engine.py#L170-L171): metodo `embed` non implementato (`raise NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`).

#### [PERF-P2-03] Letture file ripetute e scansioni `rglob` in `hud_bridge.py`, `dashboard/server.py` e `computer_loop.py`
- **Evidenze**:
  - [core/hud_bridge.py:133-139](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L133-L139): `do_GET("/")` rilegge `jarvis_hud.html` da disco ad ogni richiesta invece di cacharlo con controllo `mtime`.
  - [dashboard/server.py:674-677](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L674-L677): `index()` esegue `.replace("__IP__", ...).replace("__PORT__", ...)` ad ogni GET.
  - [core/computer_loop.py:554-575,637-656](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/computer_loop.py#L554-L575): `search_text` e `count_lines` eseguono `root.rglob("*.py")` filtrando `_SKIP_DIRECTORY_NAMES` dopo la traversata (entrando comunque dentro `.venv/` e `node_modules/` durante `rglob` prima di scartare `path.parts`!). In un repo con `.venv` da 50.485 file, `rglob` invece di `os.walk` con pruning in-place di `dirnames[:]` è ordini di grandezza più lento!

---

## 4. Audit "Dead Code Surgeon" (`1312`)

### 4.1 Phase 1 & Phase 2 — Triage Verificato dei Moduli Candidati Orfani e Stack Duplicati

Dalla scansione statica in [00_TELEMETRIA_GROUND_TRUTH.md §7](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md#L249-L263) e dall'ispezione di root, cartelle JS/HTML e `actions/` senza `TOOL`, ogni candidato è stato sottoposto a verifica incrociata con `git grep` e lettura diretta per **escludere i falsi positivi**.

| Target / File / Cartella | Dimensione / LOC | Categoria | Verifica Riferimenti | Verdetto | Risk Level (Cleanup) | Azione Consigliata |
|---|---:|---|---|---|---|---|
| [jarvis-hud-react/](file:///C:/Users/PC/Downloads/jarvis-vii-app/jarvis-hud-react) (`dist/`, `node_modules/`) | **101.91 MB** (`6.554` file, `24` LOC) | `PHANTOM_DEP` / Build residua | Solo esclusioni in `pyproject.toml:112` e `.github/workflows/quality-tests.yml:36`; zero `src/`, zero import/server | **DEAD (Confermato)** | 🔴 HIGH | `DELETE` (dopo verifica git history se archiviato) |
| [ui.py:1682](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L1682) (`self.restoreGeometry(...)`) | `1` LOC (bug logico) | `DEAD_FLOW` | Immediatamente dopo `return` in `_load_saved_layout()` (`ui.py:1681`) | **DEAD FLOW (Bug attivo!)** | 🔴 HIGH (Fix, non delete!) | Spostare fuori dal blocco `if problems:` |
| [actions/proactive.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/proactive.py) | `128` LOC | `UNREACHABLE_DECL` | Zero `TOOL`, zero import; `main.py:109` usa `core/proactive_engine.py` | **DEAD (Superato da `core/proactive_engine.py`)** | 🔴 HIGH | `DELETE` |
| [core/installer.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/installer.py) | `137` LOC | `UNREACHABLE_DECL` | Zero import in tutto il repo; sostituito da `core/dependency_installer.py` + `setup.py` | **DEAD (Superato)** | 🔴 HIGH | `DELETE` |
| [core/gev_layers.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/gev_layers.py) | `86` LOC | `UNREACHABLE_DECL` | Zero import in tutto il repo; `ui.py:83-90` hardcoda `_GEV_LAYERS` (6 voci vs 26) | **DEAD / UNWIRED** | 🟡 MEDIUM | `MANUAL_VERIFY`: cablare in `ui.py` o eliminare |
| [core/viseme.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/viseme.py) | `275` LOC | `UNREACHABLE_DECL` | Zero import in produzione e test; citato solo in [LIMITI.md:15](file:///C:/Users/PC/Downloads/jarvis-vii-app/LIMITI.md#L15) | **DORMANT / UNWIRED** | 🟡 MEDIUM | `MOVE_TO_ARCHIVE` o completare cablaggio avatar |
| [JARVIS_Mark-LIV_Mappa_3D_v3 (1).html](file:///C:/Users/PC/Downloads/jarvis-vii-app/JARVIS_Mark-LIV_Mappa_3D_v3%20(1).html) | `78.9 KB` (`329` LOC) | `UNREACHABLE_DECL` | Zero riferimenti nel repo; export statico vecchio di mappa 3D Mark-LIV | **DEAD (Artefatto export)** | 🔴 HIGH | `DELETE` o spostare in `docs/` |
| [ada.txt](file:///C:/Users/PC/Downloads/jarvis-vii-app/ada.txt), [[NOME RACCONTO].txt](file:///C:/Users/PC/Downloads/jarvis-vii-app/%5BNOME%20RACCONTO%5D.txt), [.gitignore.bak-20261103-230306](file:///C:/Users/PC/Downloads/jarvis-vii-app/.gitignore.bak-20261103-230306) | `~5.8 KB` | Debris root | File temporanei/backup nella root del progetto | **DEAD (Debris)** | 🔴 HIGH | `DELETE` |
| `143` unused imports (`F401`), `10` unused vars (`F841`) | ~`153` righe | `PHANTOM_DEP` | Segnalati da Ruff (`00_TELEMETRIA_GROUND_TRUTH.md:433,446`) | **DEAD IMPORTS/VARS** | 🔴 HIGH | `DELETE` via `ruff check --fix` |
| [core/llm_engine.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/llm_engine.py) (`embed` / adapter layer) | `506` LOC | Parzialmente orfano | Usato **solo** da [core/harness/judge.py:142](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/harness/judge.py#L142) e `tests/test_llm_engine.py`; runtime usa `providers/` + `brain_router.py` | **ALIVE (Harness-only)** | 🟢 LOW | `MANUAL_VERIFY`: consolidare con `providers/` |
| [core/_plugin_sandbox_worker.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/_plugin_sandbox_worker.py) | `52` LOC | **Falso Positivo** | Caricato via path in subprocess da [core/plugin_sandbox.py:29](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/plugin_sandbox.py#L29) | **ALIVE (Subprocess worker)** | — | `SUPPRESS_WITH_COMMENT` / Tenere |
| [core/safe_calculator.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/safe_calculator.py) | `214` LOC | **Falso Positivo** | Eseguito via `python -I -S` da [core/coder_agent.py:272](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/coder_agent.py#L272) | **ALIVE (Sandbox worker)** | — | Tenere |
| [benchmarks/bench_*.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/benchmarks/bench_core.py) (5 script) | `1.730` LOC tot | **Falso Positivo** | Script CLI di benchmark standalone (`__main__`) | **ALIVE (Tooling dev)** | — | Tenere |
| [gemini_chat_window.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/gemini_chat_window.py), [gev_chat.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/gev_chat.py) | `233` + `118` LOC | **Falso Positivo (Debito strutturale)** | Importati attivamente in [ui.py:22-23,2223,5018](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L22-L23) e testati in `tests/test_gemini_chat_ui.py` | **ALIVE (Root clutter)** | 🟡 MEDIUM | Spostare in `ui_components/` con re-export temporaneo |
| `orchestrator/`, `adapters/`, `server/`, `sidecars/` | `~910` LOC | **Falso Positivo** | Documentati e testati in [docs/MODULE_TRIAGE.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/MODULE_TRIAGE.md) | **ALIVE (Hexagonal / Optional)** | 🟢 LOW | Mantenere come da `MODULE_TRIAGE.md` |

### 4.2 Verifiche Prima di Rimuovere (Anti-False-Positive Checklist)
- [ ] Verificare con `git log -S` che nessun hook CI esterno o script locale utente punti a `jarvis-hud-react/` prima di rimuovere i `6.554` file (`101.91 MB`).
- [ ] Verificare che `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html` non sia referenziato in script PowerShell locali esterni o collegamenti desktop.
- [ ] Eseguire l'intera suite `pytest -q` dopo ogni batch di rimozione, ricordando che `tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token` ha già un failure preesistente (`WinError 10053`, `00_TELEMETRIA_GROUND_TRUTH.md:382-413`).
- [ ] Non rimuovere mai `core/_plugin_sandbox_worker.py` né `core/safe_calculator.py` (invocazione dinamica via `Path(__file__).with_name(...)` in subprocess).

### 4.3 Cleanup Roadmap in 3 Batch Sequenziali

| Batch | Target inclusi | LOC Python rimossi (stima) | Spazio disco liberato | Ordine sicuro di intervento |
|---|---|---:|---:|---|
| **Batch 1 — 🔴 HIGH (Immediato, zero rischi)** | `jarvis-hud-react/`, `actions/proactive.py`, `core/installer.py`, `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html`, `ada.txt`, `[NOME RACCONTO].txt`, `.gitignore.bak-20261103-230306`, Ruff `F401`/`F841` | `~420` LOC Python + `~329` HTML | **~102.0 MB** (`6.558` file) | 1. Backup/verifica git status -> 2. Rimozione `jarvis-hud-react/` e debris root -> 3. Rimozione `actions/proactive.py` e `core/installer.py` -> 4. `ruff check --select F401,F841 --fix` -> 5. `pytest` |
| **Batch 2 — 🟡 MEDIUM (Verifica prima di decidere)** | `core/gev_layers.py` (cablare in `ui.py` vs eliminare), `core/viseme.py` (archiviare in `docs/` o cablare in `core/avatar.py`), fix `ui.py:1682` (`restoreGeometry`), spostamento `gemini_chat_window.py` & `gev_chat.py` in `ui_components/` | `~86-361` LOC (se archiviati) | `< 0.1 MB` | 1. Fix `ui.py:1682` -> 2. Decisione prodotto su `gev_layers.py` e `viseme.py` -> 3. Refactor `gemini_chat_window.py`/`gev_chat.py` in `ui_components/` |
| **Batch 3 — 🟢 LOW (Consolidamento architetturale)** | `core/llm_engine.py` vs `providers/`, `core/browser_automation.py` vs `actions/browser_control.py`, deduplicazione `actions/system_monitor.py` -> `core/hw_metrics.py` | `~400-600` LOC duplicati | `< 0.5 MB` | 1. Deprecare `actions/system_monitor.py` reader duplicati -> 2. Unificare adapter LLM tra `harness/judge.py` e `providers/` -> 3. Audit `GEV-Jarvis-Project/` |

### 4.4 Executive Summary Dead Code Surgeon

| Metrica | Valore |
|---|---:|
| Totale finding di triage esaminati | `15` (inclusi `5` falsi positivi scagionati) |
| Rimozioni ad alta confidenza (Batch 1) | `7` target/gruppi (`actions/proactive.py`, `core/installer.py`, `jarvis-hud-react/`, debris root, `153` `F401`/`F841`) |
| LOC Python eliminabili con alta confidenza | `~420` LOC (più `~360` LOC di Batch 2 e `~500` LOC di deduplicazione Batch 3) |
| Import/variabili morte (`F401` + `F841`) | `143` + `10` = `153` |
| File/directory sicuri da eliminare subito | `6` file singoli + `1` directory (`jarvis-hud-react/`, `6.554` file) |
| Risparmio disco immediato stimato | **~102.0 MB** (sul repository attivo, escluse `.venv` e `my-prompt-library`) |

---

## 5. Audit Refactoring & Scomposizione "God Files" (`1423`)

### 5.1 Analisi Top God Files e Funzioni ad Alta Complessità

| File / Funzione | LOC | Branch AST | Code Smell Principale | Piano di Scomposizione Suggerito |
|---|---:|---:|---|---|
| [main.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py) (`_handle_local_text` `:3557`, `_process_text_command` `:2486`, `_route_voice_transcript` `:3113`) | `5.529` (`361` / `181` / `104`) | `974` (`78` / `42` / `32`) | God Class `JarvisLive` con responsabilità miste (audio, routing locale/cloud, conferma tool, loop Ollama, lifecycle) | Estrarre `runtime/local_chat_loop.py` (`_handle_local_text` + policy conferma) e `runtime/text_router.py` (`_process_text_command` con chain-of-responsibility dichiarativa). |
| [ui.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py) (`_on_gev_send` `:2670`, `_step` `:293`) | `5.028` (`190` / `139`) | `551` (`37` / `32`) | God File UI; logica GEV view-state mescolata ai widget Qt; `QTimer` painting + fisica particelle in `HudCanvas` | Estrarre `ui_components/gev_bridge_controller.py` per `_on_gev_send`/state machine camera GEV, e `ui_components/hud_canvas.py` per `HudCanvas`. |
| [plugins/gev_plugin.py:824](file:///C:/Users/PC/Downloads/jarvis-vii-app/plugins/gev_plugin.py#L824) (`run`) | `1.141` (`314`) | `242` (`107`) | Mega-dispatcher `if/elif` su `action` (15 azioni con validazione inline ripetuta) | Tabella `ACTION_HANDLERS: dict[str, Callable]` + validatori tipizzati riusabili (`_require_year`, `_require_finite_range`) — riduce `run()` da 107 a ~12 branch. |
| [dashboard/server.py:616](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L616) (`_build_app`) | `1.166` (`417`) | `263` (`84`) | Monolite di routing HTTP/WS + auth + upload + HTML inline | Estrarre router modulari FastAPI (`auth_routes`, `files_routes`, `ws_routes`) e spostare HTML di `/auto-login` in template statici. |
| [core/oauth_flow.py:263](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/oauth_flow.py#L263) (`begin_loopback_oauth`) | `736` (`474`) | `148` (`72`) | Funzione da 474 LOC che combina validazione URI, registrazione dinamica client, loopback HTTP server, PKCE e refresh/salvataggio segreti | Scomporre in `_resolve_or_register_client()`, `_build_authorize_url()`, `_await_loopback_callback()`, `_exchange_and_store_tokens()`. |
| [actions/browser_control.py:1340](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/browser_control.py#L1340) & [core/browser_automation.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/browser_automation.py) | `1.589` + `704` | `299` + `120` | Due stack Playwright separati (async con profilo reale vs sync isolato) | Unificare i validatori URL/selector/zoom in un modulo comune `core/browser_common.py` e documentare i confini tra profilo utente (`actions`) e sandbox isolata (`core`). |
| [core/computer_loop.py:491,668](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/computer_loop.py#L491) (`_execute_action`, `_execute_browser_action`) | `1.141` (`176` / `160`) | `307` (`58` / `55`) | Strategy dispatch tramite catene `if operation == ...` + filesystem scan `rglob` | Registry `_TERMINAL_OPS` e `_BROWSER_OPS`; sostituire `rglob("*.py")` con `os.walk` con pruning in-place. |
| [core/harness/policy.py:35](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/harness/policy.py#L35) (`evaluate`) & [core/harness/capabilities.py:57](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/harness/capabilities.py#L57) | `208` (`166`) | `~75` (`69`) | Doppia gestione `Capability` (nuovo) + `ToolCapabilities` (legacy) dentro la stessa `evaluate()` | Estrarre `_resolve_capability()` e `_resolve_legacy_capabilities()`, e pre-compilare i `denylist_patterns` in `__init__` (oggi ricompilati `re.search` a ogni chiamata!). |
| [actions/computer_settings.py:850](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/computer_settings.py#L850) & [actions/game_updater.py:1007](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/game_updater.py#L1007) | `981` & `1.129` | `207` & `271` | File monolitici cross-platform (Windows/Mac/Linux nello stesso file) + mapping `ACTION_MAP` / `_KNOWN_APPIDS` inline | Spostare le tabelle statiche in JSON/config o sott moduli OS; mantenere la separazione action wrapper vs logic. |
| [core/proactive_engine.py:141,231](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/proactive_engine.py#L141) (`_hardware_candidates`, `tick`) | `354` (`89` / `83`) | `~120` (`58` / `45`) | Accoppiamento diretto a `load_user_profile()` I/O su ogni tick; molte condizioni annidate | Iniettare `profile_reader` cachato e convertire le soglie hardware (`cpu`, `ram`, `disk`, `temp`) in una tabella dichiarativa di regole. |

---

## 6. Target Misurabili di Ottimizzazione

| Obiettivo | Baseline Attuale (Misurata / Osservata) | Target Proposto | Come Misurare (Post-Intervento) |
|---|---|---|---|
| **Cold import `main` (`modules` & `ms`)** | `508.5 ms` / `527` moduli | `<= 280 ms` / `<= 320` moduli (`-45%`) | `python -X importtime -c "import main"` |
| **Action discovery (`discover_actions`)** | `315.4 ms` totali (`8` fallback eager) | `<= 160 ms` (`0` fallback eager non giustificati) | Script benchmark offline `discover_actions` |
| **Loop telemetria hardware attivi** | `4` implementazioni / `3` thread periodici (`1.0s`, `1.5s`, `5.0s`) | `1` produttore (`SystemPulse`) + `0` poll se `0` client SSE | Ispezione `threading.enumerate()` + profilo CPU idle |
| **Dimensione repository (escluso `.venv`/prompt lib)** | `gods-eye-view-main` `573.8 MB` + `jarvis-hud-react` `101.9 MB` | `-102.0 MB` immediati (`-6.554` file) rimuovendo `jarvis-hud-react/` | Conteggio file & size script offline |
| **Complessità max singola funzione** | `107` branch (`gev_plugin.py:824`), `100` (`safe_calculator.py:49`) | `<= 25` branch nelle funzioni di orchestrazione/UI | Scansione AST `00_TELEMETRIA_GROUND_TRUTH.md` |
| **Latenza I/O loop dashboard `/api/files`** | Sincrono su event loop (`iterdir` + `2*stat` per file) | Non bloccante (`asyncio.to_thread`) `< 5 ms` p95 event-loop block | Test carico `uvicorn` + `asyncio` slow-callback detector |
| **Qualità statica Ruff** | `824` errori (`143` `F401`, `10` `F841`) | `0` `F401`, `0` `F841`, `< 100` errori totali | `python -m ruff check --statistics .` |

---

## 7. Checklist Operativa Tracciabile (`Optimization` + `Perf Tuning` + `Refactoring`)

### Optimization & Performance (`TASK-OPT-*`)
- [ ] **TASK-OPT-1.1**: Eliminare l'avvio a import-time di `HardwareMetricsService` in [ui.py:138](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L138) e unificare `HudBridge._stats_loop` + `actions/system_monitor.py` su `SystemPulse` / `core/hw_metrics.py`.
- [ ] **TASK-OPT-1.2**: In [core/hud_bridge.py:447-492](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L447-L492), saltare campionamento `symbiosis_provider()` e serializzazione JSON quando `len(self._clients) == 0`; cachare `jarvis_hud.html` su `mtime`.
- [ ] **TASK-OPT-1.3**: In [core/hw_metrics.py:154-186](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hw_metrics.py#L154-L186), memoizzare l'assenza di `psutil.sensors_temperatures` / `wmi` su Windows per azzerare i tentativi COM falliti ogni `1.5s`.
- [ ] **TASK-OPT-2.1**: Rendere lazy gli import pesanti di `main.py` (`core.stt`, `core.hud_bridge`, `core.proactive_engine`, `ui` differito finché `--check-startup` / CLI headless non escono).
- [ ] **TASK-OPT-2.2**: Eliminare gli 8 fallback eager in `actions/` (`app_launcher.py:635`, `ui_layout.py:87-89`, 6 file `idea_*.py`) e saltare `find_spec` per `sys.stdlib_module_names` in `core/action_loader.py:320`.
- [ ] **TASK-OPT-2.3**: Rimuovere `MockChatbot` + `ChatOrchestrator` eager da [main.py:1386-1388](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L1386-L1388).
- [ ] **TASK-OPT-3.1**: Spostare `iterdir`/`stat`/`exists` in `asyncio.to_thread` in [dashboard/server.py:910,958-972](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L958-L972).
- [ ] **TASK-OPT-3.2**: Riusare un `httpx.Client` con connection pool in [core/brain_router.py:97](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/brain_router.py#L97); aggiungere cache `mtime_ns` a `load_memory()`/`load_user_profile()` ([memory/memory_manager.py:28,112](file:///C:/Users/PC/Downloads/jarvis-vii-app/memory/memory_manager.py#L112)) e a `LocalRAG._read_allowlist()` ([core/local_rag.py:216](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/local_rag.py#L216)).
- [ ] **TASK-OPT-3.3**: Sostituire `rglob("*.py")` con `os.walk` con pruning in-place in [core/computer_loop.py:560,641](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/computer_loop.py#L560) e consolidare i 16+ thread one-shot su un `ThreadPoolExecutor` limitato.

### Dead Code & Refactoring (`TASK-DEAD-*` / `TASK-REF-*`)
- [ ] **TASK-DEAD-1.1**: Fixare il bug `DEAD_FLOW` a [ui.py:1682](file:///C:/Users/PC/Downloads/jarvis-vii-app/ui.py#L1682) (`self.restoreGeometry(data["geometry"])` irraggiungibile).
- [ ] **TASK-DEAD-1.2**: Eseguire Batch 1 di cleanup (`jarvis-hud-react/`, `actions/proactive.py`, `core/installer.py`, `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html`, file debris root, `ruff --fix` per `F401`/`F841`).
- [ ] **TASK-DEAD-2.1**: Decidere il destino di `core/gev_layers.py` (cablaggio in `ui.py`) e `core/viseme.py` (archiviazione o integrazione in `core/avatar.py`).
- [ ] **TASK-REF-1.1**: Estrarre `runtime/local_chat_loop.py` da `main.py:3557` (`_handle_local_text`) e `ui_components/gev_bridge_controller.py` da `ui.py:2670` (`_on_gev_send`).
- [ ] **TASK-REF-1.2**: Scomporre `plugins/gev_plugin.py:824` (`run`), `dashboard/server.py:616` (`_build_app`) e `core/oauth_flow.py:263` (`begin_loopback_oauth`) in handler/step singoli sotto i 25 branch.
- [ ] **TASK-REF-1.3**: Pre-compilare i `denylist_patterns` in `ApprovalPolicy.__init__` ([core/harness/policy.py:26](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/harness/policy.py#L26)).

---

## 8. `DA VALIDARE LIVE` (Limiti di Verifica Statica / Offline)

I seguenti comportamenti non possono essere misurati né validati senza hardware reale, sessione desktop Qt attiva, microfono/speaker, GPU NVIDIA reale, Ollama locale o API Gemini/n8n esterne:

1. **Consumo CPU/RAM reale a regime con Qt + QWebEngine + GEV attivi**: la sovrapposizione dei thread (`HardwareMetricsService`, `HudBridge._stats_loop`, `SystemPulse`, `HudCanvas._step` 60 Hz, Chromium/WebEngine di `gods-eye-view-main`) richiede profiling con `py-spy` / `cProfile` durante una sessione live di 5-10 minuti (`DA VALIDARE LIVE`).
2. **Tempo di avvio end-to-end fino al primo frame GUI (`--startup-smoke`)**: il valore misurato (`508.5 ms`) copre il solo `import main`; il costo di inizializzazione `QApplication`, caricamento `QWebEngineView` (`jarvis_hud.html` + `assets/viewer3d`) e avvio Vite GEV (`127.0.0.1:4173`) va misurato in esecuzione GUI reale (`DA VALIDARE LIVE`).
3. **TTFT e throughput Ollama locale vs Gemini Live**: [benchmarks/bench_ttft_live.py](file:///C:/Users/PC/Downloads/jarvis-vii-app/benchmarks/bench_ttft_live.py) richiede un demone Ollama attivo su `127.0.0.1:11434` con GPU reale; i benchmark offline in `bench_core.py` misurano solo mock sintetici (`DA VALIDARE LIVE`).
4. **Comportamento WMI / `nvml.dll` su hardware target**: la frequenza e latenza effettiva delle chiamate `MSAcpi_ThermalZoneTemperature()` e `nvmlDeviceGetUtilizationRates` dipendono dai driver NVIDIA/ACPI della macchina ospite (`DA VALIDARE LIVE`).
5. **Failure preesistente `test_a01_hud_bridge_enforces_ephemeral_token`**: in `00_TELEMETRIA_GROUND_TRUTH.md:382-413` `pytest` riporta `WinError 10053` su loopback HTTP; va verificato se è legato a socket timing/antivirus Windows o regressione reale (`DA VALIDARE LIVE`).
6. **Latenza audio full-duplex, `WakeWordDetector` e `n8n_outbox` polling**: non testabili senza microfono fisico e istanza n8n reale (`DA VALIDARE LIVE`).

---

## 9. Raccomandazioni Prioritarie per il Master Report

1. **[Quick Win — Impatto Disco & Pulizia immediata]** Rimuovere `jarvis-hud-react/` (**101.91 MB, 6.554 file** senza sorgenti `src/`), `actions/proactive.py`, `core/installer.py`, i 4 file debris nella root e applicare `ruff check --select F401,F841 --fix` (`153` simboli morti). Costo minimo, rischio quasi nullo, risparmio immediato >100 MB.
2. **[Quick Win — Fix Bug & CPU Idle]** Correggere il codice morto a `ui.py:1682` (ripristino geometria finestra), disabilitare l'avvio a import-time di `HardwareMetricsService` (`ui.py:138`), memoizzare i fallimenti `wmi`/`sensors_temperatures` e saltare il polling/serializzazione in `HudBridge._stats_loop` quando non ci sono client SSE connessi.
3. **[Alta Priorità Performance — Unificazione Telemetria & Async I/O]** Consolidare i 4 lettori/loop hardware (`hw_metrics`, `hud_bridge`, `system_pulse`, `actions/system_monitor`) in un unico produttore `SystemPulse`; spostare `iterdir`/`stat` di `dashboard/server.py` su `asyncio.to_thread`; sostituire `rglob` in `core/computer_loop.py` con `os.walk` potato.
4. **[Media-Alta Priorità Boot — Completamento Lazy Loading]** Eliminare gli 8 fallback eager in `core/action_loader.py` (`app_launcher.py`, `ui_layout.py`, `idea_*.py`), rimuovere `MockChatbot` + `MemoryStore()` da `JarvisLive.__init__` e rendere lazy `core.stt` / `core.hud_bridge` / `core.browser_automation` al boot.
5. **[Architettura & Manutenibilità — Scomposizione God Files]** Avviare una Fase 6 incrementale per estrarre da `main.py` (`5.529` LOC) il loop chat locale (`_handle_local_text`) e da `ui.py` (`5.028` LOC) il controller GEV (`_on_gev_send`), e convertire `plugins/gev_plugin.py:run` (`107` branch) a tabella di dispatch dichiarativa.
