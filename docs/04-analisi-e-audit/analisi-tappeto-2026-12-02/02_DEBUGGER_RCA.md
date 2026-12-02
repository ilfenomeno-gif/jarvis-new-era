# 02 — Analisi Debugger & Root Cause Analysis (JARVIS VII)

- **Data**: `2026-12-02`
- **Ruolo**: Specialista **Debugger RCA** (`track_02`)
- **Repository analizzato**: `C:\Users\PC\Downloads\jarvis-vii-app`
- **Telemetria di riferimento**: [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md)
- **Prompt di riferimento (`my-prompt-library/prompts.csv`)**:
  - Row `1422` — `Root Cause Analysis Agent Role` (`for_devs=TRUE`)
  - Row `1427` — `Bug Risk Analyst Agent Role` (`for_devs=TRUE`)
  - Row `1418` — `Error Handler Agent Role` (`for_devs=TRUE`)
  - Row `318` — `Comprehensive Repository Analysis and Bug Fixing Framework` (`for_devs=FALSE`)

---

## 1. Executive Summary

L'analisi a tappeto su **JARVIS VII** ha incrociato i segnali automatici (`pytest`, `ruff`, `mypy`, scansione AST) con l'ispezione diretta di oltre 20 moduli sorgente critici su lifecycle (`scheduler`, `vision`, `browser`, `sqlite3`, `hud_bridge`, `ws_server`, `tool_server`, `dashboard`), ponte concorrente **PyQt6 ↔ `asyncio` ↔ thread worker** e contratto `outcome` tra tool nuovi e azioni legacy.

| Severità | Conteggio | Sintesi dei rischi principali |
|---|---:|---|
| **P0 — Critico** | **3** | Esecuzione di script `.py` locali senza conferma utente (`actions/file_processor.py`); cancellazione silenziosa di `memory/long_term.json` su errore di lettura (`memory/memory_manager.py`); deadlock sul thread GUI PyQt6 in chiusura browser (`core/browser_automation.py` + `ui.py`). |
| **P1 — Alto** | **10** | Failure `pytest` (`WinError 10053` su `HudBridge.do_POST`); mutazioni PyQt6 cross-thread senza `pyqtSignal`; GUI zombie su `shutdown_jarvis`; hang di 6s in uscita su `wait_for_api_key`; `restoreGeometry` unreachable; `viewer3d_screenshot` sempre in `ValueError`; wedge permanente `_vision_busy`; crash/replay duplicato `Scheduler`; `ToolRouter` che nasconde `deck_pipeline`; `interface_studio` no-op sull'HUD. |
| **P2 — Medio** | **8** | Divergenza a 3 vie sul protocollo `outcome` (`core/outcome.py`, `ToolReply`, stringhe legacy); race `_set_task_idle` senza `task_id`; leak thread/loop in `_BrowserSession`; bypass circuit breaker HTTP MCP su risposte `200` corrotte; TOCTOU upload su `dashboard/server.py`; race camera stream e leak SQLite su WAL error; troncamento `_local_messages` che orfanizza messaggi `tool`; 163 `silent_except_pass` + 19 `B904`. |
| **P3 — Basso** | **3** | `mypy` assente da `.venv` e CI; `ruff` CI limitato a 5 regole con `B008`/`F841`/`B027` scoperti; `allow_reuse_address = True` su callback OAuth Windows e timeout silenzioso. |
| **Totale** | **24** | **3 P0 · 10 P1 · 8 P2 · 3 P3** |

---

## 2. Analisi Verifiche Automatiche (`pytest`, `ruff`, `mypy`, AST)

### 2.1 Pytest: 1 Failure + 3 `xfail` (`pre_existing`) che mascherano bug reali

1. **Failure diretto (`exit code 1`)**:
   - `tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token` fallisce nella suite completa con `ConnectionAbortedError: [WinError 10053]` alla riga `205` (`urlopen(req, timeout=2)` su `POST /api/chat` senza token).
   - **Verifica diretta**: eseguito in isolamento (`pytest tests\test_audit_remediation.py -k test_a01_hud_bridge_enforces_ephemeral_token -v`) **passa** (`1 passed in 1.02s`). Questo conferma una **race condition TCP su Windows** tra chiusura socket lato server e scrittura/lettura body lato client (vedi **BUG-04**).
2. **Test `xfail` (`pre_existing`) ispezionati**: tutti e 4 i test marcati `@pytest.mark.pre_existing` + `@pytest.mark.xfail(strict=False)` segnalano difetti reali di contratto o sicurezza, non falsi positivi dei test:
   - `tests/test_file_processor.py:17-31` e `34-65`: `file_processor` esegue script `.py` senza conferma utente (**BUG-01**).
   - `tests/test_deck_pipeline.py:70-87`: `ToolRouter` esclude `deck_pipeline` per richieste di presentazione (**BUG-12**).
   - `tests/test_interface_studio.py:149-175`: `core/jarvis_hud.html` non implementa gli handler `studio_*` (**BUG-13**).

### 2.2 Ruff: 824 segnalazioni totali, 46 sulle regole critiche (gate CI parziale)

- Il gate CI in `.github/workflows/quality-tests.yml:36` esegue `ruff check --select F821,B023,RUF006,S108,S602` escludendo `tests/`.
- Eseguendo in sola lettura `ruff check --select B023,B017,B008,B027,F841,SIM115,B904,B905,S108,S602,RUF006 .` emergono **46 violazioni** non coperte dalla CI:
  - **0** `F821`, **0** `S108`, **0** `S602`, **0** `RUF006` in produzione (ottima igiene su `shell=True` e task async fire-and-forget).
  - **19 `B904`** (`raise ...` dentro `except` senza `from err` / `from None`) in `core/llm_client.py` (13 casi), `actions/n8n_bridge.py:63`, `plugins/calendar_agenda.py:121`, `plugins/calorie_counter.py:64`, `plugins/writing_assistant.py:208` — causa perdita della stack trace originale durante la diagnosi.
  - **1 `B008`** in `dashboard/server.py:902` (`file: UploadFile = FastAPIFile(...)` — nota: in FastAPI è idioma tollerato, ma viola `B008`; preferibile `Annotated[UploadFile, FastAPIFile(...)]`).
  - **1 `B027`** in `core/voice_transport.py:36` (`VoiceTransport.close` vuoto in ABC senza `@abstractmethod`).
  - **3 `F841`** in produzione: `actions/code_helper.py:672` (`image_base64` calcolato tramite `_image_to_base64(screenshot_path)` ma mai usato), `plugins/calendar_agenda.py:136` (`created`), `core/llm_client.py:82` (`e`).
  - **3 `B023`** nei test (`tests/test_local_chat_routing.py:539`, `tests/test_viewer3d.py:482,568`).

### 2.3 Mypy: assente in `.venv` e in CI (debito di tipizzazione cieca)

