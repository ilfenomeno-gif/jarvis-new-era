# 02 — Debugger & Root Cause Analysis (`BUG-01..`) — JARVIS VII (`2026-12-06`)

- **Data**: `2026-12-06`
- **Branch / HEAD**: `feat/goal-complete-audit-remediation` @ `6a8b05c` (`fix(audio,context): use real-time sounddevice callback playback, fix 50ms premature flush, add calendar backoff`)
- **Working tree osservata**: `M memory/learned_patterns.json`, `m my-prompt-library/prompts.chat` (preesistenti, non toccate)
- **Ruolo / Prospettiva**: **Debugger (`debugger`)** — Milestone **M1** (`teamwork_implementer`)
- **Prompt `my-prompt-library` applicati**: `[1422]`, `[1427]`, `[1418]`, `[3178]`, `[318]`, `[2208]`
- **Metodo di verifica**: Riproduzione controllata read-only in `pytest` (inclusa la riproduzione esatta del bleed `#010d14` vs `#010e14`), esecuzione di `exception_smells.py` estratto da `[3178]` (`23/23` self-test PASS) su tutti i `438` file `.py` di produzione, ispezione linea per linea dei flussi Qt, audio PortAudio, `MultifunctionalBrain`, `CopilotBridge`, `AgentOS`/`cua_driver` e `diagnostics.py`, e verifica contratti Python <-> JS tramite REA (`EV-M0-02`).

---

## 1. Tabella Prompt `my-prompt-library` Applicati

| `CSV Row` | `act` | `for_devs` | `type` | Criteri Estratti e Applicati |
|---:|---|---|---:|---|
| `[1422]` | `Root Cause Analysis Agent Role` | `TRUE` | `TEXT` | Ricostruzione della catena causale verificata (`Sintomo -> Root Cause path:line -> Trigger -> Impatto -> Fix -> Test di Verifica`) per ogni bug osservato. |
| `[1427]` | `Bug Risk Analyst Agent Role` | `TRUE` | `TEXT` | Ricerca sistematica di race condition multi-thread (`PortAudio`/Qt/tool threads), macchine a stati fragili (`live_session`, `audio_io`, `MultifunctionalBrain`), resource leak (`QProcess`, handle). |
| `[1418]` | `Error Handler Agent Role` | `TRUE` | `TEXT` | Analisi confini d'errore, percorsi di degradazione silenziosa e fallback rotti (`_handle_connection_error`, `viewer3d_call`, callback PortAudio). |
| `[3178]` | `Python Exception Handling Smell Finder` | `FALSE` | `TEXT` | Scansione AST `EX01–EX08` sui sorgenti di produzione (`875` findings: `204` high, `448` medium, `223` low) con triage manuale per separare pattern legittimi da mascheramenti reali. |
| `[318]` | `Comprehensive Repository Analysis and Bug Fixing Framework` | `FALSE` | `TEXT` | Classificazione per categoria (funzionale, integrazione, concorrenza, contratto cross-stack, edge case) e priorità `P0–P3`. |
| `[2208]` | `Comprehensive Framework for Auditing, Detecting, and Remediating Bugs and Vulnerabilities in Multi-Stack Repositories` | `FALSE` | `STRUCTURED` | Verifica cross-stack Python <-> Qt WebEngine JS (`viewer3d`, `QWebChannel`), Python <-> Batch/CLI (`diagnostic_agent`), Python <-> SQLite/DB (`diagnostics.py`). |

---

## 2. Sommario Telemetria Eccezioni (`[3178]` `exception_smells.py` + `silent_except_pass`)

Esecuzione di `exception_smells.py` (`--format json`) sui `438` file `.py` di produzione:

| Codice `[3178]` | Severità Tool | Occorrenze | Significato | Note di Triage (`OBSERVED`) |
|---|---|---:|---|---|
| `EX01` | `high` | **`0`** | Bare `except:` | Ottimo: nessun `except:` nudo in produzione. |
| `EX02` | `high` | **`194`** | `except` ampio che fa solo `pass`/`continue`/`return` | Include i **`181` `silent_except_pass`** (`127` `except Exception: pass`) da `00_TELEMETRIA_E_REA_2026-12-06.md` §2.5B + `13` `return None/False/[]`. Top file: `actions/game_updater.py` (`21`), `ui.py` (`15`), `actions/browser_control.py` (`14`), `dashboard/server.py` (`14`), `actions/computer_settings.py` (`7`), `actions/open_app.py` (`7`). |
| `EX05` | `high` | **`10`** | Cattura `BaseException`/`KeyboardInterrupt`/`SystemExit` senza `raise` | **Triage reale**: `3` sono worker thread/cleanup intenzionali (`core/gemini.py:379`, `kernel/lifecycle.py:69`, `agents/game_player_agent.py:66`); `1` è `argparse` CLI (`core/copilot_bridge.py:584`); `1` è handler shutdown (`core/diagnostic_agent.py:1460`, `main.py:5692,5700`); **`1` è bug reale (`BUG-07` in `runtime/live_session.py:478`)**. |
| `EX06` | `high` | **`0`** | `return`/`break`/`continue` in `finally` | Nessuna occorrenza rilevata. |
| `EX03` | `medium` | **`448`** | `except` ampio che non rilancia né logga | Ritorni degradati silenziosi o assegnazioni fallback in `actions/`, `core/`, `ui.py`. |
| `EX07` | `low` | **`49`** | Log in `except` senza `exc_info` / `.exception()` | Perde lo stacktrace nei log diagnostici. |
| `EX08` | `low` | **`174`** | Blocco `try` troppo ampio con `except` generico | Aumenta la probabilità di mascherare `AttributeError`/`TypeError` estranei. |
| **Totale** | — | **`875`** | **`204` high / `448` medium / `223` low** | Tutti i falsi positivi di `EX05` sono stati esclusi dal catalogo `BUG-*` sotto. |

