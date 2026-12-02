# 06 — Implementatore, Post-Implementation Audit & Remediation Plan (`JARVIS VII`)

- **Data**: `2026-12-02`
- **Repository**: `C:\Users\PC\Downloads\jarvis-vii-app` (HEAD `1de9761`, branch `main`)
- **Ruolo**: Agente Specialista **Implementatore & Post-Audit** (`track_06`)
- **Modalità**: Analisi in sola lettura sul codice di produzione (nessuna modifica a sorgenti, branch, commit o segreti; nessuna esecuzione live di `diagnostics.py`)
- **Prompt applicati da `my-prompt-library/prompts.csv`**:
  - Row `728` — `Comprehensive Repository Audit & Remediation Prompt`
  - Row `1419` — `Post-Implementation Audit Agent Role`
  - Row `2273` — `Implementation Workflow`
  - Row `1993` — `Multi-Agent Coding Workflow & Implementation Prompt Generator`

---

## 1. Executive Summary

Il ciclo di evoluzione recente di **JARVIS VII** — **Phase 3** (`64d652d`, modularizzazione `runtime/` e `ui_components/`, lazy AST discovery, boundary aciclici, CI gate), **Phase 4** (`367f3dc`, `db453c5`, `029c09a`, hardening sicurezza/stabilità/SQLite/store atomici) e **Phase 5** (`f94a69d`, `2bcce99`, `f4877ec`, `7501a4c`, `1de9761`, potenziamento delle 6 meccaniche core) — ha trasformato in modo sostanziale l'affidabilità strutturale del repository.