- `pyproject.toml:125-139` definisce `[tool.mypy]` (`python_version = "3.11"`, `warn_unused_ignores = true`, `ignore_missing_imports = true`) su 9 package (`core`, `runtime`, `ui_components`, `memory`, `actions`, `agents`, `providers`, `plugins`, `dashboard`).
- Tuttavia **`.venv` non contiene `mypy`** (`No module named mypy` nella telemetria) e `.github/workflows/quality-tests.yml` **non installa né esegue `mypy`**.
- **Impatti reali di tipo non intercettati**:
  - `capabilities/contracts.py` (`ToolReply`) vs ritorno misto `str | dict | None` delle action in `runtime/tool_dispatcher.py` e `core/action_loader.py` (manca un tipo di ritorno unificato).
  - `core/harness/capabilities.py:167` usa `# type: ignore[arg-type]` su `risk_class=risk`, ma altri call site (`ui.py:4524` `viewer3d_screenshot` vs `core/viewer3d.py:ALLOWED`) non hanno contratti verificati staticamente.
  - `runtime/tool_dispatcher.py:722` chiama `getattr(live.ui, "quit", None) or getattr(live.ui, "close", None)` su `JarvisUI` che non dichiara né implementa tali metodi (`Protocol` UI assente).

### 2.4 Scansione AST: verifica di `eval_exec`, `sqlite_connect_no_with` e `silent_except_pass`

| Pattern AST | Conteggio telemetria | Esito verifica diretta |
|---|---:|---|
| `eval_exec` (`ui.py:1604`) | 1 prod | **Falso positivo AST**: `self._layout_menu().exec(self._header_panel.mapToGlobal(pos))` in `ui.py:1604` è `QMenu.exec()`, non `builtins.exec()`. |
| `bare except:` | 0 prod | Verificato via AST su tutti i 422 file di produzione: **0 bare `except:`**. |
| `sqlite_connect_no_with` | 2 prod | `core/sqlite_utils.py:25` è corretto (wrapper `@contextmanager` con `try...finally: connection.close()`). `core/memory_store.py:67` ha un **leak potenziale** prima della registrazione nel pool se `PRAGMA journal_mode = WAL` fallisce (vedi **BUG-19**). |
| `silent_except_pass` | 163 verificati | Concentrati in `ui.py` (13), `dashboard/server.py` (13), `actions/game_updater.py` (11), `actions/browser_control.py` (10), `actions/open_app.py` (7). I casi critici sono dettagliati in **BUG-21**. |

---

## 3. Catalogo Bug e Root Cause Analysis (P0 / P1)

### BUG-01 [P0] — Esecuzione arbitraria di script Python senza conferma utente (`file_processor`)

- **File e righe**: `actions/file_processor.py:477-490`, `main.py:3460-3467`, `runtime/tool_dispatcher.py:422, 643-650`, `tests/test_file_processor.py:17-65`
- **Root Cause Analysis (Catena Causale / 5-Why)**:
  1. *Sintomo*: `file_processor({"file_path": ".../script.py", "action": "run"})` esegue il file Python immediatamente senza richiedere conferma esplicita.
  2. *Perché 1*: `_process_code` (`actions/file_processor.py:477-485`) esegue `subprocess.run(["python", str(path)], ...)` direttamente senza verificare alcun flag `confirmed` né path vincolato.
  3. *Perché 2*: `runtime/tool_dispatcher.py:422` delega il controllo a `live._action_requires_confirmation("file_processor", args)`.
  4. *Perché 3*: `main.py:3460-3467` controlla `has_action(name) and risk_class(name) == "destructive"` su `self._action_registry`.
  5. *Root Cause*: `actions/file_processor.py` non definisce un dizionario `TOOL` (termina alla riga `857`), quindi non è registrato in `ActionRegistry` e viene servito da `_BUILTIN_HANDLERS["file_processor"]` (`runtime/tool_dispatcher.py:756`), bypassando sia `risk_class` sia l'approvazione HUD e l'isolamento path-bound. Inoltre il difetto è stato silenziato con `@pytest.mark.xfail` (`tests/test_file_processor.py:18,35`).
- **Riproduzione**: `file_processor({"file_path": str(script), "action": "run"})` in `tests/test_file_processor.py:22-31` lancia il sottoprocesso invece di restituire una richiesta di conferma; inoltre `live._execute_tool` in `tests/test_file_processor.py:39-65` non blocca il cambio di `file_path` dopo conferma.
- **Impatto**: **Critico (Sicurezza)** — un modello locale/cloud o prompt injection può eseguire codice Python arbitrario sul sistema host usando il comando `python` di sistema.
- **Fix chirurgico proposto**:
  1. Aggiungere un gate esplicito in `actions/file_processor.py` prima di `subprocess.run` quando `action == "run"` (`if parameters.get("confirmed") is not True: return "Execution requires explicit user confirmation..."`), usando `sys.executable` al posto di `"python"`.
  2. Esporre `TOOL` o aggiornare `main.py:3432` (`_action_requires_confirmation`) e `runtime/tool_dispatcher.py` (`_gate_requires_confirmation`) affinché `file_processor` con `action == "run"` richieda conferma legata esattamente a `file_path`.
  3. Rimuovere `@pytest.mark.xfail` da `tests/test_file_processor.py`.

---

### BUG-02 [P0] — Perdita silenziosa e permanente della memoria a lungo termine (`long_term.json`)

- **File e righe**: `memory/memory_manager.py:112-127`, `memory/memory_manager.py:236-244`
- **Root Cause Analysis**:
  1. *Sintomo*: in seguito a un errore di lettura su `memory/long_term.json`, tutte le memorie accumulate vengono azzerate sul disco al successivo `save_memory`.
  2. *Catena causale*: `load_memory()` (`112-127`) cattura `except Exception as e:` (riga `125`) su `MEMORY_PATH.read_text()` / `json.loads()`, stampa `[Memory] ⚠️ Load error` su stdout e restituisce `_empty_memory()`.
  3. *Root Cause*: `update_memory(memory_update)` (`236-244`) chiama `memory = load_memory()`, applica il singolo delta con `_recursive_update(memory, memory_update)` e invoca `save_memory(memory)` (riga `242`), che scrive atomicamente `_empty_memory() + delta` sopra `MEMORY_PATH`.
- **Scenario di riproduzione**:
  1. `memory/long_term.json` contiene 100 KB di fatti/relazioni/preferenze.
  2. Un lock temporaneo Windows (es. antivirus/indicizzatore -> `PermissionError`) o un carattere invalido corrompe una lettura.
  3. L'utente salva una nuova nota (`update_memory({"notes": {"test": "val"}})`).
  4. `load_memory()` ritorna `{}` per tutte le categorie; `save_memory()` sovrascrive l'intero file cancellando i 100 KB precedenti senza backup.