---

## 3. Root Cause Analysis Dettagliate (`BUG-01..BUG-15`)

### `BUG-01` — Bleed d'ordine in `pytest`: `test_memory_rows_use_dark_background_and_escape_stored_html` (`#010d14` vs `#010e14`)
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED` (riprodotto dal vivo `2026-12-06`)
- **Sintomo**: Nella suite completa (`BASELINE_TELEMETRY.md:86-92`), `tests/test_gemini_chat_ui.py:288` fallisce con:
  `AssertionError: assert '#010d14' in 'QScrollArea { border: 1px solid #0d3847; border-radius: 3px; background: #010e14; }'`.
  In esecuzione isolata passa (`1 passed in 0.23s`).
- **Root Cause (`path:line`)**:
  1. `ui_components/theme.py:11-77` modella la palette UI come attributi di classe mutabili globali su `class C` (`C.PANEL = "#010d14"`, `C.BORDER = "#0d3347"`). `apply_ui_accent()` (`ui_components/theme.py:52-77`) esegue `setattr(C, key, ...)` mutando lo stato globale di processo per il resto della vita dell'interprete, senza alcuna funzione di reset.
  2. `MainWindow.__init__` (`ui.py:1209-1216`) legge `_cfg = _read_full_config()` dal disco locale dell'utente (non isolato dai test!), trova `ui_color = "#00e8ff"` (diverso da `DEFAULT_UI_COLOR = "#00d4ff"`) e invoca `apply_ui_accent("#00e8ff")`, che sposta matematicamente `C.PANEL` da `#010d14` a `#010e14` e `C.BORDER` da `#0d3347` a `#0d3847` (verificato direttamente in `.venv`).
  3. Un test alfabeticamente precedente, `tests/test_browser_url.py:213`, istanzia `jarvis = JarvisUI("")` (`ui.py:4786` -> `MainWindow("")`) senza mockare `_read_full_config` né ripristinare `C`.
  4. Quando successivamente gira `tests/test_gemini_chat_ui.py:272-291`, `MemoryOverlay._rebuild()` (`ui_components/overlays.py:673-676`) costruisce il CSS con `{C.BORDER}` e `{C.PANEL}` ormai mutati (`#0d3847` e `#010e14`).
- **Trigger / Condizione di Riproduzione**:
  Verificato live con `.\.venv\Scripts\python.exe -m pytest tests/test_browser_url.py tests/test_gemini_chat_ui.py -k "test_memory_rows_use_dark_background_and_escape_stored_html or external" --tb=short` -> `4 passed, 1 failed` in `1.77s` con identico `AssertionError` su `#010e14`.