La verifica incrociata sui sorgenti reali e sulle suite automatiche (`pytest` su `tests/test_phase4_remediation.py`, `tests/test_phase5_mechanics.py`, `tests/test_architecture_boundaries.py`, `tests/test_audit_remediation.py`: **46 passed** in esecuzione mirata, a fronte di **1 failure intermittente** nella suite completa in [`00_TELEMETRIA_GROUND_TRUTH.md`](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md#L381-L427)) mostra però **regressioni attive su confini di subprocess/sandbox**, **1 bug race-condition HTTP su Windows** e **gap residui di hardening e governance CI**.

### Conteggio Finding Verificati

| Severità | Conteggio | Sintesi Impatto |
|---|---:|---|
| **P0 (Bloccanti / Regressioni Runtime)** | **3** | Race HTTP `WinError 10053` su `HudBridge` (`IMPL-101`); `DockerSandbox` e `dev_agent` bloccati dai subprocess guard (`IMPL-102`); plugin `gemini_chat` rotto nel sandbox di default (`IMPL-103`) |
| **P1 (Sicurezza / Affidabilità / Gate CI)** | **5** | `browser_control` subprocess non trusted + screenshot path non validato (`IMPL-104`); gap `health_check()` `streamable-http` e header retry stale (`IMPL-105`); scrittura non atomica `api_keys.json` & validazione `max_width` (`IMPL-106`); timeout mancanti in `web_search` (`IMPL-107`); debito Ruff/Mypy non bloccante in CI (`IMPL-108`) |
| **P2 (Debito Tecnico / Completezza)** | **4** | `LLMEngine.embed` `NotImplementedError` (`IMPL-109`); igiene shutdown `MemoryStore` (`IMPL-110`); documentazione obsoleta (`LIMITI.md`) & triage moduli orfani (`IMPL-111`); bypass `LLMEngine` con model ID hardcoded (`IMPL-112`) |
| **P3 (Advisory / Miglioramenti Minori)** | **2** | Single-probe rigoroso in `CircuitBreaker` `half_open` (`core/mcp_transport.py:45-46`); pulizia cosmetica Ruff (`I001`, `F401`, `SIM105`) |

> **Verdetto Post-Implementation Audit (Go / No-Go per Release)**: **CONDITIONAL GO (NO-GO per release non presidiata finché non si chiudono `IMPL-101`, `IMPL-102`, `IMPL-103`)**. Le fondamenta Phase 3–5 sono solide in test unitari isolati, ma tre regressioni P0 colpiscono componenti core in runtime reale (`HudBridge`, `CoderAgent`/`dev_agent` con `install_subprocess_guards()` attivo in `main.py:5382`, plugin `gemini_chat`).

---

## 2. Post-Implementation Audit di Phase 3–5 (`64d652d` .. `1de9761`)

### 2.1 Mappa Commit Auditati e Verifica Evidenze

| Fase / Commit | Scope Dichiarato | Verifica su Sorgente & Test | Stato Audit |
|---|---|---|---|
| **Phase 3** (`64d652d`) | Estrazione `runtime/`, `ui_components/`, `core/hw_metrics.py`, AST lazy `core/action_loader.py`, `docs/MODULE_TRIAGE.md`, gate CI | `tests/test_architecture_boundaries.py` PASS (nessun ciclo tra `core`, `actions`, `memory`, `plugins`, `providers`; `providers/` non importa `ui`); `core/action_loader.py` carica lazy i handler | **CONSOLIDATA** (gap: `mypy` assente in `.venv`/CI; `ruff` completo non attivo in CI) |
| **Phase 4 Batch 1** (`367f3dc`) | `PluginSandbox` con scrub env + Win32 Job Object, flatten `ExceptionGroup`, scheduler persistente tra reconnect, chiusura handle SQLite (`core/sqlite_utils.py`) | `tests/test_phase4_remediation.py:33-337` PASS (`calculator`, `quick_notes`, `automation_shortcuts`, `pomodoro_timer`, `LocalRAG` + `HeartbeatService` handle count stabile su 125 iterazioni) | **PARZIALE (1 P0)**: `plugins/gemini_chat.py` rotto con `sandboxed=True` di default (`IMPL-103`) |
| **Phase 4 Batch 2** (`db453c5`) | Hardening RCE/path/guardrail (`open_app`, `file_controller`, `dev_agent`, `guardrails`, `terminal_guard`, `tool_server`, `ws_server`, `dashboard`) | `tests/test_phase4_remediation.py:345-601` PASS; `core/guardrails.py:164-270` applicato a `main.py:5382` | **PARZIALE (2 P0/P1)**: mancato `trusted_internal_subprocess()` in `core/coder_agent.py:169-247`, `actions/dev_agent.py:54-695`, `actions/browser_control.py:427,1317` (`IMPL-102`, `IMPL-104`) |
| **Phase 4 Batch 3** (`029c09a`) | Store atomici (`SecretStore`, `api_keys`, `memory_manager`), cache LRU/throttle limitate in `dashboard/server.py`, `HudBridge` bounds, igiene repo | `tests/test_phase4_remediation.py:608-780` PASS; `core/secret_store.py:79-97` e `memory/memory_manager.py:181-204` atomici | **PARZIALE (1 P0, 1 P1)**: `HudBridge.do_POST` (`core/hud_bridge.py:238`) chiude senza drain body causando `WinError 10053` (`IMPL-101`); `actions/screen_processor.py:89` scrive ancora `api_keys.json` non atomicamente (`IMPL-106`) |
| **Phase 5 Batch 1** (`f94a69d`) | `capture_screen_context()` con cache hash, Chrome semantic locators (`click_structured`, `scroll_structured`, `fill_form_structured`, `extract_dom`), `computer_loop` metadata | `tests/test_phase5_mechanics.py:17-260` PASS con fake Playwright/capture | **PARZIALE (2 P1, DA VALIDARE LIVE)**: `browser_control.screenshot()` senza `resolve_safe_path` (`IMPL-104`); `max_width <= 0` non validato in `capture_screen_context` (`IMPL-106`) |
| **Phase 5 Batch 2** (`2bcce99`) | Loop Python `verify_and_fix_python_project()`, `summarize_traceback()`, `terminal_exec` strutturato (`duration_ms`, `cwd`, `truncated`, `policy_decision`) | `tests/test_phase5_mechanics.py` (Batch 2) PASS con mock | **PARZIALE (1 P0)**: `dev_agent._ensure_project_venv`, `_install_dependencies`, `_try_auto_install`, `_docker_sandbox_available` senza `trusted_internal_subprocess()` (`IMPL-102`) |
| **Phase 5 Batch 3** (`f4877ec`) | `canonicalize_url()`, `normalize_search_results()`, `format_verifiable_sources()`, `search_web_structured()` | `tests/test_phase5_mechanics.py:350-369` PASS con stub DDG | **PARZIALE (1 P1)**: `_research()`, `_price()`, `_compare()` senza `_run_bounded` timeout (`IMPL-107`) |
| **Phase 5 Batch 4** (`7501a4c`, `1de9761`) | `CircuitBreaker` + retry `HttpMcpInvoker`, `ConnectorRegistry.health_check()`, `tool_server /health`, gate `destructive` su `McpServer`, DPAPI OAuth client secret | `tests/test_phase5_mechanics.py:376-553` PASS | **PARZIALE (1 P1)**: `health_check()` ignora `inv is None` su `streamable-http` (`IMPL-105`); `_post()` riusa `headers` fuori dal loop retry (`IMPL-105`) |

### 2.2 Analisi delle Root Cause Critiche Verificate

```mermaid
flowchart TD
    A["main.py:5382 install_subprocess_guards()"] --> B["core/guardrails.py:validate_command()"]
    B -->|"internal=False (default)"| C{"Eseguibile in _ALLOWED_USER_EXECUTABLES?"}
    C -->|"docker (core/coder_agent.py:169)"| D["FAIL: PermissionError Docker restricted"]
    C -->|"python.exe (actions/dev_agent.py:54,300,314,695)"| E["FAIL: python.exe non in user allowlist"]
    C -->|"chrome.exe / magnify.exe (actions/browser_control.py:427,1317)"| F["FAIL: solo in _INTERNAL_EXECUTABLES"]
    D --> G["Bypassa except SandboxUnavailable -> Crash CoderAgent.solve()"]
    B -->|"with trusted_internal_subprocess()"| H["PASS: internal=True ammesso"]
```

1. **Failure `test_a01_hud_bridge_enforces_ephemeral_token` (`00_TELEMETRIA_GROUND_TRUTH.md:381-413`)**:
   - In `tests/test_audit_remediation.py:193-206`, il primo ciclo `GET /api/tasks` riceve regolarmente `403`, mentre il secondo ciclo `POST /api/chat` con body `b'{"text":"hi"}'` solleva `ConnectionAbortedError: [WinError 10053]` in `http.client.py:292` (riuscito `46 passed` in run isolato, fallito sotto carico in full suite).
   - **Causa**: [`core/hud_bridge.py:236-239`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L236-L239) esegue `return self.send_error(403)` **prima** di leggere i `Content-Length` byte da `self.rfile`. Su Windows Winsock, la chiusura immediata del socket lato server con byte non drenati nel buffer TCP di ricezione provoca un reset `WSAECONNABORTED` (`10053`) prima che il client completi la lettura della risposta HTTP. Lo stesso pattern è presente in [`core/tool_server.py:114-127`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/tool_server.py#L114-L127).
2. **Sovra-blocco Subprocess Guards su `CoderAgent`, `dev_agent`, `browser_control`**:
   - [`main.py:5382`](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L5382) installa globalmente `guarded_run` e `guarded_popen`.
   - [`core/coder_agent.py:169-248`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/coder_agent.py#L169-L248) (`DockerSandbox.run`) invoca `docker create/start/rm` **senza** `trusted_internal_subprocess()`. Quindi `validate_command` (`core/guardrails.py:184-187`) solleva `PermissionError`, che **non** è catturato da `except SandboxUnavailable:` a `core/coder_agent.py:328` (impedendo anche il fallback a `LocalMathSandbox`).
   - [`actions/dev_agent.py:54, 300, 314, 358, 695`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/dev_agent.py#L54) esegue `python -m venv`, `pip show/install`, `docker image inspect` senza `trusted_internal_subprocess()`, e `docker image inspect` non è neppure autorizzato da `_sandbox_docker_command()` (`core/guardrails.py:96-119`).
3. **Plugin `gemini_chat` rotto dal default `sandboxed=True`**:
   - [`core/plugin_loader.py:380`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/plugin_loader.py#L380) imposta `sandboxed=True` di default.
   - [`core/_plugin_sandbox_worker.py:42`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/_plugin_sandbox_worker.py#L42) invoca `run(parameters)` senza `player` (non serializzabile cross-processo).
   - [`plugins/gemini_chat.py:3-27`](file:///C:/Users/PC/Downloads/jarvis-vii-app/plugins/gemini_chat.py#L3-L27) non dichiara `"sandboxed": False`, quindi fallisce sempre con `RuntimeError("The JARVIS UI cannot open the Gemini chat window.")`.
4. **Falsi Positivi AST da Escludere dalle Azioni Correttive**:
   - `ui.py:1604` segnalato in `00_TELEMETRIA_GROUND_TRUTH.md:168` come `eval_exec` è `self._layout_menu().exec(...)` (metodo PyQt6 `QMenu.exec`, non `builtins.exec`).
   - `core/safe_calculator.py` segnalato come orfano in `00_TELEMETRIA_GROUND_TRUTH.md:261` è in realtà il worker invocato via subprocess da [`core/coder_agent.py:272`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/coder_agent.py#L272).
   - `core/sqlite_utils.py:25` segnalato come `sqlite_connect_no_with` (`00_TELEMETRIA_GROUND_TRUTH.md:174`) è il context manager deterministico stesso che esegue `with connection: yield connection` e `finally: connection.close()`.

### 2.3 Checklist Tracciabile Post-Implementation Audit (`TODO_post-impl-audit`)

> Nota di conformità al prompt `1419` e alle regole di sessione: la checklist operativa è inclusa qui in forma spuntabile LLM-ready senza creare file extra fuori dal percorso target.

- [x] **TASK-1.1** Inventario completo dei commit Phase 3–5 (`64d652d..1de9761`) e mappatura sui moduli `core/`, `actions/`, `runtime/`, `server/`, `dashboard/`, `plugins/`.
- [x] **TASK-1.2** Verifica esecuzione test mirati (`test_phase4_remediation.py`, `test_phase5_mechanics.py`, `test_architecture_boundaries.py`, `test_audit_remediation.py` → `46 passed` in run isolato; failure intermittente confermato in `00_TELEMETRIA_GROUND_TRUTH.md:381-413`).
- [x] **TASK-1.3** Verifica confini sicurezza (`guardrails.py`, `terminal_guard.py`, `secret_store.py`, `tool_server.py`, `ws_server.py`, `dashboard/server.py`, `plugin_sandbox.py`).
- [ ] **TASK-2.1** (`IMPL-101`) Drenare il body POST in `HudBridge.do_POST` e `tool_server.do_POST` prima di rispondere con `4xx` + proteggere `_task_snapshot` con `_lock`.
- [ ] **TASK-2.2** (`IMPL-102`) Ripristinare `trusted_internal_subprocess()` in `DockerSandbox.run` e `actions/dev_agent.py`, e consentire `docker image inspect` sola lettura in `_sandbox_docker_command()`.
- [ ] **TASK-2.3** (`IMPL-103`) Aggiungere `"sandboxed": False` (o routing UI dichiarativo) a `plugins/gemini_chat.py` e test di regressione per tutti i plugin in `plugins/`.
- [ ] **TASK-2.4** (`IMPL-104`) Aggiungere `trusted_internal_subprocess()` a `browser_control` (`_open_native`, `_control_windows_magnifier`) e `resolve_safe_path()` in `_BrowserSession.screenshot()`.
- [ ] **TASK-2.5** (`IMPL-105`) Correggere `ConnectorRegistry.health_check()` per `streamable-http` senza invoker e ricalcolare `self._headers()` dentro il retry loop di `HttpMcpInvoker._post()`.
- [ ] **TASK-2.6** (`IMPL-106`) Rendere atomica `_save_config_key()` in `actions/screen_processor.py`, validare `max_width >= 1` in `capture_screen_context()` e aggiornare il messaggio DPAPI in `_get_api_key()`.
- [ ] **TASK-2.7** (`IMPL-107`) Applicare `_run_bounded()` con timeout anche a `_research()`, `_price()`, `_compare()` in `actions/web_search.py`.
- [ ] **TASK-2.8** (`IMPL-108`) Allineare i gate Ruff + Mypy tra `pyproject.toml` e `.github/workflows/quality-tests.yml` (incluso fix `B008` in `dashboard/server.py:902` e `B023` nei test).
- [ ] **TASK-3.1** (`IMPL-109`..`IMPL-112`) Chiudere debito tecnico su `LLMEngine.embed`, shutdown `MemoryStore`, aggiornamento `LIMITI.md` / `docs/MODULE_TRIAGE.md` e centralizzazione model ID.

---

## 3. Backlog Eseguibile di Remediation (`IMPL-101` .. `IMPL-112`)

### `IMPL-101` [P0] — Fix Race Winsock `WinError 10053` e Thread-Safety su `HudBridge` e `tool_server`

- **Titolo e obiettivo**: Eliminare la race condition `ConnectionAbortedError: [WinError 10053]` nei server HTTP loopback (`HudBridge` e `tool_server`) quando richieste `POST` con payload ricevono errori `401`/`403`/`404` prima del drain del body, e proteggere con lock le strutture condivise di `HudBridge`.
- **File e simboli coinvolti**:
  - [`core/hud_bridge.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/hud_bridge.py#L174-L265): `Handler.do_GET`, `Handler.do_POST`, `HudBridge.set_plugins` (`L289`), `HudBridge.set_task_snapshot` (`L334`), `HudBridge._stats_loop` (`L483`)
  - [`core/tool_server.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/tool_server.py#L114-L147): `_Handler.do_POST`
  - [`tests/test_audit_remediation.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_audit_remediation.py#L177-L221): `test_a01_hud_bridge_enforces_ephemeral_token`
- **Specifica tecnica delle modifiche**:
  1. Introdurre un helper `_drain_request_body(handler, max_drain=65536)` in entrambi i handler: quando `do_POST` deve rigettare con `401`/`403`/`404` prima del parsing JSON, leggere fino a `min(Content-Length, max_drain)` byte da `self.rfile` (se `Content-Length` valido e `0 < n <= max_drain`) oppure impostare `self.close_connection = True` dopo l'invio dell'errore con header `Connection: close` così `http.client` non riceve un RST Winsock a buffer non vuoto.
  2. In `HudBridge`, leggere/scrivere `self._task_snapshot`, `self._plugins`, `self._runtime`, `self._stats` sotto `with self._lock:` (sia in `set_task_snapshot`, `set_plugins`, `set_runtime`, `_stats_loop`, sia in `Handler.do_GET` e `Handler._sse` copiando uno snapshot prima della serializzazione JSON).
- **Test automatici da aggiungere/eseguire**:
  - Stress test in `tests/test_phase4_remediation.py`: 50 chiamate `POST` consecutive non autenticate con payload `{"text": "x" * 2048}` su `HudBridge` e `tool_server` verificando `HTTPError` `403`/`401` deterministico (zero `ConnectionAbortedError`).
  - Riesecuzione: `pytest -q tests/test_audit_remediation.py tests/test_phase4_remediation.py`.
- **Criteri di accettazione**:
  - `test_a01_hud_bridge_enforces_ephemeral_token` supera 50/50 run consecutivi e l'intera suite `pytest -q -m "not live" --ignore=tests/test_viewer3d.py` termina con exit code `0`.
  - Nessuna `RuntimeError: dictionary changed size during iteration` sotto aggiornamento concorrente di `_task_snapshot`.
- **Piano di rollback**: Revert del commit dedicato sul branch `fix/impl-101-hud-http-drain`; nessuna modifica a schema o config persistenti.

---

### `IMPL-102` [P0] — Ripristino `trusted_internal_subprocess()` in `DockerSandbox` e `dev_agent`

- **Titolo e obiettivo**: Consentire il funzionamento reale di `DockerSandbox.run()` e della pipeline di build/verifica `dev_agent` quando `install_subprocess_guards()` (`main.py:5382`) è attivo, senza indebolire i guardrail per i chiamanti non trusted.
- **File e simboli coinvolti**:
  - [`core/coder_agent.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/coder_agent.py#L154-L256): `DockerSandbox.run`
  - [`core/guardrails.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/guardrails.py#L96-L120): `_sandbox_docker_command`
  - [`actions/dev_agent.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/dev_agent.py#L45-L60): `_ensure_project_venv`, `_install_dependencies` (`L282-L326`), `_open_vscode` (`L328-L351`), `_docker_sandbox_available` (`L353-L364`), `_try_auto_install` (`L678-L703`)
- **Specifica tecnica delle modifiche**:
  1. In `core/guardrails.py:_sandbox_docker_command()`, consentire esplicitamente la sola forma read-only `["docker", "image", "inspect", <valid_image_ref>]` (con regex `[a-z0-9][a-z0-9._/:@-]*`) quando `internal=True`.
  2. In `core/coder_agent.py:DockerSandbox.run()`, avvolgere `subprocess.run(create, ...)` (`L169`), `subprocess.run(["docker", "rm", ...])` (`L173`, `L247`) e `subprocess.Popen(["docker", "start", ...])` (`L183`) in `with trusted_internal_subprocess():`.
  3. In `actions/dev_agent.py`, avvolgere con `with trusted_internal_subprocess():` le chiamate interne a `venv` / `pip` in `_ensure_project_venv`, `_install_dependencies`, `_try_auto_install` (dopo verifica `confirm_install=True`), `_docker_sandbox_available`, e gestire `"code.cmd"` in `_INTERNAL_EXECUTABLES` o tramite `trusted_internal_subprocess()` in `_open_vscode()` validando che `cmd` termini con `code` o `code.cmd`.
- **Test automatici da aggiungere/eseguire**:
  - In `tests/test_phase4_remediation.py` e `tests/test_phase5_mechanics.py`: installare realmente `install_subprocess_guards()` (con restore in `finally` / fixture) e testare: (a) `CoderAgent.solve()` con `DockerSandbox` quando Docker manca → `PermissionError` NON scatta e avviene il fallback pulito su `LocalMathSandbox`; (b) `dev_agent._ensure_project_venv` e `_docker_sandbox_available` con guardie attive non vengono bloccati da `validate_command`; (c) chiamate utente dirette `validate_command(["docker", "run", ...])` restano bloccate.
- **Criteri di accettazione**:
  - `CoderAgent.solve()` e `dev_agent.verify_and_fix_python_project()` funzionano end-to-end con `install_subprocess_guards()` attivo.
  - Tutti i test `test_guardrails.py` e `test_phase4_remediation.py` restano verdi.
- **Piano di rollback**: Revert del commit su branch `fix/impl-102-trusted-subprocess`; le regole di `validate_command` per chiamanti non-internal restano intatte.

---

### `IMPL-103` [P0] — Riparazione `plugins/gemini_chat.py` e Audit Integrità `sandboxed` sui Plugin

- **Titolo e obiettivo**: Risolvere il crash deterministico del plugin `gemini_chat` sotto la sandbox di default (`sandboxed=True`) e verificare tutti i plugin in `plugins/` per evitare altri failure silenti legati a `player=None`.
- **File e simboli coinvolti**:
  - [`plugins/gemini_chat.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/plugins/gemini_chat.py#L3-L27): `PLUGIN`, `run`
  - [`core/plugin_loader.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/plugin_loader.py#L166-L202): `PluginRegistry.run`, `_validate_ast` (`L332-L382`)
  - [`core/_plugin_sandbox_worker.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/_plugin_sandbox_worker.py#L33-L48): `main`
- **Specifica tecnica delle modifiche**:
  1. In `plugins/gemini_chat.py`, aggiungere `"sandboxed": False` nel dizionario `PLUGIN` (coerentemente con `plugins/gev_plugin.py:70`, perché `gemini_chat` apre una finestra Qt tramite `player.show_gemini_chat()` e non può operare senza riferimento `player` in-process).
  2. Aggiungere in `tests/test_phase4_remediation.py` un test di scoperta/contratto su tutti i file `plugins/*.py`: ogni plugin che accetta `player` e solleva errore se `player is None` deve dichiarare esplicitamente `"sandboxed": False` oppure degradare in modo controllato quando `player is None` (come già fanno `calculator.py`, `quick_notes.py`, `pomodoro_timer.py` che controllano `if player: player.write_log(...)`).
- **Test automatici da aggiungere/eseguire**:
  - Test di regressione in `tests/test_phase4_remediation.py`: invocare `registry.run("gemini_chat", {"action": "open"}, player=fake_player)` verificando che `fake_player.show_gemini_chat()` venga chiamato e il risultato sia `"Opened the separate Gemini chat window."`.
  - Test parametrizzato che verifica che tutti i plugin `sandboxed=True` in `plugins/` siano importabili e invocabili da `_plugin_sandbox_worker.py` senza errori di contratto `player=None`.
- **Criteri di accettazione**:
  - `gemini_chat` apre la finestra chat con `discover_plugins()` di default senza modifiche a `config/`.
  - Nessun plugin `sandboxed=True` fallisce per `player is None` sul percorso nominale.
- **Piano di rollback**: Rimozione di `"sandboxed": False` in `plugins/gemini_chat.py` (o rollback commit su `fix/impl-103-plugin-sandbox-audit`).

---

### `IMPL-104` [P1] — Hardening `actions/browser_control.py`: Subprocess Guard e Path Validation Screenshot

- **Titolo e obiettivo**: Eliminare i blocchi `PermissionError` nei lanci browser/Magnifier di `browser_control` sotto `install_subprocess_guards()` e chiudere la mancata validazione del path in `_BrowserSession.screenshot()`.
- **File e simboli coinvolti**:
  - [`actions/browser_control.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/browser_control.py#L390-L458): `_open_native`, `_BrowserSession.screenshot` (`L1132-L1139`), `_control_windows_magnifier` (`L1308-L1337`)
  - [`core/guardrails.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/guardrails.py#L49-L54): `_INTERNAL_EXECUTABLES`
- **Specifica tecnica delle modifiche**:
  1. In `core/guardrails.py:_INTERNAL_EXECUTABLES`, aggiungere i binari browser supportati da `browser_control` (`msedge.exe`, `firefox.exe`, `brave.exe`, `opera.exe`, `vivaldi.exe`) e in `actions/browser_control.py:_open_native` (`L427`) e `_control_windows_magnifier` (`L1317`) eseguire `subprocess.Popen` dentro `with trusted_internal_subprocess():` dopo aver verificato che `exe` risolto sia un file esistente e senza metacaratteri.
  2. In `_BrowserSession.screenshot()` (`actions/browser_control.py:1132-1139`), quando `path` è passato dal modello/caller, validarlo con `resolve_safe_path(path, base_dir=..., allow_config_dir=False, allow_plugin_dir=False, allow_policy_file=False)` e imporre estensione `.png`/`.jpg`/`.jpeg` (rifiutando scritture in `config/`, `plugins/`, `.git/` o su eseguibili).
- **Test automatici da aggiungere/eseguire**:
  - In `tests/test_phase5_mechanics.py`: testare che `screenshot("../../config/api_keys.json")` e `screenshot("evil.exe")` siano rifiutati, mentre un path dentro `tmp_path` o Desktop predefinito venga accettato.
  - Test con `install_subprocess_guards()` attivo per `magnifier_on` (mock `Popen`) e `_open_native("https://example.com", "chrome")`.
- **Criteri di accettazione**:
  - Nessun salvataggio screenshot possibile al di fuori delle directory consentite o su file di configurazione/eseguibili.
  - `magnifier_on` e `_open_native` passano la validazione guardrail.
- **Piano di rollback**: Revert del commit sul branch `fix/impl-104-browser-guardrails`.

---

### `IMPL-105` [P1] — Affidabilità `ConnectorRegistry.health_check()` e Header Refresh nei Retry `HttpMcpInvoker`

- **Titolo e obiettivo**: Correggere il falso stato `"ready"` nei connettori `streamable-http` privi di invoker in `ConnectorRegistry.health_check()` e rigenerare gli header ad ogni tentativo di retry in `HttpMcpInvoker._post()`.
- **File e simboli coinvolti**:
  - [`core/connectors.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/connectors.py#L683-L733): `ConnectorRegistry.health_check`
  - [`core/mcp_transport.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/mcp_transport.py#L203-L256): `HttpMcpInvoker._post`
- **Specifica tecnica delle modifiche**:
  1. In `core/connectors.py:724-729`, estendere il ramo `inv is None`: se `d.transport == "streamable-http"` e `not d.endpoint`, segnalare `state="degraded"`, `last_error="missing endpoint"`; se `d.transport == "streamable-http"` e `d.endpoint` è valorizzato ma `inv is None`, segnalare `state="unreachable"`, `last_error="no transport attached"` anziché ricadere nel default `"ready"`.
  2. In `core/mcp_transport.py:209-216`, spostare `headers = self._headers()` **dentro** il ciclo `for attempt in range(...)` in modo che un token OAuth rinnovato o un `Mcp-Session-Id` aggiornato venga applicato ai tentativi successivi.
- **Test automatici da aggiungere/eseguire**:
  - In `tests/test_phase5_mechanics.py`: test con `ConnectorDescriptor(..., transport="streamable-http", auth="none", endpoint="https://example.com/mcp")` senza invoker → `health_check()` deve restituire `state="unreachable"`.
  - Test su `HttpMcpInvoker` con `token_getter` che restituisce `"tok-1"` al primo tentativo (`503`) e `"tok-2"` al retry (`200`), verificando che il secondo `post` riceva `Authorization: Bearer tok-2`.
- **Criteri di accettazione**:
  - Zero falsi `"ready"` su connettori `streamable-http` scollegati.
  - Token rotati applicati correttamente ai retry transienti.
- **Piano di rollback**: Revert del commit sul branch `fix/impl-105-mcp-health-retry`.

---

### `IMPL-106` [P1] — Scrittura Atomica `api_keys.json` e Validazione Input in `screen_processor.py`

- **Titolo e obiettivo**: Eliminare la race condition di scrittura non atomica su `config/api_keys.json` in `actions/screen_processor.py`, validare `max_width >= 1` in `capture_screen_context()` e aggiornare il messaggio di errore obsoleto su `.env`.
- **File e simboli coinvolti**:
  - [`actions/screen_processor.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/screen_processor.py#L89-L117): `_save_config_key`, `_get_api_key`, `capture_screen_context` (`L354-L419`)
  - [`core/api_keys.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/api_keys.py#L18-L35): `_API_KEYS_LOCK`, `_atomic_write_json`
- **Specifica tecnica delle modifiche**:
  1. Sostituire la scrittura diretta `_CONFIG_PATH.write_text(...)` in `actions/screen_processor.py:89-95` riutilizzando `_atomic_write_json` e `_API_KEYS_LOCK` di `core/api_keys.py` (o salvando `camera_index` in `config/ui_layout.json` / file dedicato non condiviso con chiavi API).
  2. In `capture_screen_context()` (`actions/screen_processor.py:362`), aggiungere `if int(max_width) < 1: raise ValueError("max_width must be positive.")` prima della cattura.
  3. Aggiornare il messaggio in `_get_api_key()` (`actions/screen_processor.py:112-116`) citando DPAPI `SecretStore` (`config/secrets.json`) oltre a `GEMINI_API_KEY` / `GOOGLE_API_KEY`.
- **Test automatici da aggiungere/eseguire**:
  - In `tests/test_phase5_mechanics.py`: test `capture_screen_context(max_width=0)` → `ValueError`; test concorrente `_save_config_key` + `save_gemini_key` senza corruzione JSON.
- **Criteri di accettazione**:
  - Nessuna scrittura non atomica su `config/api_keys.json` nel codebase.
  - `capture_screen_context` valida i parametri geometrici come `_resize_vision_image`.
- **Piano di rollback**: Revert del commit su branch `fix/impl-106-screen-atomic-cfg`.

---

### `IMPL-107` [P1] — Timeout Obbligatori su `web_search` in Modalità `research`, `price`, `compare`

- **Titolo e obiettivo**: Prevenire blocchi illimitati del thread chiamante quando `web_search` viene invocato in modalità `research`, `price` o `compare` (percorso predefinito vocale con `structured=False`).
- **File e simboli coinvolti**:
  - [`actions/web_search.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/web_search.py#L523-L634): `_research`, `_price`, `_compare`, `web_search`
- **Specifica tecnica delle modifiche**:
  1. Portare `_research()`, `_price()` e `_compare()` a usare `_run_bounded(..., timeout=timeout_sec, label=...)` sia per `_gemini_search` sia per `_ddg_search` (in `_compare`, eseguire i fetch DDG per item con budget di timeout complessivo o bounded per chiamata), analogamente a `search_web_structured()` (`L448-L471`).
  2. Propagare `timeout_sec` da `web_search()` (`default=6.0`, clamped `[1.0, 30.0]`) e garantire la gestione coerente di `_QuotaCooldown`.
- **Test automatici da aggiungere/eseguire**:
  - In `tests/test_phase5_mechanics.py`: simulare un `_gemini_search` che dorme `2.0s` con `timeout=0.1` in `mode="research"` e `mode="price"` verificando il fallback immediato a DDG entro `< 0.5s`.
- **Criteri di accettazione**:
  - Tutte le modalità di `web_search` rispettano il timeout configurato senza bloccare il dispatcher vocale.
- **Piano di rollback**: Revert del commit su branch `fix/impl-107-web-search-timeouts`.

---

### `IMPL-108` [P1] — Allineamento Gate Ruff & Mypy tra `pyproject.toml` e CI (`.github/workflows/quality-tests.yml`)

- **Titolo e obiettivo**: Colmare il divario tra il profilo `pyproject.toml` (attualmente **824 errori Ruff** e `mypy` non installato in `.venv`/CI) e il gate ristretto eseguito da `.github/workflows/quality-tests.yml:36`.
- **File e simboli coinvolti**:
  - [`pyproject.toml`](file:///C:/Users/PC/Downloads/jarvis-vii-app/pyproject.toml#L106-L139): `[tool.ruff]`, `[tool.mypy]`
  - [`.github/workflows/quality-tests.yml`](file:///C:/Users/PC/Downloads/jarvis-vii-app/.github/workflows/quality-tests.yml#L35-L37): step Ruff
  - [`dashboard/server.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/dashboard/server.py#L902): `upload_file` (`B008` su `FastAPIFile(...)`, risolvibile con `Annotated[UploadFile, FastAPIFile(...)]`)
  - [`tests/test_local_chat_routing.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_local_chat_routing.py#L539) e [`tests/test_viewer3d.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_viewer3d.py#L482): 3 occorrenze `B023` nei test
- **Specifica tecnica delle modifiche**:
  1. Correggere subito i defect reali di bug-risk rilevati da Ruff (`B008` in `dashboard/server.py:902`, `3 B023` nei test, `19 B904` raise-from, `2 SIM115` context manager in test).
  2. Applicare un PR dedicato di cleanup automatico (`ruff check --fix`) per le categorie sicure (`212 I001`, `11 F541`, `42 UP045`, `16 UP017`) e rimuovere gli `F401` unused import residui, poi abilitare in `quality-tests.yml` il set completo `pyproject.toml` su `core/`, `runtime/`, `ui_components/`, `server/`.
  3. Installare `mypy>=1.11` nell'ambiente dev/CI ed eseguire uno step progressivo (`mypy core/sqlite_utils.py core/mcp_transport.py core/connectors.py runtime/`) espandendo i moduli tipizzati senza falsi blocchi.
- **Test automatici da aggiungere/eseguire**:
  - `.venv\Scripts\python.exe -m ruff check --select F821,B023,B008,B904,RUF006,S108,S602 .` (exit code `0` incluso `tests/`).
  - `.venv\Scripts\python.exe -m pytest -q tests/test_phase4_remediation.py tests/test_phase5_mechanics.py`.
- **Criteri di accettazione**:
  - `B008`, `B023`, `B904`, `SIM115` a **0 errori** sull'intero repository (produzione + test).
  - Gate CI esteso verde su `windows-latest`.
- **Piano di rollback**: Revert del commit CI/cleanup o downgrade mirato per file in `[tool.ruff.lint.per-file-ignores]` se emerge incompatibilità FastAPI/PyQt.

---

### `IMPL-109` [P2] — Completamento o Rimozione Sicura di `LLMEngine.embed()` (`TODO ADAPTER-EMBED`)

- **Titolo e obiettivo**: Eliminare i due placeholder `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")` in `core/llm_engine.py`, implementando l'embedding adapter per Gemini/Ollama oppure rendendo esplicito il contratto di capabilities per i ruoli che non supportano embedding.
- **File e simboli coinvolti**:
  - [`core/llm_engine.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/llm_engine.py#L164-L186): `LLMEngine._route`, `LLMEngine.embed` (`L453-L456`)
  - [`config/llm_policy.yaml`](file:///C:/Users/PC/Downloads/jarvis-vii-app/config/llm_policy.yaml) (lettura chiavi policy non segrete)
- **Specifica tecnica delle modifiche**:
  1. Aggiungere opzionalmente `embed(texts, model, ...)` su `GeminiAdapter` / `OllamaAdapter` o, se il ruolo `embed` ha `provider: "none"` in `llm_policy.yaml`, sollevare un'eccezione di dominio tipizzata `LLMConfigError` / `LLMCapabilityError` al posto di `NotImplementedError` e del segnaposto `TODO ADAPTER-EMBED`.
  2. Verificare eventuali chiamanti di `.embed(` nell'intero repository (incluso `core/local_rag.py`).
- **Test automatici da aggiungere/eseguire**:
  - Test unitario su `LLMEngine.embed()` (adapter mockato + errore strutturato quando `provider == "none"`).
- **Criteri di accettazione**:
  - Zero `TODO` / `NotImplementedError` residui in `core/llm_engine.py`.
- **Piano di rollback**: Revert del commit sul branch `feat/impl-109-llm-embed`.

---

### `IMPL-110` [P2] — Chiusura Esplicita `MemoryStore.close()` nello Shutdown Runtime

- **Titolo e obiettivo**: Garantire che le connessioni SQLite pooled per-thread in `core/memory_store.py` vengano chiuse deterministicamente durante lo shutdown di Jarvis, prevenendo lock residui su file `.sqlite3` in Windows.
- **File e simboli coinvolti**:
  - [`core/memory_store.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/memory_store.py#L49-L116): `MemoryStore._connect`, `MemoryStore.close`
  - [`main.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/main.py#L5458-L5475): blocco `finally` di `main()` (`shutdown_runtime()`)
- **Specifica tecnica delle modifiche**:
  1. Verificare tutte le istanze di `MemoryStore` create a runtime (`core/jarvis_runtime.py`, `core/internal_workflow.py`) e registrare la chiamata a `.close()` dentro `shutdown_runtime()`.
  2. Aggiungere test di cleanup che crei e scriva su `MemoryStore` da più thread, chiami `store.close()`, e verifichi che l'unlink immediato del file SQLite su Windows riesca senza `PermissionError`.
- **Test automatici da aggiungere/eseguire**:
  - Test multi-thread in `tests/test_phase4_remediation.py` analogo a `test_sqlite_queries_do_not_leak_handles`.
- **Criteri di accettazione**:
  - `db_path.unlink()` riesce immediatamente dopo `store.close()` su Windows.
- **Piano di rollback**: Revert della registrazione in `shutdown_runtime()`.

---

### `IMPL-111` [P2] — Aggiornamento `LIMITI.md`, `PROGRESS.md` e Triage Moduli Candidati Orfani

- **Titolo e obiettivo**: Allineare la documentazione tecnica (`LIMITI.md`, `docs/MODULE_TRIAGE.md`) allo stato reale del codice verificato ed eliminare/documentare i moduli candidati orfani (`00_TELEMETRIA_GROUND_TRUTH.md:253-262`).
- **File e simboli coinvolti**:
  - [`LIMITI.md`](file:///C:/Users/PC/Downloads/jarvis-vii-app/LIMITI.md#L21-L26): voce obsoleta su `core.viewer3d.save_screenshot` (esiste in [`core/viewer3d.py:49`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/viewer3d.py#L49) ed è testato in `tests/test_viewer3d.py:313-384`)
  - [`docs/MODULE_TRIAGE.md`](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/MODULE_TRIAGE.md#L1-L14): aggiungere inventario per `actions/proactive.py`, `core/gev_layers.py`, `core/installer.py`, `core/viseme.py`, `core/safe_calculator.py` (subprocess worker) e `core/_plugin_sandbox_worker.py` (subprocess worker)
- **Specifica tecnica delle modifiche**:
  1. Correggere `LIMITI.md:23-25` rimuovendo l'affermazione errata che `save_screenshot` non esista, mantenendo solo l'effettivo requisito `needs_local_gpu_stack` dei test QtWebEngine/OpenGL.
  2. Estendere `docs/MODULE_TRIAGE.md` classificando `core/safe_calculator.py` e `core/_plugin_sandbox_worker.py` come entrypoint subprocess attivi, e decidendo (mantenere / integrare / rimuovere) per `actions/proactive.py`, `core/gev_layers.py`, `core/installer.py`, `core/viseme.py`.
- **Test automatici da aggiungere/eseguire**:
  - `pytest -q tests/test_viewer3d.py -k save_screenshot` (non richiede GPU reale, verifica l'unit test di `save_screenshot`).
- **Criteri di accettazione**:
  - Zero contraddizioni tra `LIMITI.md` e codice reale.
  - Ogni modulo in `00_TELEMETRIA_GROUND_TRUTH.md` sez. 7 ha una classificazione esplicita in `MODULE_TRIAGE.md`.
- **Piano di rollback**: Revert del commit documentale.

---

### `IMPL-112` [P2] — Centralizzazione Modelli Vision/Chat e Rimozione Bypass `genai.Client`

- **Titolo e obiettivo**: Eliminare i model ID hardcoded (es. `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.1-flash-live-preview`) e le istanziazioni dirette di `genai.Client` fuori dal routing policy/budget centrale.
- **File e simboli coinvolti**:
  - [`actions/screen_processor.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/screen_processor.py#L123-L124): `_LIVE_MODEL`, `GEMINI_VISION_MODEL`, `get_element_coordinates` (`L830`)
  - [`actions/browser_control.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/browser_control.py#L1565-L1582): `read_active_page`
  - [`actions/capture_and_analyze_screen.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/actions/capture_and_analyze_screen.py#L249-L336): `_capture_and_analyze_screen`
  - [`core/gemini.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/gemini.py#L117-L131): `_LADDERS`, `_LIVE_FALLBACK`
  - [`core/gui_observer.py`](file:///C:/Users/PC/Downloads/jarvis-vii-app/core/gui_observer.py#L467)
- **Specifica tecnica delle modifiche**:
  1. Introdurre un resolver centralizzato (es. in `core/llm_engine.py` o `core/brain_router.py` leggendo da `config/llm_policy.yaml` / `JARVIS_VISION_MODEL` con fallback sicuro configurabile) usato da `screen_processor`, `capture_and_analyze_screen`, `browser_control.read_active_page` e `gui_observer`.
  2. Garantire che gli eventi `llm_events` e i contatori `llm_budget` traccino anche le chiamate Vision one-shot.
- **Test automatici da aggiungere/eseguire**:
  - Test unitari con override env `JARVIS_VISION_MODEL` che verifichino la propagazione del modello scelto senza toccare la rete reale.
- **Criteri di accettazione**:
  - Nessun nome modello Gemini duplicato o hardcoded in 4+ file separati.
- **Piano di rollback**: Revert del commit sul branch `refactor/impl-112-model-routing`.

---

## 4. Prompt Operativi Riusabili (`IMPL-101` .. `IMPL-105`)

I seguenti mini-prompt applicano le **Regole Ferree** e il ciclo **F1→F8** di [`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`](file:///C:/Users/PC/Downloads/jarvis-vii-app/JARVIS_FILE_IMPLEMENTATIVO_MASTER.md#L19-L137) e sono pronti per essere copiati e incollati a un agente implementatore.

### Prompt Operativo `IMPL-101` (P0 — `HudBridge` & `tool_server` HTTP Drain + Lock)

```text
RUOLO: Ingegnere Remediation JARVIS VII (Windows, Python 3.13). Lingua: italiano.
REGOLE FERREE:
- Prima leggi i file reali, non assumere nulla. Non toccare segreti (.env, config/secrets.json, config/api_keys.json, memory/long_term.json).
- Crea un branch dedicato `fix/impl-101-hud-http-drain`; mai push o merge su `main`.
- Segui il ciclo F1→F8 di JARVIS_FILE_IMPLEMENTATIVO_MASTER.md.

OBIETTIVO (`IMPL-101`):
1. In `core/hud_bridge.py` (`Handler.do_POST`, `L236-265`) e `core/tool_server.py` (`_Handler.do_POST`, `L114-147`), drena fino a `min(Content-Length, 65536)` byte dal body prima di rispondere `401`/`403`/`404` e imposta `self.close_connection = True` su risposta di errore per prevenire `ConnectionAbortedError: [WinError 10053]` su Windows Winsock.
2. In `core/hud_bridge.py`, proteggi con `self._lock` gli accessi concorrenti in lettura/scrittura su `_task_snapshot`, `_plugins`, `_runtime` e `_stats` (inclusi `do_GET` e `_sse`).
3. Aggiungi uno stress test di 50 POST non autenticati consecutivi con payload >1KB in `tests/test_phase4_remediation.py`.
4. Verifica con `python -m compileall .`, `pytest -q tests/test_audit_remediation.py tests/test_phase4_remediation.py` e `ruff check --select F821,B023,RUF006,S108,S602 .`. Riporta output reali. Fermati dopo F8 (Recap).
```

### Prompt Operativo `IMPL-102` (P0 — `DockerSandbox` & `dev_agent` `trusted_internal_subprocess`)

```text
RUOLO: Ingegnere Remediation JARVIS VII. Lingua: italiano.
REGOLE FERREE:
- Segui il ciclo F1→F8 di JARVIS_FILE_IMPLEMENTATIVO_MASTER.md sul branch `fix/impl-102-trusted-subprocess`.
- Rispetta i guardrail: NON allentare `validate_command()` per chiamanti `internal=False`. Nessun segreto nel repo.

OBIETTIVO (`IMPL-102`):
1. In `core/guardrails.py:_sandbox_docker_command()`, aggiungi il permesso sola lettura per `["docker", "image", "inspect", <valid_image_ref>]` solo quando `internal=True`.
2. In `core/coder_agent.py:DockerSandbox.run()` (`L168-255`), avvolgi tutte le chiamate `subprocess.run` / `subprocess.Popen` su `docker` con `with trusted_internal_subprocess():` in modo che l'assenza di Docker sollevi `SandboxUnavailable` (e attivi il fallback `LocalMathSandbox`) invece di un `PermissionError` non catturato.
3. In `actions/dev_agent.py`, avvolgi con `with trusted_internal_subprocess():` le chiamate interne di `_ensure_project_venv` (`L54`), `_install_dependencies` (`L300,L314`), `_docker_sandbox_available` (`L358`), `_try_auto_install` (`L695`) e `_open_vscode` (`L340`, previa verifica path `code`/`code.cmd`).
4. Aggiungi test con `install_subprocess_guards()` attivo in `tests/test_phase4_remediation.py` e `tests/test_phase5_mechanics.py`. Esegui `compileall` e `pytest` sui test toccati e `test_guardrails.py`. Fermati dopo F8.
```

### Prompt Operativo `IMPL-103` (P0 — Fix `plugins/gemini_chat.py` & Audit Sandbox Plugin)

```text
RUOLO: Ingegnere Remediation JARVIS VII. Lingua: italiano.
REGOLE FERREE:
- Branch dedicato `fix/impl-103-plugin-sandbox-audit`. Segui F1→F8 di JARVIS_FILE_IMPLEMENTATIVO_MASTER.md.
- Non disabilitare `sandboxed=True` globale in `core/plugin_loader.py`: il sandbox resta opt-out esplicito per i soli plugin UI.

OBIETTIVO (`IMPL-103`):
1. In `plugins/gemini_chat.py`, aggiungi `"sandboxed": False` a `PLUGIN` poiché richiede `player.show_gemini_chat()`.
2. Verifica tutti i plugin in `plugins/*.py` che usano `player`: controlla che o dichiarino `"sandboxed": False` (solo se richiedono la UI Qt) oppure degradino senza errori quando `player=None` in `core/_plugin_sandbox_worker.py`.
3. Aggiungi in `tests/test_phase4_remediation.py` un test di regressione per `gemini_chat` via `discover_plugins` e un test di contratto `player=None` sui plugin sandboxed.
4. Esegui `compileall` e `pytest -q tests/test_phase4_remediation.py tests/test_plugin_loader.py` (se presente). Fermati dopo F8.
```

### Prompt Operativo `IMPL-104` (P1 — Hardening `browser_control.py`)

```text
RUOLO: Ingegnere Remediation JARVIS VII. Lingua: italiano.
REGOLE FERREE:
- Branch dedicato `fix/impl-104-browser-guardrails`. Segui F1→F8 di JARVIS_FILE_IMPLEMENTATIVO_MASTER.md.
- Marca `DA VALIDARE LIVE` qualsiasi prova visiva Playwright/Magnifier su desktop reale.

OBIETTIVO (`IMPL-104`):
1. In `core/guardrails.py:_INTERNAL_EXECUTABLES`, aggiungi i binari browser supportati (`msedge.exe`, `firefox.exe`, `brave.exe`, `opera.exe`, `vivaldi.exe`) e in `actions/browser_control.py` proteggi `subprocess.Popen` in `_open_native` (`L427`) e `_control_windows_magnifier` (`L1317`) con `with trusted_internal_subprocess():`.
2. In `_BrowserSession.screenshot()` (`actions/browser_control.py:1132-1139`), valida `path` esplicito con `core.guardrails.resolve_safe_path()` rifiutando directory protette (`config`, `plugins`, `.git`, Policy) ed estensioni non immagine (ammesse solo `.png`, `.jpg`, `.jpeg`).
3. Aggiungi unit test in `tests/test_phase5_mechanics.py` (screenshot traversal bloccato + `magnifier_on` e `_open_native` con `install_subprocess_guards()` attivo). Esegui `compileall` e `pytest -q tests/test_phase5_mechanics.py tests/test_browser_control_zoom.py`. Fermati dopo F8.
```

### Prompt Operativo `IMPL-105` (P1 — `ConnectorRegistry.health_check` & `HttpMcpInvoker` Retry Headers)

```text
RUOLO: Ingegnere Remediation JARVIS VII. Lingua: italiano.
REGOLE FERREE:
- Branch dedicato `fix/impl-105-mcp-health-retry`. Segui F1→F8 di JARVIS_FILE_IMPLEMENTATIVO_MASTER.md.
- Nessun segreto o bearer token in log o errori restituiti da `health_check()`.

OBIETTIVO (`IMPL-105`):
1. In `core/connectors.py:health_check()` (`L724-730`), se `d.transport == "streamable-http"` e `d.endpoint` è presente ma `inv is None`, imposta `state = "unreachable"` e `last_error = "no transport attached"` invece di `"ready"`.
2. In `core/mcp_transport.py:HttpMcpInvoker._post()` (`L209-216`), sposta `headers = self._headers()` dentro il loop di retry così token OAuth aggiornati o `Mcp-Session-Id` siano inviati ad ogni tentativo; applica `_redact_detail` usando i token correnti.
3. Aggiungi test unitari dedicati in `tests/test_phase5_mechanics.py` (connector `streamable-http` senza invoker + token rotation durante retry `503`). Esegui `compileall` e `pytest -q tests/test_phase5_mechanics.py`. Fermati dopo F8.
```

---

## 5. `DA VALIDARE LIVE` (Elementi Non Verificabili Staticamente o con Mock)

In conformità alle Regole Ferree e a [`LIMITI.md`](file:///C:/Users/PC/Downloads/jarvis-vii-app/LIMITI.md), i seguenti scenari restano esplicitamente **`DA VALIDARE LIVE`**:

1. **Automazione Chrome & Lettura Schermo Reale (`actions/browser_control.py`, `actions/screen_processor.py`)**:
   - I test in `tests/test_phase5_mechanics.py:17-260` usano `FakePage`/`FakeLocator` e `fake_grab`; la cattura reale `mss` multi-monitor, Tesseract OCR su Windows (`_TESSERACT_PATH`), `pygetwindow.getActiveWindow()` e Playwright su profilo Chrome reale richiedono sessione desktop interattiva.
2. **Audio & Conversazione Vocale End-to-End (`runtime/audio_io.py`, `runtime/live_session.py`, `providers/engine_pipeline.py`)**:
   - Nessuna prova live di microfono, speaker WASAPI/PortAudio, keepalive Gemini Live o pipeline locale Whisper/Piper/Ollama in conversazione reale.
3. **n8n Reale & Connettori MCP Esterni (`core/mcp_transport.py`, `core/tool_server.py`, `actions/connectors_status.py`)**:
   - `CircuitBreaker` e `HttpMcpInvoker` sono verificati con `FakeSession`; il comportamento reale contro `jarvis9090.app.n8n.cloud`, server MCP `streamable-http` e `public-apis-mcp` live richiede credenziali DPAPI e rete reale.
4. **Docker Sandbox & `dev_agent` su Container Reale (`core/coder_agent.py`, `actions/dev_agent.py`)**:
   - Dopo la remediation `IMPL-102`, l'esecuzione effettiva dentro container Docker Linux (`jarvis-sandbox:latest` / `python:3.11-slim`) va validata su host con Docker Desktop attivo.
5. **Stack 3D GPU / QtWebEngine (`tests/test_viewer3d.py`, `ui_components/hud_host.py`, `dashboard/server.py` HTTPS)**:
   - Il rendering WebGL/QtWebEngine (`needs_local_gpu_stack`), l'avvio TLS completo del dashboard su LAN con browser mobile reale e la parità viseme dell'avatar olografico (`LIMITI.md:15-18`) non sono verificabili in ambiente headless.
6. **Stabilità `WinError 10053` su Suite Completa Windows (`tests/test_audit_remediation.py:177`)**:
   - Dopo `IMPL-101`, eseguire almeno 3 run completi della suite `pytest -q -m "not live" --ignore=tests/test_viewer3d.py` su Windows per certificare la scomparsa della flakiness.

---

## 6. Raccomandazioni Prioritarie per il Master Report

1. **Bloccare il merge/release fino alla chiusura dei 3 pacchetti P0 (`IMPL-101`, `IMPL-102`, `IMPL-103`)**:
   - Sono fix localizzati, a basso rischio di regressione e ad altissimo impatto operativo (eliminano l'unico failure osservato nella suite completa `00_TELEMETRIA_GROUND_TRUTH.md:381`, sbloccano `CoderAgent`/`dev_agent` con guardie attive e ripristinano `gemini_chat`).
2. **Eseguire i P1 di sicurezza e resilienza in un unico Sprint di Hardening (`IMPL-104` .. `IMPL-108`)**:
   - Particolare priorità a `IMPL-104` (path traversal in `browser_control.screenshot` + subprocess guard) e `IMPL-107` (timeout mancanti su `web_search` in modalità vocali `research`/`price`/`compare`).
3. **Unificare la verità dei Gate CI (`IMPL-108`)**:
   - Portare `.github/workflows/quality-tests.yml` ad applicare almeno `B008,B023,B904,SIM115` anche su `tests/` e introdurre `mypy` incrementale su `core/` e `runtime/`, chiudendo lo scollamento attuale rispetto a `pyproject.toml`.
4. **Aggiornare `LIMITI.md` e `docs/MODULE_TRIAGE.md` (`IMPL-111`)** subito dopo i fix P0/P1 in modo che la documentazione di progetto rifletta fedelmente lo stato reale del codice (inclusa la presenza verificata di `core/viewer3d.py:save_screenshot`).