- **Impatto**: **Critico (Perdita Dati)** — distruzione irreversibile dell'intera memoria persistente dell'assistente senza notifica all'utente né backup.
- **Fix chirurgico proposto**:
  1. In `load_memory()`, propagare o distinguere `FileNotFoundError` (unico caso in cui `_empty_memory()` è lecito) da `OSError`/`json.JSONDecodeError`.
  2. Se `MEMORY_PATH.exists()` ma il parsing/lettura fallisce, salvare una copia `.corrupt.<timestamp>.bak` e sollevare un'eccezione gestita in `update_memory()` così da **rifiutare la sovrascrittura** preservando il file su disco.

---

### BUG-03 [P0] — Deadlock sul thread GUI PyQt6 alla chiusura di `BrowserAutomation`

- **File e righe**: `core/browser_automation.py:550-556, 696-704`, `ui.py:2543-2548`, `runtime/live_session.py:345-352`
- **Root Cause Analysis**:
  1. *Sintomo*: chiudendo la finestra principale di JARVIS mentre è in corso un'operazione Playwright lenta o bloccata (`navigate`, `wait_for`, `play_youtube_video`), l'interfaccia grafica si congela indefinitamente.
  2. *Catena causale*: `MainWindow.closeEvent()` (`ui.py:2544`) — eseguito sul **Qt GUI thread** — chiama `self._browser_automation.close()`.
  3. `BrowserAutomation` serializza tutte le chiamate Playwright su un `ThreadPoolExecutor(max_workers=1)` (`core/browser_automation.py:552-556`).
  4. `BrowserAutomation.close()` (`696-704`) chiama `self._call(self.backend.close)` (riga `701`), che fa `.result()` **senza timeout** (`556`), seguito da `executor.shutdown(wait=True, cancel_futures=True)` (`703`).
  5. *Root Cause*: se l'unico worker thread è bloccato dentro Playwright (es. timeout 10-30s o I/O hang), `self._call(self.backend.close)` resta accodato e blocca il thread Qt fino al completamento (o all'infinito). Inoltre `self._executor` non è protetto da lock contro chiamate concorrenti.
- **Impatto**: **Critico (UX / Freeze Applicazione)** — freeze del processo GUI durante la chiusura (`closeEvent`).
- **Fix chirurgico proposto**:
  1. Proteggere `self._executor` con un `threading.Lock`.
  2. In `BrowserAutomation.close()`, usare un `Future` con timeout breve (`future.result(timeout=3.0)`), catturare `TimeoutError`, invocare `executor.shutdown(wait=False, cancel_futures=True)` e non bloccare il thread Qt oltre il timeout.

---

### BUG-04 [P1] — Windows TCP RST Race in `HudBridge.do_POST` (Causa del failure `pytest`)

- **File e righe**: `core/hud_bridge.py:236-265`, `core/tool_server.py:114-122`, `tests/test_audit_remediation.py:193-206`
- **Root Cause Analysis**:
  1. *Sintomo*: `test_a01_hud_bridge_enforces_ephemeral_token` fallisce con `ConnectionAbortedError: [WinError 10053]` alla riga `205` su `POST /api/chat` senza token `X-HUD-Token`. Passa quando eseguito da solo, fallisce sotto carico nella suite completa.
  2. *Catena causale*:
     - `urllib.request.urlopen(req)` invia gli header `POST /api/chat` (`Content-Length: 13`) e il body `b'{"text":"hi"}'`.
     - `Handler.do_POST()` (`core/hud_bridge.py:238-239`) controlla `not self._host_ok() or not self._api_authorized()` e invoca immediatamente `return self.send_error(403)` **senza leggere `Content-Length` byte da `self.rfile`**.
     - `BaseHTTPRequestHandler` opera di default in `HTTP/1.0` (`close_connection = True`), chiudendo il socket subito dopo l'invio del `403`.
     - *Root Cause*: su Windows (Winsock), chiudere un socket TCP che ha ancora byte non letti nel buffer di ricezione (il body POST) provoca l'invio di un **TCP RST** invece del FIN pulito; se lo scheduling dei thread anticipa la chiusura server prima che il client completi `readline()` sullo status HTTP, `http.client` solleva `WinError 10053`.
  3. Lo stesso schema vulnerabile è presente in `core/tool_server.py:115-122` (`do_POST` ritorna `403`/`401` senza drenare `Content-Length`) e nei rami `413` di `hud_bridge.py:246-247`.
- **Impatto**: **Alto** — test flaky in CI Windows e errori di connessione spuri lato HUD/client locali in caso di `403`.
- **Fix chirurgico proposto**:
  1. Prima di rispondere con `403`/`401`/`400` in `do_POST` (`hud_bridge.py` e `tool_server.py`), drenare fino a `_MAX_BODY` byte da `self.rfile.read(min(content_length, 65536))` (con timeout socket o lettura bounded) oppure impostare `Connection: close` solo dopo `shutdown(SHUT_WR)` controllato; per `413` o body enormi eseguire drenaggio limitato e chiusura ordinata.

---

### BUG-05 [P1] — Violazioni Thread-Safety PyQt6 (Mutazione QWidget da thread `asyncio`/worker)

- **File e righe**: `ui.py:3883-3885`, `ui.py:4721-4722`, `ui.py:4552-4555`, `ui.py:4333-4342`, `main.py` (`_on_phone_connected`)
- **Root Cause Analysis**:
  - `JarvisUI` dichiara un'interfaccia thread-safe basata su `pyqtSignal`, ma due metodi pubblici aggirano i segnali:
    1. `JarvisUI.notify_phone_connected()` (`ui.py:4721-4722`) chiama direttamente `self._win.notify_phone_connected()` (`ui.py:3883-3885`), che invoca `self._remote_overlay.isVisible()` e `self._remote_overlay.mark_connected()` dal thread `asyncio` di `DashboardServer`.
    2. `JarvisUI.muted.setter` (`ui.py:4552-4555`) chiama direttamente `self._win._toggle_mute()` (`ui.py:4333-4342`), che muta `self._apply_state(...)` e `self._log.append_log(...)` direttamente sui widget Qt.
- **Impatto**: **Alto** — `QObject`/`QWidget` e `QTimer` mutati fuori dal thread GUI causano warning Qt, race su attributi UI e possibili segfault nativi C++ su Windows (`DA VALIDARE LIVE` con stress test connessione telefono).
- **Fix chirurgico proposto**: introdurre `_phone_connected_sig = pyqtSignal()` e `_set_muted_sig = pyqtSignal(bool)` su `MainWindow`, emettendoli dai metodi `JarvisUI`.

---

### BUG-06 [P1] — `shutdown_jarvis` lascia la GUI PyQt6 aperta come processo zombie