- **Impatto**: Rende la suite CI dipendente dalla configurazione locale dell'utente (`memory/config.json`) e dall'ordine alfabetico dei file di test; inoltre in produzione `apply_ui_accent` altera irreversibilmente tutti i token futuri anche in fixture o sub-finestre di test.
- **Fix Sketch**:
  - Aggiungere `reset_ui_accent()` in `ui_components/theme.py` che ripristina `_PALETTE_DEFAULTS` su `C`.
  - In `tests/conftest.py`, aggiungere una fixture `autouse=True` che salva/ripristina `ui_components.theme.C` (e isola `_read_full_config` di `ui.py` dai file reali dell'utente nei test non-live).
- **Test di Verifica**: Eseguire in sequenza `tests/test_browser_url.py` e `tests/test_gemini_chat_ui.py` verificando `0 failed` indipendentemente dal valore di `ui_color` presente in `memory/config.json`.

---

### `BUG-02` — Doppio mismatch di contratto cross-stack su `viewer3d` (`screenshot` + `window.jarvisViewer.onEvent`)
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED` (`EV-M0-02` + codice JS/Python) / `INFERRED` su timeout live
- **Sintomo**: `JarvisUI.viewer3d_screenshot()` (`ui.py:4832-4846`) attende `10.0s` su `shot["event"].wait(timeout)` e fallisce con `RuntimeError("the viewer did not answer in time")` invece di salvare lo screenshot PNG o ricevere `commandError`.
- **Root Cause (`path:line`)**:
  1. `core/viewer3d.py:35` include `"screenshot": 0` in `ALLOWED`, e `ui.py:1895-1906` + `ui.py:4839` invocano `window.jarvisViewer.screenshot()`. Tuttavia **né `assets/viewer3d/src/viewer.js:834-1120` né `assets/viewer3d/viewer.bundle.js` implementano `screenshot`** (`17/18` metodi presenti; `actions/viewer_3d.py:7-14` non espone neppure `screenshot` in `_MODES`).
  2. Quando `ui.py:2059-2061` esegue il wrapper JS:
     ```js
     try { window.jarvisViewer.screenshot(...JSON.parse("[]")); }
     catch (e) { window.jarvisViewer.onEvent('commandError', {command: "screenshot", message: ...}); }
     ```
     il `catch (e)` tenta di chiamare `window.jarvisViewer.onEvent(...)` passando un **oggetto JS**. Ma in `assets/viewer3d/src/viewer.js:709-710, 834-1120`, `window.jarvisViewer` **non definisce `onEvent`** (`bridge = channel.objects.bridge` resta variabile locale al modulo), e inoltre `ViewerBridge.onEvent` (`ui_components/hud_host.py:99-100`) è `@pyqtSlot(str, str)` e richiede una stringa JSON, non un dict/object JS!
- **Trigger / Condizione di Riproduzione**: Chiamare `JarvisUI.viewer3d_screenshot()` o qualunque `viewer3d_call(...)` che generi un'eccezione JS in `QWebEngineView` (`UNK-DIAG-03`).
- **Impatto**: `viewer3d_screenshot()` blocca il thread chiamante per `10s` per poi fallire sempre; inoltre **nessun errore JS** di qualsiasi comando `viewer3d_call` viene mai segnalato a `MainWindow._viewer3d_on_event("commandError", ...)`.
- **Fix Sketch**:
  - Esporre `onEvent(name, payload)` su `window.jarvisViewer` in `assets/viewer3d/src/viewer.js` serializzando `JSON.stringify(payload || {})` verso `bridge.onEvent(name, jsonStr)`.
  - Implementare `screenshot()` su `window.jarvisViewer` (usando `renderer.domElement.toDataURL("image/png")` dopo `render()`, richiedendo `preserveDrawingBuffer: true` o cattura immediata post-render) oppure rimuovere `"screenshot"` da `ALLOWED` / usare `QWebEngineView.grab()` lato Qt. Rigenerare `viewer.bundle.js`.
- **Test di Verifica**: Test unitario che verifica parità esatta tra `core.viewer3d.ALLOWED.keys()` e i metodi esposti su `window.jarvisViewer` in `assets/viewer3d/src/viewer.js`, più test live in WebEngine di `viewer3d_screenshot()` e propagazione `commandError`.

---

### `BUG-03` — Race condition TOCTOU su `live._echo_guard` & operazioni bloccanti/FFT nel callback PortAudio
- **Severity**: **P0** | **Stato Epistemico**: `OBSERVED` (analisi codice thread-safety)
- **Sintomo**: Potenziale crash/eccezione non gestita nel thread audio C PortAudio (`_audio_callback`), glitch/underrun audio su CPU carica e stato `speaking_announced` desincronizzato tra thread callback e loop asyncio.
- **Root Cause (`path:line`)**:
  1. **TOCTOU Race**: `listen_audio` (`runtime/audio_io.py:343`) nel blocco `finally:` esegue `live._echo_guard = None` alla chiusura dello stream microfono. Nel frattempo il thread C PortAudio `_audio_callback` (`runtime/audio_io.py:743-744`) esegue senza lock:
     ```python
     if live._echo_guard is not None:
         live._echo_guard.note_output(pcm_arr, main.RECEIVE_SAMPLE_RATE, level)
     ```
     Se `listen_audio` termina prima di `play_audio` (es. disconnect mic o teardown), `live._echo_guard` diventa `None` dopo il check, provocando `AttributeError: 'NoneType' object has no attribute 'note_output'` dentro il callback real-time PortAudio.
  2. **Lock contention & FFT nel callback real-time**: `_audio_callback` (`runtime/audio_io.py:725-751`) acquisisce tre `threading.Lock` diversi (`AdaptiveJitterBuffer._lock` a `:735`, `EchoGuard._lock` + `np.fft.rfft` in `core/echo.py:109,196` a `:744`, `UiTelemetryDecoupler._lock` a `:745`), violando la regola real-time di PortAudio (zero allocazioni pesanti/lock bloccanti sul callback thread).
  3. **Race su `speaking_announced[0]`**: `_audio_callback` legge e scrive `speaking_announced[0]` (`runtime/audio_io.py:746-747`) dal thread PortAudio senza `state_lock`, mentre il loop asyncio `play_audio` lo azzera a `:925` e `:938`.
- **Trigger / Condizione di Riproduzione**: Chiusura/riavvio del task `listen_audio` mentre `play_audio` sta ancora riproducendo coda residua, oppure barge-in rapido durante buffering jitter.
- **Impatto**: Eccezione silenziosa/abort dello stream audio PortAudio sul thread nativo, stallo audio o perdita stato `speaking`.
- **Fix Sketch**:
  - Catturare `echo_guard = live._echo_guard` in variabile locale dentro `_audio_callback` (e non azzerare `live._echo_guard = None` finché `play_audio` non è chiuso, o proteggere con riferimento locale/reset).
  - Spostare `note_output` (FFT) e `ui_telemetry.push_level` su una coda lock-free / thread dedicato alimentato dal callback con semplice copia bytes, e proteggere `speaking_announced` con `state_lock` o `threading.Event`.
- **Test di Verifica**: Stress test concorrente che invoca `_audio_callback` mentre un altro thread chiude `listen_audio` e resetta `speaking_announced` in ciclo (zero `AttributeError` / race).

---

### `BUG-04` — Callback playback mode (`use_callback=True`) privo di recovery `PortAudioError` su cambio/disconnessione device
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED` / `INFERRED` su hardware reale (`UNK-DIAG-01`)
- **Sintomo**: Se il dispositivo audio di uscita (es. cuffie Bluetooth/USB) si disconnette durante una sessione attiva, la modalità callback introdotta in `6a8b05c` non effettua il fallback automatico sul dispositivo predefinito di sistema.
- **Root Cause (`path:line`)**:
  - In `runtime/audio_io.py:715, 764, 876`, quando `sounddevice.RawOutputStream` è attivo (`use_callback=True`), `play_audio` non avvia `_audio_writer_loop` (`if not use_callback:`).
  - Il recupero runtime da `sd.PortAudioError` con switch a `select_output("", exclude=(failed_device,))` e riapertura stream è implementato **esclusivamente** dentro `_audio_writer_loop` (`runtime/audio_io.py:840-871`).
  - In callback mode, `stream.active` / `status` di `_audio_callback` non vengono monitorati dal loop principale (`:883-951`), che continua a riempire `jitter.put(chunk)` fino a overflow silenzioso (`dropped_overflow_bytes` in `AdaptiveJitterBuffer.put`, `core/voice_pipeline.py:122-127`).
- **Trigger / Condizione di Riproduzione**: Scollegamento fisico o cambio dispositivo Windows predefinito durante riproduzione con `use_callback=True`.
- **Impatto**: Perdita totale di audio in uscita fino a riavvio manuale della sessione Live.
- **Fix Sketch**: Tracciare `status.output_underflow` / flag errore o `not stream.active` nel loop `play_audio` (ogni timeout `0.05s`) e riaprire `stream_holder[0]` su dispositivo fallback esattamente come fa `_audio_writer_loop`.
- **Test di Verifica**: Test con mock `RawOutputStream` che simula `active == False` o errore di callback verificando riapertura dello stream su dispositivo fallback.

---

### `BUG-05` — `MultifunctionalBrain.run()` bypassa il fallback se `_validate_dag` fallisce sul piano LLM
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Quando il planner LLM (`actions/orchestrate_agents.py:46-67`) restituisce un JSON sintatticamente valido ma con un ruolo inesistente (es. `"planner"`, `"reviewer"`) o un `task` vuoto, l'orchestratore esplode con `ValueError` invece di usare `heuristic_plan`.
- **Root Cause (`path:line`)**:
  - In `core/multi_agent_brain.py:350-360`:
    ```python
    if self._planner is not None:
        try:
            raw_steps = await self._planner(clean_obj, roles)
            plan_source = "planner"
        except Exception as exc:
            self._notify(...)
            raw_steps = heuristic_plan(clean_obj, roles)
    ...
    steps = self._validate_dag(raw_steps)
    ```
  - `self._validate_dag(raw_steps)` sta **fuori** dal `try/except`, quindi qualunque errore semantico nel piano generato dall'LLM fa crashare `run()` invece di attivare il fallback euristico.
  - Inoltre in `actions/orchestrate_agents.py:52-67`: `json.loads(raw)` non strippa eventuali fence ````json`, e costruisce tutti gli step senza `depends_on` (appiattendo il DAG a 1 onda); a riga `:78` usa `asyncio.run(run())` che solleverebbe `RuntimeError` se richiamato dentro un event loop attivo.
  - Inoltre in `core/multi_agent_brain.py:258,377`: ogni `run()` salva su `memory/brain_metrics.json` se non viene passato un `BrainMemoryStore` custom, e a `:380` un errore in `self._synthesizer` non ha fallback.
- **Trigger / Condizione di Riproduzione**: Passare a `MultifunctionalBrain(bus, planner=...)` un planner async che ritorna `[BrainStep("s1", "unknown_role", "task")]`.
- **Impatto**: Fallimento rigido del comando `orchestrate_agents` con LLM locali che allucinano nomi di ruoli.
- **Fix Sketch**: Spostare `steps = self._validate_dag(raw_steps)` dentro il blocco `try:` del planner in `core/multi_agent_brain.py:351-356`, validando `heuristic_plan` solo nel ramo fallback; estrarre fence JSON in `actions/orchestrate_agents.py:53` e proteggere `self._synthesizer` con fallback alla sintesi standard.
- **Test di Verifica**: Aggiungere test in `tests/test_multi_agent_brain.py` con planner mock che restituisce un ruolo invalido verificando fallback automatico a `heuristic_plan`.

---

### `BUG-06` — `JarvisLabIdeWidget._start_process(..., wait=True)`: rientranza via `processEvents()` e buffer output illimitato
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: In modalità `wait=True`, un doppio click o evento UI durante l'esecuzione di uno script può sostituire `self._proc` mentre il ciclo precedente è ancora in attesa; inoltre un processo molto verboso può saturare la RAM della GUI.
- **Root Cause (`path:line`)**:
  - `ui_components/lab_ide.py:1270-1275`:
    ```python
    if wait:
        while proc.state() != QProcess.ProcessState.NotRunning:
            proc.waitForFinished(100)
            QCoreApplication.processEvents()
    ```
    `QCoreApplication.processEvents()` sblocca tutti i segnali Qt sul thread principale permettendo a `_start_process` / `stop_process` di essere re-invocati prima della fine del ciclo (con mutazione di `self._proc`, `self._last_run_exit` e `self._last_run_output`), senza alcun timeout massimo.
  - `ui_components/lab_ide.py:1226`: `self._last_run_output += raw` accumula stdout/stderr senza cap massimo né rotazione sul `QPlainTextEdit` (`maximumBlockCount`).
- **Trigger / Condizione di Riproduzione**: Invocare `run_active_file(wait=True)` su uno script `while True: print("x")` e attivare `stop_process()` o `run_tests()` durante il polling.
- **Impatto**: Rischio crash/corruzione stato `_last_run_exit`, freeze di fatto della chiamata `wait=True` su loop infiniti e crescita RAM non limitata.
- **Fix Sketch**: Aggiungere guard `_process_busy` / disabilitare i pulsanti Run/Test durante `wait=True`, imporre `timeout_s` massimo nel ciclo di attesa, e limitare `self._last_run_output` (es. ultimi `256 KB`) + `self._terminal_output.setMaximumBlockCount(5000)`.
- **Test di Verifica**: Test in `tests/test_lab_ide.py` con script Python che stampa in loop / supera un `max_wait_s` configurabile verificando terminazione pulita e cap output.

---

### `BUG-07` — `runtime/live_session.py`: errore di connessione non recuperabile causa loop infinito di riconnessione
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Quando `_handle_connection_error` restituisce `False` per un errore non temporaneo, la sessione stampa `"Reconnecting in 3s..."` e tenta indefinitamente di riconnettersi invece di fermarsi o segnalare stato di errore permanente.
- **Root Cause (`path:line`)**:
  - `runtime/live_session.py:478-480`:
    ```python
    except BaseException as err:
        if await _handle_connection_error(live, err, resumed_with):
            continue
    ```
  - Nel ramo `False`, non c'è `break` né `raise` né backoff crescente per errori non-rete (`_handle_connection_error` a `:318` reimposta `live._conn_backoff = 3` fissi!). L'esecuzione esce dal `try`, passa per `finally:` e riparte dall'inizio di `while not live._shutdown_event.is_set():` (`:411`) ogni `3` secondi all'infinito.
- **Trigger / Condizione di Riproduzione**: Qualsiasi eccezione permanente (es. modello non esistente / `PERMISSION_DENIED` non 1007 / errore di configurazione interno in `TaskGroup`) che faccia ritornare `False` a `_handle_connection_error`.
- **Impatto**: Flood continuo verso API Gemini Live / log ogni 3s senza backoff esponenziale né stop.
- **Fix Sketch**: Distinguere in `_handle_connection_error` errori fatali di configurazione/permesso (propagare o impostare `SLEEPING` fino a intervento utente) vs errori transienti con backoff esponenziale anche per eccezioni sconosciute (`min(backoff * 2, 60)`).
- **Test di Verifica**: Unit test su `run_session_loop` con fake session che solleva `PermissionError` permanente verificando backoff/stop entro `N` tentativi.

---

### `BUG-08` — `diagnostics.py`: doppio blind spot su `SQLite Health` e porte `:8767` / `:8001`
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: `.\.venv\Scripts\python.exe diagnostics.py --non-destructive` riporta `[SKIP] SQLite Health - Nessun database SQLite trovato` (`BASELINE_TELEMETRY.md:176`) pur esistendo 3 database SQLite locali, e non controlla la porta `8767` di `core/tool_server.py`.
- **Root Cause (`path:line`)**:
  - `diagnostics.py:311-318`: `check_sqlite_health(root)` cerca esclusivamente `root / "memory" / "*.sqlite3"`, ignorando `root / "data" / "agent_os.db"`, `core.internal_workflow.default_database_path()` (`%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`) e `root / "n8n-data" / ".n8n" / "database.sqlite"` (che al `2026-12-06` ha un `-wal` pendente da **`4.14 MB`** non checkpointato, `EV-M0-05`).
  - `diagnostics.py:333`: `check_local_ports(ports=(8000, 8765, 8768, 4173))` esclude `:8767` (`core/tool_server.py:26`) e `:8001` (`dashboard/server.py` HTTPS).
- **Trigger / Condizione di Riproduzione**: Esecuzione standard di `python diagnostics.py --non-destructive`.
- **Impatto**: Falso senso di sicurezza sullo stato dei DB reali (corruzione o crescita WAL non rilevati) e copertura porte incompleta.
- **Fix Sketch**: Estendere `check_sqlite_health` (in sola lettura URI `?mode=ro` + controllo dimensione WAL) ai 3 percorsi reali se esistenti, e aggiungere `8767`, `8001` a `check_local_ports`.
- **Test di Verifica**: Test `pytest` con `tmp_path` + override `JARVIS_WORKFLOW_DB` verificando che `check_sqlite_health` esegua `PRAGMA quick_check` sui percorsi reali.

---

### `BUG-09` — Triage critico dei `181` `silent_except_pass` / `194` `EX02`: mascheramento errori su sicurezza, auth e IPC
- **Severity**: **P1** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Fallimenti di decifrazione vault, TLS dashboard, esecuzione plugin sandbox o configurazione Ollama vengono convertiti in `None`/`False`/`True` silenziosi senza log né diagnostica.
- **Root Cause (`path:line`)** (top campioni verificati dai `194` `EX02` e `181` `silent_except_pass`):
  1. `core/secret_store.py:114-117` (`SecretStore.get`): `except Exception: return None` maschera **sia** corruzione base64/JSON sia fallimenti DPAPI `CryptUnprotectData` (es. cambio utente Windows o file corrotto), rendendo indistinguibile una chiave mancante da una chiave illeggibile.
  2. `core/llm_client.py:217` (`check_ollama_model`): `except Exception: return True` segnala il modello come presente anche su errori di parsing JSON o connessione anomala; inoltre `:315` (`except Exception: pass`) ingoia l'errore reale del secondo tentativo post-avvio Ollama.
  3. `core/plugin_sandbox.py:128,160`: `_assign_win32_job` (`:128`) ritorna `None` silenziosamente se l'assegnazione al Job Object Windows fallisce (perdendo il `kill-on-close` e il cap `512 MB` RAM senza alcun warning!); `_read_bounded` (`:160`) ingoia qualunque errore di lettura stream dal worker sandboxed.
  4. `dashboard/server.py:491,567,577`: `_ssl_enabled` (`:491`) ritorna `False` su JSON malformato in `api_keys.json` degradando silenziosamente a HTTP in chiaro senza AES-GCM; `_decrypt` / `_decrypt_async` (`:567,577`) mascherano anche bug interni oltre a `InvalidTag`.
  5. `ui_components/native_hud.py:924,948` e `ui_components/theme.py:108`: silent catch nei loop di telemetry polling e `retheme_all_widgets` senza nemmeno `logging.debug`.
  6. `core/wake_word.py:103,131,239,259`: `is_installed` / `is_ready` ingoiano qualsiasi errore di filesystem/import restituendo `False`.
- **Trigger / Condizione di Riproduzione**: File `secrets.json` / `api_keys.json` malformato o permessi Windows restrittivi su Job Objects annidati.
- **Impatto**: Degradazione silenziosa della sicurezza (fallback silenzioso a HTTP senza avviso su `api_keys.json` corrotto, assenza di Job Object su plugin) e debugging cieco in produzione.
- **Fix Sketch**: Sostituire `except Exception:` generici con tuple specifiche (`json.JSONDecodeError`, `binascii.Error`, `InvalidTag`, `OSError`) ed emettere almeno `logger.warning` / `emit_event` nei casi sicurezza/storage (`SecretStore`, `plugin_sandbox`, `dashboard._ssl_enabled`).
- **Test di Verifica**: Test unitari per `SecretStore.get` su payload corrotto (log/errore distinto da chiave assente) e `DashboardServer._ssl_enabled` su JSON invalido.

---

### `BUG-10` — `actions/cua_driver.py`: stato globale non sincronizzato, check morto `launched.get("pid")` e grant `cua_pid=0` per 900s
- **Severity**: **P2** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Chiamate concorrenti a `cua_driver` condividono dizionari non protetti da lock; inoltre il grant automatico post-lancio concede il bucket generico `cua_pid=0` per 15 minuti.
- **Root Cause (`path:line`)**:
  - `actions/cua_driver.py:80-81`: `_LAST_SNAPSHOT` e `_ACTIVE` sono `dict` globali mutati senza `threading.Lock`, e `_LAST_SNAPSHOT` non ha eviction/cap.
  - `actions/cua_driver.py:153-165` (`_grant_launched`):
    * Linee `:160-162`: per ogni nuova finestra concede `kernel.grant("cua_pid", window["pid"])`, imposta `_ACTIVE["pid"] = window["pid"]` **e** concede `kernel.grant("cua_pid", 0)` (`ttl=900s` in `core/agent_os.py:119`). Combinato con `core/action_loader.py:718` (`pid = params.get("pid") or 0`), qualsiasi successiva azione `click`/`type_text`/`hotkey` priva di `pid` esplicito risulta autorizzata per 15 minuti anche se `_ACTIVE["pid"]` cambia.
    * Linea `:163-164`: `if launched.get("new_windows") and launched.get("pid") is not None:` legge `launched.get("pid")`, chiave **mai popolata** da `_launch()` (che restituisce `_call(...)` = `{"ok", "tool", "output", "new_windows"}`).
- **Trigger / Condizione di Riproduzione**: Lancio di un'app con `cua_driver(action="launch_app")` seguito da chiamate concorrenti o senza `pid`.
- **Impatto**: Controllo morto a `:163-164`, TTL eccessivo su bucket `0` condiviso e race su `_ACTIVE`/`_LAST_SNAPSHOT`.
- **Fix Sketch**: Proteggere `_LAST_SNAPSHOT`/`_ACTIVE` con `threading.Lock` (cap LRU su `_LAST_SNAPSHOT`), associare il grant `0` al solo PID attivo verificato o richiedere `pid` esplicito dal tool, e leggere l'eventuale `pid` da `json.loads(launched["output"])` se necessario.
- **Test di Verifica**: Test `pytest` su `_grant_launched` verificando parsing del PID e protezione thread-safe di `_LAST_SNAPSHOT`.

---

### `BUG-11` — `avvia_jarvis_con_recap.bat` passa `.log` testuale invece di `.session.jsonl` a `diagnostic_agent.py`
- **Severity**: **P2** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: I recap diagnostici avviati tramite `avvia_jarvis_con_recap.bat` perdono i campi JSONL strutturati di `logs/jarvis.session.jsonl` quando è presente `logs/jarvis.log`.
- **Root Cause (`path:line`)**:
  - `avvia_jarvis_con_recap.bat:47`: `if not defined JARVIS_LOG if exist "%ROOT%logs\jarvis.log" set "JARVIS_LOG=%ROOT%logs\jarvis.log"` seleziona prioritariamente il log testo piano `logs/jarvis.log`.
  - `core/diagnostic_agent.py:1414` si aspetta invece `work_dir / "logs" / "jarvis.session.jsonl"` come sorgente strutturata predefinita.
- **Trigger / Condizione di Riproduzione**: Avviare `avvia_jarvis_con_recap.bat` in un workspace dove `logs/jarvis.log` già esiste.
- **Impatto**: Eventi applicativi parsati come righe testuali generiche invece che eventi JSONL strutturati.
- **Fix Sketch**: Controllare prima `logs\jarvis.session.jsonl` in `avvia_jarvis_con_recap.bat:47` (con fallback a `logs\jarvis.log` solo se `.session.jsonl` non esiste).
- **Test di Verifica**: Test statico sul batch script / `diagnostic_agent` verificando precedenza di `jarvis.session.jsonl`.

---

### `BUG-12` — `prompts/copilot_prompt.md`: stato `# BOZZA` + riferimento `pytest.ini` inesistente + stato Fasi 3–10 obsoleto
- **Severity**: **P2** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Le istruzioni in `prompts/copilot_prompt.md` inducono errori di comando (`-c pytest.ini`), dichiarano Ruff assente e bloccano l'handoff reale (`prompt_state == "draft"`).
- **Root Cause (`path:line`)**:
  - `prompts/copilot_prompt.md:1,29,75`: intestazione escaped `\# BOZZA` -> `core/copilot_bridge.py:70` restituisce `prompt_state == "draft"`.
  - `prompts/copilot_prompt.md:33,35`: afferma *"Ruff non installato"* e *"usare `python -m pytest -c pytest.ini`"*, ma `pytest.ini` non esiste e Ruff è installato ed eseguito dal workflow `.github/workflows/quality-tests.yml:36`.
  - `prompts/copilot_prompt.md:79-93`: marca Fasi 3–10 tutte *"DA FARE"* nonostante i moduli corrispondenti siano già presenti.
- **Trigger / Condizione di Riproduzione**: Eseguire `.\.venv\Scripts\python.exe -m pytest -c pytest.ini` o invocare `CopilotBridge`.
- **Impatto**: Comandi di verifica falliti per agenti/sviluppatori che seguono `copilot_prompt.md` e blocco permanente degli handoff reali.
- **Fix Sketch**: Revisione/approvazione umana esplicita di `prompts/copilot_prompt.md` (da non modificare autonomamente in questo audit per vincolo di policy).
- **Test di Verifica**: Test di integrità documentale che segnali assenza di `pytest.ini` se referenziato da guide attive.

---

### `BUG-13` — `core/intellectual_core.py` & `core/critic_loop.py` non cablati nel runtime (`workflows.sqlite3` tabelle a `0` righe)
- **Severity**: **P2** | **Stato Epistemico**: `OBSERVED` (`EV-M0-05` + AST grep)
- **Sintomo**: Il core intellettuale persistente (`IntellectualCore`) e il ciclo di revisione `CriticLoop` esistono e hanno 25 test unitari, ma non partecipano a nessuna risposta né pianificazione in `main.py` / `actions/`.
- **Root Cause (`path:line`)**: `IntellectualCore` (`core/intellectual_core.py:183`) ha **`0` importazioni** al di fuori di `tests/`; di conseguenza in `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` (`EV-M0-05`) tutte e `6` le relative tabelle (`jarvis_checkpoints`, `jarvis_intellectual_events`, `jarvis_memory`, `jarvis_records`, `kg_edges`, `kg_nodes`) hanno `0` righe.
- **Trigger / Condizione di Riproduzione**: Qualsiasi sessione live/testuale standard di `main.py`.
- **Impatto**: Feature di ricerca/critica iterativa e knowledge graph non raggiungibili dall'utente finale.
- **Fix Sketch**: Esporre `IntellectualCore` tramite un'azione opt-in dedicata (o integrarlo come modalità "Deep/Intellectual" in `actions/orchestrate_agents.py` / `main.py`).
- **Test di Verifica**: Test di integrazione che invoca il flusso tramite `ActionRegistry` verificando persistenza in `MemoryStore`.

---

### `BUG-14` — `README.md` & `MANUALE_AMBIENTAZIONE.md`: link rotto `docs/PLUGIN_WEB.md` e drift architetturale/porte
- **Severity**: **P3** | **Stato Epistemico**: `OBSERVED`
- **Sintomo**: Utenti e agenti trovano collegamenti morti e descrizione obsoleta della UI di avvio e dei conteggi.
- **Root Cause (`path:line`)**:
  - `README.md:55` punta a `docs/PLUGIN_WEB.md` (inesistente); `README.md:85-100` descrive la HUD HTML (`core/jarvis_hud.html`) come UI predefinita all'avvio Qt, smentito da `ui_components/hud_host.py:36-40` (`use_html_hud()` default `False` da `9cabbd2`).
  - `MANUALE_AMBIENTAZIONE.md:50,65,67,82` riporta `101` tool (`148` `.py` reali in `actions/`), `222` test (`243` reali), `jarvis-hud-react/` come untracked (`dist/` è tracciato in Git), e mostra `Main --> TSrv (:8767)` nel diagramma anche se `core/tool_server.py` non è importato da `main.py`.
- **Trigger / Condizione di Riproduzione**: Lettura onboarding o link-check markdown.
- **Impatto**: Confusione operativa su entrypoint di `tool_server.py` e modalità HUD predefinita.
- **Fix Sketch**: Allineare `README.md` e `MANUALE_AMBIENTAZIONE.md` in fase `H1` rimuovendo/creando `docs/PLUGIN_WEB.md` e aggiornando i conteggi.
- **Test di Verifica**: Link-checker markdown automatico nella suite di integrità documentale.

---

### `BUG-15` — `n8n-data/.n8n/database.sqlite`: file `-wal` pendente da `4.14 MB` con `0` workflow e `jarvis-hud-react` bloat (`106.86 MB`)
- **Severity**: **P3** | **Stato Epistemico**: `OBSERVED` (`EV-M0-01`, `EV-M0-05`)
- **Sintomo**: `n8n-data/.n8n/database.sqlite` (`2.47 MB`) mantiene un `-wal` da `4.14 MB` non checkpointato pur avendo `0` workflow utente (`workflow_entity=0`), mentre `jarvis-hud-react/` occupa `106.86 MB` (`node_modules/` + `dist/` committato senza `src/`).
- **Root Cause (`path:line`)**: Avvio/arresto non checkpointato dell'istanza locale n8n e mancata rimozione del prototipo `jarvis-hud-react` dopo la migrazione a PyQt6/Mark-LVIII (`EV-M0-01`).
- **Trigger / Condizione di Riproduzione**: Ispezione disco e DB (`00_TELEMETRIA_E_REA_2026-12-06.md` §2.5D, §3.2a/e).
- **Impatto**: Bloat di repository/workspace (`106.86 MB` su disco + `B04` in Git per `jarvis-hud-react/dist`) e WAL n8n aperto/non consolidato.
- **Fix Sketch**: Checkpoint (`PRAGMA wal_checkpoint(TRUNCATE)`) su `n8n-data` a server fermo; archiviare/rimuovere `jarvis-hud-react/` previa conferma esplicita.
- **Test di Verifica**: Controllo assenza file `-wal` residui dopo shutdown pulito e verifica che nessun import/build referenzi `jarvis-hud-react`.