- **File e righe**: `runtime/tool_dispatcher.py:704-728`, `ui.py:4474-5009`, `main.py:5453-5475`
- **Root Cause Analysis**:
  - In `_handle_shutdown_jarvis` (`runtime/tool_dispatcher.py:719-725`), il task async `_do_shutdown` imposta `live._shutdown_event.set()` e poi tenta di chiudere la UI con:
    ```python
    quit_fn = getattr(live.ui, "quit", None) or getattr(live.ui, "close", None)
    if callable(quit_fn):
        with suppress(Exception):
            quit_fn()
    ```
  - L'ispezione AST di `JarvisUI` (`ui.py:4474-5009`) conferma che `JarvisUI` **non possiede né `quit` né `close`** (espone soltanto `self.root = _RootShim(self._app)` e `self._win`).
  - *Root Cause*: `quit_fn` è sempre `None`; il loop `asyncio` (`runner_thread`) termina mentre `ui.root.mainloop()` (`self._app.exec()` in `main.py:5454`) resta attivo all'infinito.
- **Impatto**: **Alto** — il comando vocale/testuale di arresto di JARVIS non chiude mai l'applicazione desktop.
- **Fix chirurgico proposto**: aggiungere su `MainWindow` un segnale `_quit_sig = pyqtSignal()` connesso a `self.close` / `QApplication.quit` (sul thread Qt) ed esporre `JarvisUI.quit()` che emette `self._win._quit_sig.emit()`.

---

### BUG-07 [P1] — `wait_for_api_key` busy-wait & blocco di 6 secondi alla chiusura anticipata

- **File e righe**: `ui.py:4925-4927`, `main.py:5438-5475`
- **Root Cause Analysis**:
  - `runner()` (`main.py:5438-5442`) esegue `ui.wait_for_api_key()` **prima** di creare `JarvisLive` e prima di assegnare `ui._jarvis = jarvis`.
  - `wait_for_api_key()` (`ui.py:4925-4927`) è un loop infinito `while not self._win._ready: time.sleep(0.1)` senza evento di stop né sincronizzazione.
  - Se l'utente chiude la finestra prima di completare la configurazione API key, `ui.root.mainloop()` esce, `getattr(ui, "_jarvis", None)` è `None` (`main.py:5459`), e `runner_thread.join(timeout=6.0)` (`main.py:5475`) **blocca l'uscita dell'app per 6 secondi** mentre il thread daemon continua a ciclare fino al termine del processo.
- **Impatto**: **Alto** — UX degradata in chiusura, thread non sincronizzato su `_win._ready`.
- **Fix chirurgico proposto**: sostituire `while not self._win._ready: time.sleep(0.1)` con `threading.Event` (`_ready_evt` e `_closing_evt` impostati in `closeEvent` / `_on_ready`), facendo uscire immediatamente `runner()` se la finestra è stata chiusa.

---

### BUG-08 [P1] — `restoreGeometry` unreachable dead code in `_load_saved_layout`

- **File e righe**: `ui.py:1673-1691`
- **Root Cause Analysis**:
  - In `MainWindow._load_saved_layout()` (`ui.py:1678-1683`):
    ```python
    if problems:
        self._log_sig.emit(f"UI: layout salvato anomalo ({', '.join(problems)}): uso il default")
        self.restore_layout()
        return
        self.restoreGeometry(data["geometry"])
    ```
  - `self.restoreGeometry(data["geometry"])` (riga `1682`) è indentato dentro `if problems:` **dopo** `return` (riga `1681`).
- **Impatto**: **Alto (Funzionale/UX)** — posizione e dimensione della finestra salvate in `config/ui_layout.json` non vengono mai ripristinate all'avvio.
- **Fix chirurgico proposto**: spostare `self.restoreGeometry(data["geometry"])` fuori dal blocco `if problems:` (stesso livello di `if not self.restoreState(...)` alla riga `1683`).

---

### BUG-09 [P1] — `viewer3d_screenshot` sempre in crash (`ValueError`) e `show_viewer3d` blocca il globo

- **File e righe**: `ui.py:4524-4538`, `ui.py:1854-1860, 1884-1885`, `core/viewer3d.py:17-35, 255-258`, `tests/test_viewer3d.py:378-395`
- **Root Cause Analysis**:
  1. `JarvisUI.viewer3d_screenshot()` (`ui.py:4531`) chiama `self.viewer3d_call("screenshot", [])` -> `build_call("screenshot", [])` (`core/viewer3d.py:255-258`). Tuttavia `"screenshot"` **non è in `ALLOWED`** (`core/viewer3d.py:17-35`), quindi `viewer3d_screenshot()` fallisce **sempre** al 100% con `ValueError: Unknown viewer function 'screenshot'.`. Il test `tests/test_viewer3d.py:378-395` non ha rilevato il bug perché invoca direttamente `_viewer3d_on_event` bypassando `viewer3d_screenshot()`.
  2. Inoltre in `MainWindow.viewer3d_call()` (`ui.py:1884-1885`), per `flyTo`, `addMarker`, `setFlights`, `loadModel` viene chiamato `self.show_viewer3d(True)`, ma `show_viewer3d(True)` (`ui.py:1856`) abortisce se `not self._viewer3d_models`: le operazioni sul globo (`fly_to`, `add_marker`, `load_live_flights`) senza un `.glb` caricato non aprono la vista 3D.
- **Impatto**: **Alto** — API pubblica `viewer3d_screenshot` inutilizzabile; operazioni globo 3D bloccate senza modello CAD/GLB caricato.
- **Fix chirurgico proposto**: aggiungere `"screenshot": 0` a `core/viewer3d.py:ALLOWED` (e gestirlo in `build_call`), e distinguere in `show_viewer3d` i comandi globo (`flyTo`/`addMarker`/`setFlights`) dal caricamento modelli `.glb`.

---

### BUG-10 [P1] — Wedge permanente della visione (`_vision_busy`) su errore invio o interruzione camera

- **File e righe**: `runtime/tool_dispatcher.py:543-576`, `runtime/audio_io.py:398-430`, `runtime/live_session.py:420-423`
- **Root Cause Analysis**:
  1. `_handle_screen_process` (`runtime/tool_dispatcher.py:551`) imposta `live._vision_busy = True`, eventuale `live._vision_cam_active = True`, e `live._pending_vision = (...)`.
  2. Al `turn_complete` successivo (`runtime/audio_io.py:398-429`), l'immagine viene inviata tramite `_send_live(...)`.
  3. **Path di blocco A (`413-414`)**: se `not sent`, `audio_io.py` ritorna `False, False` **senza resettare `live._vision_busy = False`** né `live._vision_cam_active = False`.
  4. **Path di blocco B (`415-422`)**: per `angle == "camera"`, al primo `turn_complete` `live._vision_close_pending` diventa `True` ma **`live._vision_busy` resta `True`** fino a un *secondo* `turn_complete`. Un barge-in dell'utente o un turno interrotto lascia `_vision_busy = True` e la webcam aperta finché l'intera sessione Live non riconnette (`live_session.py:423`).
- **Impatto**: **Alto** — tutte le chiamate successive a `screen_process` vengono rifiutate con `"Vision is still processing the previous request"`.
- **Fix chirurgico proposto**: resettare `live._vision_busy = False` in un `try...finally` / su `not sent` e immediatamente dopo l'invio dell'immagine camera (separando lo stato `_vision_close_pending` dal lock `_vision_busy`), più un timeout massimo su `_vision_last_time` (es. 30s) per auto-sblocco.

---

### BUG-11 [P1] — Thread `Scheduler` ucciso da eccezioni non catturate & replay duplicato su errore I/O

- **File e righe**: `core/scheduler.py:130-182`
- **Root Cause Analysis**:
  1. Il loop del thread `jarvis-scheduler` (`164-172`) protegge `self.run_due()` solo con `except (OSError, ValueError):` (riga `168`). Qualsiasi `TypeError`, `KeyError` (es. task privo di `interval_seconds` o `hour`), o `RuntimeError` fuori dal try/except della callback fa terminare silenziosamente il thread daemon per tutta la vita del processo.
  2. In `run_due()` (`136-156`), `self._callback(dict(task))` viene eseguito prima di `self._save(updated)`. Se la consegna riesce ma `self._save(updated)` fallisce (es. `PermissionError` su `os.replace` su Windows), `self._tasks` in memoria non viene aggiornato (`155`): al tick successivo (1 secondo dopo), lo stesso task `"once"` o `"daily"` risulta ancora scaduto e **viene rieseguito ogni secondo**.
  3. `self._wake.wait(1)` seguito da `self._wake.clear()` (`171-172`) ha una micro-race se `add()` chiama `self._wake.set()` tra `wait` e `clear`.
- **Impatto**: **Alto** — perdita silenziosa dei promemoria/briefing o spam ripetuto ogni secondo.
- **Fix chirurgico proposto**: estendere il catch del loop a `except Exception:` con logging; aggiornare/marcare in memoria o in `retry_after` i task già consegnati prima di `_save()` (o gestire l'errore `_save` evitando il replay immediato); usare `self._wake.clear()` prima di `run_due()`/`wait()`.

---

### BUG-12 [P1] — `ToolRouter` esclude `deck_pipeline` per richieste di presentazione

- **File e righe**: `core/tool_router.py:273-274, 391-408`, `tests/test_deck_pipeline.py:70-87`
- **Root Cause Analysis**:
  - `deck_pipeline` è elencato solo nel gruppo `"files"` (`core/tool_router.py:274`).
  - La regex del gruppo `"files"` (`273`) controlla `\bfile|cartell|folder|document|\bpdf|excel|\bword\b...`, **senza** parole chiave come `presentazion`, `slide`, `deck`, `pptx`, `powerpoint`, `pitch`.
  - Poiché `ToolRouter.mapped("deck_pipeline")` è `True` (`325-329`), `select()` esclude `deck_pipeline` quando nessuna regex fa match e ripiega su `BASE` (`21`).
- **Impatto**: **Alto** — il modello non riceve proprio la dichiarazione del tool `deck_pipeline` per richieste naturali in italiano/inglese (confermato dal test `xfail` in `tests/test_deck_pipeline.py:75-87`).
- **Fix chirurgico proposto**: dedicare un gruppo `"presentation"` in `core/tool_router.py` (`r"\bpresentazion|\bslide\b|\bdeck\b|\bpptx\b|powerpoint|\bpitch\b"`, tools `{"deck_pipeline", "web_search"}`).

---

### BUG-13 [P1] — `interface_studio` è un no-op silenzioso sull'HUD (`jarvis_hud.html`)

- **File e righe**: `actions/interface_studio.py:55-101`, `core/jarvis_hud.html`, `tests/test_interface_studio.py:149-175`
- **Root Cause Analysis**:
  - `interface_studio()` invia al bridge `hud_command` i comandi `"studio_edit_mode"`, `"studio_panel"`, `"studio_label"`, `"studio_board"`, `"studio_camera"`, `"studio_scene"`, `"studio_html"` e restituisce sempre `{"status": "done", ...}` (es. righe `60, 81, 101`).
  - La ricerca diretta su `core/jarvis_hud.html` mostra `studio_ in jarvis_hud.html: False`. Nel `switch` di `handleEvent` in `jarvis_hud.html` (`core/hud_bridge.py:385`: *"Unknown actions are ignored by the HUD"*), tutti i comandi `studio_*` vengono silenziosamente scartati.
- **Impatto**: **Alto** — il tool dichiara `"status": "done"` mentre sull'HUD non avviene alcuna modifica visibile (falso successo).
- **Fix chirurgico proposto**: implementare gli handler `studio_*` nel JS dell'HUD con CSP/sandbox coerenti ai test in `tests/test_interface_studio.py:162-175`, oppure restituire `outcome.failed`/`unverified` finché l'HUD non conferma l'esecuzione.

---

## 4. Catalogo Bug e Rischi di Difetto (P2 / P3)

### 4.1 Bug di Affidabilità, Protocollo e Concorrenza (P2)

| ID | File:Riga | Descrizione & Causa Tecnica | Impatto | Fix Proposto |
|---|---|---|---|---|
| **BUG-14** | `core/outcome.py`, `capabilities/contracts.py:44-62`, `core/tool_server.py:149-151`, `runtime/tool_dispatcher.py:480,503,906,921-925`, `core/action_loader.py:544,674` | **Divergenza a 3 vie sul protocollo `outcome` & falsi successi**: convivono stringhe `status=...` (`core/outcome.py`, usate da `hud_control`, `n8n_bridge`), `ToolReply` (`capabilities/contracts.py`, non collegato al runtime), e stringhe/dict legacy (`open_app`, `file_processor`, `interface_studio`). `core/tool_server.py:150` registra `outcome="done"` e HTTP `200` anche quando il tool restituisce `"status=failed ..."` o `"Errore: ..."`. `tool_dispatcher.py` (`480, 503, 540, 607, ..., 906`) e `action_loader.py` (`544, 674`) convertono `None`/`""` in `"Done."` o `"Opened ..."`, violando esplicitamente la regola di `core/outcome.py:13-33`. | Il modello e l'audit log ricevono successi falsi o stati inconsistenti tra n8n/outbox e azioni locali. | Introdurre un parser/normalizzatore `outcome.parse_result()` in `tool_server.py`, `action_loader.py` e `tool_dispatcher.py` per propagare `failed`/`unverified` reali e non fabbricare `"Done."`/`"Opened ..."`. |
| **BUG-15** | `main.py:1543-1588, 2481-2483, 2542, 2552, 2554, 2608, 2644`, `runtime/command_queue.py:249-260, 308-311` | **Race `_set_task_idle` senza `task_id` & bypass FIFO**: in `_process_text_command` diverse chiamate a `self._set_task_idle(...)` omettono `task_id` (a differenza di `_set_task_idle_for_command`). Se il watchdog rilascia un comando bloccato (`command_queue.py:253`) e il comando successivo parte, la chiusura ritardata del primo (o `live_session.py:454`) può settare `_command_idle_event` prematuramente. Inoltre `tour_stop` (`main.py:2481-2483`) bypassa `_command_fifo` eseguendo `_process_text_command` sul thread chiamante. | Sblocco anticipato della coda comandi e interferenza tra task concorrenti. | Passare sempre `task_id` a `_set_task_idle_for_command` e instradare anche `tour_stop` tramite azione dedicata thread-safe. |
| **BUG-16** | `actions/browser_control.py:489-493, 562-593` | **`_BrowserSession` leak thread/loop & riuso `id(page)`**: `close()` (`578-580`) chiude context e Playwright ma non chiama `self._loop.call_soon_threadsafe(self._loop.stop)` né `self._thread.join()`, lasciando vivo `BrowserThread-*` per sempre; `run()` (`572-576`) non cancella `future` su `TimeoutError`; se `_async_init()` fallisce, `self._ready.set()` non viene mai chiamato bloccando `start()` per 20s; `_watched_pages` salva `id(page)` soggetto a collisione di indirizzo memoria dopo GC di una tab chiusa. | Leak progressivo di thread e loop asyncio; listener diagnostici mancanti su nuove tab; attesa di 20s su errore avvio Playwright. | Fermare `_loop`, azzerare `self._loop`, fare `join()` in `close()`; mettere `self._ready.set()` in `finally` di `_run_loop` salvando l'errore; usare `WeakSet` al posto di `set[int]`. |
| **BUG-17** | `core/mcp_transport.py:249-251, 289` | **`HttpMcpInvoker` circuit breaker bypass & crash error non-dict**: in `_post()` (`249-251`), se `_decode(response)` solleva `McpTransportError` (JSON malformato o SSE vuoto su HTTP `200`), `_breaker.record_failure()` **non viene chiamato**; in `_rpc()` (`289`), `reply["error"].get(...)` lancia `AttributeError` se `reply["error"]` è una stringa/numero anziché `dict`. | Un endpoint MCP guasto che risponde `200` con payload corrotto non apre mai il circuit breaker; errori JSON-RPC non-oggetto producono `AttributeError`. | Catturare `McpTransportError` da `_decode` registrando `record_failure`; verificare `isinstance(err, dict)` in `_rpc()`. |
| **BUG-18** | `dashboard/server.py:909-916, 1004-1011, 1109-1110` | **Upload TOCTOU race, `ws_ep` post-errore, redirector cieco**: `upload_file` verifica `while dest.exists():` (`910`) e poi apre con `open(dest, "wb")` (`916`) senza `O_EXCL`/`"xb"`, esponendo a sovrascrittura su upload concorrenti; in `ws_ep` (`1005-1011`), un errore in `send_json` durante il replay history fa `break` ed entra comunque in `receive_json()`; `_serve_redirector` (`1110`) gira in task async separato e se porta `8000` è occupata termina senza valorizzare `self._bind_error`. | Corruzione file caricati concorrenti; diagnostica dashboard HTTP→HTTPS mancante su conflitto porta `8000`. | Usare apertura atomica con `open(..., "xb")` e retry sul suffisso; chiudere/uscire da `ws_ep` se il replay fallisce; fare probe della porta redirector prima del spawn. |
| **BUG-19** | `ui.py:1950-1985`, `core/memory_store.py:93-99` | **Race multi-thread camera & leak handle OpenCV/SQLite**: `start_camera_stream` avvia thread `cam-stream` senza verificare se uno precedente è ancora attivo e `cap.release()` (`1984`) non è in `finally:`. In `MemoryStore._connection` (`core/memory_store.py:93-99`), se `PRAGMA journal_mode = WAL` (`94`) solleva `sqlite3.Error`, `connection` non viene chiusa prima di uscire. | Fallimento apertura webcam su DirectShow e leak file descriptor SQLite/VideoCapture. | Proteggere `cap.release()` in `try...finally` e serializzare avvio/stop thread camera; chiudere `connection` in `except:` prima di creare `_PooledConnection`. |
| **BUG-20** | `main.py:3909-3912` | **Troncamento `_local_messages` orfanizza messaggi `tool`**: `self._local_messages[1:][-40:]` taglia arbitrariamente a indice fisso potendo lasciare un messaggio `role: "tool"` all'inizio della finestra privo del rispettivo turno `assistant` con `tool_calls`. | Errori 400/template nei backend Ollama / OpenAI-compatible in sessioni locali lunghe. | Avanzare l'indice di inizio finestra finché il primo messaggio post-system non è `role == "user"`. |
| **BUG-21** | Multipli (163 `silent_except_pass`, 19 `B904`) | **Error handling silenzioso & catene eccezioni perse**: dettagliato nella Sezione 5. | Mascheramento guasti runtime e perdita `traceback.__cause__`. | Sostituire `except Exception: pass` critici con logging rate-limited e usare `raise ... from exc`. |

### 4.2 Bug di Tooling, Qualità e Configurazione (P3)

- **BUG-22 [P3] — `mypy` assente in `.venv` e CI; gate `ruff` incompleto**:
  - `pyproject.toml:125-139` dichiara il controllo `mypy` su 9 package, ma `.venv` non ha `mypy` e `.github/workflows/quality-tests.yml` lo omette; inoltre `ruff` in CI controlla solo 5 regole (`F821,B023,RUF006,S108,S602`), lasciando fuori `B904`, `B008`, `F841`, `B027`, `B017`, `SIM115`.
- **BUG-23 [P3] — `CallbackHTTPServer.allow_reuse_address = True` su Windows & timeout OAuth silenzioso**:
  - `core/oauth_flow.py:598-599`: `allow_reuse_address = True` su Windows attiva `SO_REUSEADDR` (rischio collisione bind su porte dual-stack, comportamento opposto a quanto correttamente evitato in `dashboard/server.py:1132-1134`). Inoltre alla riga `725-728`, allo scadere di `completed.wait(timeout)`, `stop_server()` chiude il server senza invocare `on_error(...)`.
- **BUG-24 [P3] — Codice morto / bug minori da `ruff`**:
  - `actions/code_helper.py:672`: `_image_to_base64(screenshot_path)` eseguito inutilmente (variabile `image_base64` mai letta, `F841`).
  - `core/tool_server.py:91, 101, 117`: `self.path` non normalizzato con `urlsplit(self.path).path` (eventuali query string provocano `404`).

---

## 5. Deep-Dive: Gestione Errori, `silent_except_pass` (163) e Ponte PyQt6 ↔ `asyncio`

### 5.1 Classificazione delle 163 `silent_except_pass` in produzione

La scansione AST ha individuato **163** blocchi `except ...: pass` (0 bare `except:`). Non tutti sono difetti: vanno distinti in 3 fasce:

1. **Pericolosi (da correggere — nascondono bug logici o errori di I/O/dispatch)**:
   - `core/n8n_outbox.py:165` (`self._on_event(text)`) e `core/n8n_outbox.py:180` (`self.poll_once()`): qualsiasi errore della UI o del loop di polling viene ingoiato senza log né contatore audit, rendendo invisibile un crash dell'outbox n8n.
   - `actions/browser_control.py:210, 233, 586, 591, 851, 864, 1236`: silenziamento di `Exception` in lookup registro Windows, chiusura Playwright (`_async_close`), e `smart_click` (rende indistinguibile "elemento non trovato" da "browser crashato / loop chiuso").
   - `memory/config_manager.py:98, 129, 177` e `memory/memory_manager.py:176`: fallimenti di migrazione DPAPI o lettura config mascherati senza warning.
   - `dashboard/server.py:970` (`list_files`) e `1087` (`_maybe_ensure_certs`): errori su filesystem uploads o caricamento TLS ingoiati senza trace.
   - `ui.py:1965` (lettura `camera_index`), `ui.py:4718` (`set_audio_level`): se `hud.set_audio_level` rompe, il problema non compare mai nei log.
2. **Accettabili / Difensivi con eccezione stretta (migliorabili con `contextlib.suppress`)**:
   - `main.py:5445` (`CancelledError`), `main.py:5455` (`KeyboardInterrupt`), `core/hud_bridge.py:230` (`BrokenPipeError, ConnectionResetError, OSError` su SSE), `core/coder_agent.py:208` (`BrokenPipeError`), `core/plugin_sandbox.py:212` (`BrokenPipeError`), `core/idea_incubator.py:231` (`FileNotFoundError`), `dashboard/server.py:882, 884` (`QueueFull`, `WebSocketDisconnect`).
3. **Catene di eccezioni interrotte (`B904`, 19 occorrenze)**:
   - `core/llm_client.py` (13 occorrenze: righe `280, 317, 322, 325, 328, 364, 369, 476, 481, 483, 485, 576, 581, 583, 586`) convertono errori `requests`/HTTP in `RuntimeError(...)` senza `from exc`, distruggendo la causa originale nei traceback. Idem `actions/n8n_bridge.py:63`.

### 5.2 Architettura del Ponte PyQt6 ↔ `asyncio` ↔ Worker Thread (Punti di Rottura)

```mermaid
flowchart LR
    QT["Thread GUI PyQt6<br/>ui.py (QApplication.exec)"]
    FIFO["Thread FIFO<br/>jarvis-command-fifo / item"]
    LOOP["Thread Runner<br/>asyncio.run (main.py:5444)"]
    PW["Playwright Executor<br/>max_workers=1"]
    AUDIO["Audio / Vision<br/>runtime/audio_io.py"]

    QT -- "on_text_command" --> FIFO
    FIFO -- "run_coroutine_threadsafe" --> LOOP
    LOOP -- "BUG-05: chiamata diretta senza Signal" --> QT
    LOOP -- "BUG-06: JarvisUI senza .quit()/.close()" --> QT
    QT -- "BUG-03: closeEvent senza timeout" --> PW
    QT -- "BUG-07: join(6s) vs wait_for_api_key()" --> LOOP
    LOOP -- "BUG-10: _vision_busy non resettato su !sent" --> AUDIO
    FIFO -- "BUG-15: _set_task_idle senza task_id" --> LOOP
```

---

## 6. Checklist Operativa di Remediation (per LLM / Tracking)

> Sezione strutturata come checklist tracciabile secondo le regole dei prompt `Root Cause Analysis` (`TODO_rca`), `Bug Risk Analyst` (`TODO_bug-risk-analyst`) ed `Error Handler` (`TODO_error-handler`), consolidata in questo report nel rispetto del vincolo di sola scrittura in `docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/`.

### `TODO_rca` — Investigazione & Chiusura Root Cause
- [ ] **[BUG-01 / P0]** Aggiungere gate di conferma path-bound per `file_processor(action="run")` in `actions/file_processor.py:477`, `main.py:3432` e `runtime/tool_dispatcher.py:422`; usare `sys.executable`; riattivare i test in `tests/test_file_processor.py`.
- [ ] **[BUG-02 / P0]** Evitare che `memory/memory_manager.py:112-127` restituisca `_empty_memory()` quando `long_term.json` esiste ma fallisce lettura/JSON; salvare backup `.corrupt` e bloccare `update_memory()` (`236-244`).
- [ ] **[BUG-03 / P0]** Introdurre lock e timeout esplicito in `BrowserAutomation.close()` (`core/browser_automation.py:696-704`) per non bloccare `MainWindow.closeEvent()` (`ui.py:2544`).
- [ ] **[BUG-04 / P1]** Drenare in modo bounded il body HTTP in `HudBridge.Handler.do_POST` (`core/hud_bridge.py:238-247`) e `core/tool_server.py:115-122` prima di rispondere con `403`/`401`/`400` per eliminare `WinError 10053`.
- [ ] **[BUG-06 / P1]** Esporre `JarvisUI.quit()` con `pyqtSignal` su `MainWindow` in `ui.py` così che `runtime/tool_dispatcher.py:722` termini effettivamente `QApplication.exec()`.
- [ ] **[BUG-08 / P1]** Spostare `self.restoreGeometry(data["geometry"])` (`ui.py:1682`) fuori dal blocco `if problems:` dopo `return`.
- [ ] **[BUG-09 / P1]** Aggiungere `"screenshot": 0` a `core/viewer3d.py:ALLOWED` e gestire `show_viewer3d(True)` per i comandi globo senza modello `.glb` (`ui.py:1856, 4531`).
- [ ] **[BUG-12 / P1]** Aggiungere il gruppo `presentation` per `deck_pipeline` in `core/tool_router.py` e rimuovere `xfail` in `tests/test_deck_pipeline.py:70`.
- [ ] **[BUG-13 / P1]** Implementare gli handler `studio_*` in `core/jarvis_hud.html` (o marcare `unverified`/`failed` in `actions/interface_studio.py`) e rimuovere `xfail` in `tests/test_interface_studio.py:149`.

### `TODO_bug-risk-analyst` — Race Condition, Lifecycle & State Machine
- [ ] **[BUG-05 / P1]** Convertire `notify_phone_connected` (`ui.py:3883, 4721`) e `muted.setter` (`ui.py:4552`) a `pyqtSignal`.
- [ ] **[BUG-07 / P1]** Sostituire polling `while not self._win._ready` (`ui.py:4926`) con `threading.Event` sbloccato anche in `closeEvent`.
- [ ] **[BUG-10 / P1]** Garantire reset di `live._vision_busy` e `live._vision_cam_active` in `runtime/audio_io.py:413-422` su `not sent` / interruzioni e timeout di sicurezza.
- [ ] **[BUG-11 / P1]** Estendere `except Exception:` nel loop `Scheduler` (`core/scheduler.py:168`) ed evitare il replay ogni 1s se `_save()` fallisce (`140-156`).
- [ ] **[BUG-15 / P2]** Propagare sempre `task_id` in `_process_text_command` (`main.py:2542-2644`) verso `_set_task_idle_for_command` e instradare `tour_stop` in modo thread-safe.
- [ ] **[BUG-16 / P2]** Fermare `_loop` e joinare `_thread` in `_BrowserSession.close()` (`actions/browser_control.py:578`); sostituire `set[int]` con `WeakSet` in `_watched_pages` (`477`).
- [ ] **[BUG-18 / P2]** Usare apertura esclusiva `"xb"` in `dashboard/server.py:916` e propagare errore bind del redirector `8000` (`1110`).
- [ ] **[BUG-19 / P2]** Proteggere `cap.release()` in `finally:` in `ui.py:1984` e chiudere `connection` in `core/memory_store.py:93-95` su errore `PRAGMA`.
- [ ] **[BUG-20 / P2]** Allineare il troncamento `self._local_messages[1:][-40:]` (`main.py:3909-3912`) al primo turno `role == "user"`.

### `TODO_error-handler` — Contratti, Logging, Observability & Static Gate
- [ ] **[BUG-14 / P2]** Unificare il parsing `outcome` (`core/outcome.py`) in `core/tool_server.py:150`, `core/action_loader.py:544` e `runtime/tool_dispatcher.py:889-925`, eliminando i fallback `"Done."`/`"Opened ..."`.
- [ ] **[BUG-17 / P2]** Contabilizzare `McpTransportError` da `_decode()` nel `CircuitBreaker` (`core/mcp_transport.py:249`) e validare `isinstance(reply["error"], dict)` (`289`).
- [ ] **[BUG-21 / P2]** Aggiungere logging strutturato nei `silent_except_pass` critici (`core/n8n_outbox.py:165,180`, `actions/browser_control.py:586,591`, `dashboard/server.py:970,1087`, `ui.py:1965,4718`) e correggere i 19 `B904` (`raise ... from exc`).
- [ ] **[BUG-22 / P3]** Installare `mypy` nei dev-deps/CI ed estendere il gate `ruff` CI con `B904,B017,B027,F841,SIM115`.
- [ ] **[BUG-23 / P3]** Disabilitare `allow_reuse_address` su `CallbackHTTPServer` (`core/oauth_flow.py:598`) su Windows e notificare `on_error` su timeout.
- [ ] **[BUG-24 / P3]** Rimuovere il calcolo morto `image_base64` (`actions/code_helper.py:672`) e normalizzare `urlsplit(self.path).path` in `core/tool_server.py:91,101,117`.

---

## 7. Sezione `DA VALIDARE LIVE`

Le seguenti verifiche non possono essere provate staticamente né tramite i test unitari mockati attuali e richiedono esecuzione controllata in ambiente reale:

1. **`DA VALIDARE LIVE` — Riproduzione race WinError 10053 su `HudBridge` (`BUG-04`)**: verificare sotto carico reale con client Chromium/QWebEngineView connesso via SSE (`/events`) e chiamate `POST /api/chat` non autorizzate ripetute.
2. **`DA VALIDARE LIVE` — Violazioni PyQt6 cross-thread (`BUG-05`, `BUG-06`, `BUG-07`)**: verificare con GUI reale (`QT_QPA_PLATFORM` non offscreen) la connessione da smartphone (`notify_phone_connected`), il toggle `ui.muted = True` da tool thread, la chiusura tramite `shutdown_jarvis` e la chiusura anticipata della finestra durante il dialog API key.
3. **`DA VALIDARE LIVE` — Deadlock `BrowserAutomation.close()` & `_BrowserSession` (`BUG-03`, `BUG-16`)**: chiudere la finestra Qt mentre Playwright reale è fermo su una navigazione lenta o timeout 10s su rete reale.
4. **`DA VALIDARE LIVE` — Wedge `_vision_busy` con microfono/camera/Gemini Live reali (`BUG-10`)**: interrompere tramite barge-in vocale una richiesta `screen_process(angle="camera")` tra la cattura e il secondo `turn_complete`.
5. **`DA VALIDARE LIVE` — `viewer3d` e `interface_studio` (`BUG-09`, `BUG-13`)**: testare `viewer3d_screenshot()` e comandi globo senza modello `.glb` con `QWebEngineView` WebGL reale, nonché l'eventuale risposta dell'HUD reale ai comandi `studio_*`.
6. **`DA VALIDARE LIVE` — `n8n_bridge` / `OutboxPoller` (`BUG-14`, `BUG-21`)**: verificare contro un'istanza n8n Cloud/self-hosted reale la gestione di risposte non-JSON, redirect `3xx` (`follow_redirects=False`) e latenze >15s.

---

## 8. Raccomandazioni Prioritarie per il Master Report

1. **Priorità Immediata (Blocco Sicurezza & Integrità Dati — P0)**:
   - Mettere in sicurezza `actions/file_processor.py` (`action="run"`) bloccando l'esecuzione Python senza conferma legata al path (**BUG-01**).
   - Eliminare la sovrascrittura distruttiva in `memory/memory_manager.py` su errori di `load_memory()` (**BUG-02**).
   - Rendere non-bloccante `BrowserAutomation.close()` sul thread GUI Qt (**BUG-03**).
2. **Stabilizzazione Suite Test, Qt Lifecycle & Vision/Scheduler (Sprint 1 — P1)**:
   - Risolvere il failure CI/pytest `WinError 10053` drenando i POST rifiutati in `core/hud_bridge.py` e `core/tool_server.py` (**BUG-04**).
   - Completare la signal-safety su `JarvisUI` (`notify_phone_connected`, `muted`, `quit()`, `wait_for_api_key` con `Event`) e ripristinare `restoreGeometry` (**BUG-05, BUG-06, BUG-07, BUG-08**).
   - Eliminare i 3 bug silenziati dai test `xfail` (`deck_pipeline` in `ToolRouter`, `interface_studio` in `jarvis_hud.html`, `file_processor`) e riparare `viewer3d_screenshot`, `_vision_busy` e `Scheduler` (**BUG-09..13**).
3. **Unificazione Contratti & Gate Statici (Sprint 2 — P2/P3)**:
   - Adottare `core.outcome` / `ToolReply` in `tool_dispatcher.py`, `action_loader.py` e `tool_server.py` eliminando i falsi `"Done."` (**BUG-14**).
   - Abilitare `mypy` in `.venv` e CI come da `pyproject.toml`, e promuovere in CI le regole `ruff` `B904,B017,B027,F841,SIM115` (**BUG-21, BUG-22**).
