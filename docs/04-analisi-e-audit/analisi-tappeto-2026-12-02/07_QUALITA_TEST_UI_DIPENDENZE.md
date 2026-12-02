# 07 — Audit Qualità, Test, UI/UX & Dipendenze (JARVIS VII)

- **Data analisi**: `2026-12-02`
- **Repository**: `C:\Users\PC\Downloads\jarvis-vii-app`
- **Ruolo specialista**: QA, UI & Dependency Auditor (`track_07`)
- **Metodologia e Prompt di riferimento (`my-prompt-library/prompts.csv`)**:
  - Row `1411` — `Quality Engineering Agent Role` (`for_devs=TRUE`)
  - Row `1412` — `Test Analyzer Agent Role` (`for_devs=TRUE`)
  - Row `1403` — `UI Architect Agent Role` (`for_devs=FALSE`)
  - Row `1417` — `Dependency Manager Agent Role` (`for_devs=TRUE`)
- **Fonti verificate direttamente**: [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md), `.github/workflows/quality-tests.yml`, `.github/workflows/build-sidecars.yml`, `pyproject.toml`, `requirements.txt`, `requirements-3d.txt`, `requirements-optional.txt`, `assets/viewer3d/package.json`, `gods-eye-view-main/_gev-clone/package.json`, `ui.py`, `ui_components/*`, `core/hud_bridge.py`, `core/jarvis_hud.html`, `core/avatar.py`, `core/viseme.py`, `core/ui_panels.py`, `core/viewer3d.py`, `actions/viewer_3d.py`, `dashboard/server.py`, `dashboard/static/{app,login}.html`, `jarvis-hud-react/dist/index.html`, `docs/MODULE_TRIAGE.md`, e scansione sistematica dei `222` file in `tests/`.

---

## Executive Summary

Il repository **JARVIS VII** dispone di una base di test estesa (`222` file Python, `2.046` funzioni `test_*`) e di importanti miglioramenti recenti di hardening (Phase 3/4/5), ma l'audit evidenzia una **falsa confidenza strutturale**: **il 74,3% dei file di test (`165/222`) fa affidamento su mock/monkeypatch**, **il 26,6% dei moduli di produzione non-`__init__` (`105/394`) non ha alcun import diretto nei test**, e **i gate CI escludono proprio le superfici più fragili** (`--ignore=tests/test_viewer3d.py`, `ruff` limitato a 5 regole su 824 errori reali, `mypy` assente). Sul fronte **UI/Frontend**, coesistono 5 superfici distinte con una separazione parziale e con **`jarvis-hud-react/` ridotto a un artefatto `dist/` privo di sorgenti**.

### Riepilogo Finding per Severità

| Severità | Conteggio | Sintesi dei Finding Principali |
|---|---:|---|
| **P0 — Critico** | **3** | 1) Suite locale rotta (`test_a01_hud_bridge_enforces_ephemeral_token` fallisce con `WinError 10053` per socket teardown in `HudBridge.do_POST`) + `test_viewer3d.py` ignorato in CI; 2) `JarvisUI.viewer3d_screenshot()` rotto a runtime (`"screenshot"` assente in `core/viewer3d.py:ALLOWED`, mascherato da test stub); 3) `jarvis-hud-react/` privo di `src/`, `package.json` e toolchain di build/test (solo `dist/` e `node_modules/`). |
| **P1 — Alto** | **7** | 1) `105/394` moduli di produzione senza import diretto nei test (inclusi `ui_components/`, `runtime/audio_io.py`, `runtime/command_queue.py`, `core/avatar.py`, `core/viseme.py`); 2) Mock-only blind spots su n8n, voce/audio, browser/screen, GPU 3D e UI dialog; 3) Avatar olografico/lip-sync scollegati (`core/viseme.py` orfano, `push_visemes` inesistente, `HoloAvatar.glance()` mai chiamato, nessun toggle UI per `hud_style`); 4) Dead code e bug in `ui.py` (`restoreGeometry` irraggiungibile a riga `1682`, titolo hardcoded a riga `4101`, write non atomico su `api_keys.json` a riga `4133`); 5) Dipendenze esterne CDN non pinned/senza SRI in `core/jarvis_hud.html:7,214` + dipendenza da `mira-humanoid.vercel.app`; 6) CI gate inefficaci (`ruff` 5 regole vs 824 violazioni, `mypy` non installato/non eseguito, `pytest.ini` rimosso ma ancora referenziato in `build-sidecars.yml`, drift Python 3.11 vs 3.13); 7) `35/48` dipendenze Python non pinnate e disallineamento tra `pyproject.toml` e `requirements.txt`. |
| **P2 — Medio** | **5** | 1) `4` test `@pytest.mark.xfail` (`pre_existing`) e `20` `skip` sparsi su `9` file; 2) Accessibilità incompleta (`setAccessibleName` solo in 2 punti di `ui.py`, zero `setTabOrder`, `user-scalable=no` in `dashboard/static/login.html:5`, `CustomizeOverlay` a dimensione fissa `420x740`); 3) `retheme_all_widgets()` parziale (ignora hex hardcoded nei dialog, CSS vars in `jarvis_hud.html` e `dashboard`); 4) `assets/viewer3d/package.json` escluso da `npm audit` in CI; 5) Timer UI sempre attivi (`HudCanvas._tmr` a 60 Hz anche sotto `QWebEngineView`, `FileDropZone._anim_tmr` a `40 ms`). |
| **P3 — Basso** | **2** | 1) Debito lint `ruff` di `824` violazioni + `35` `except Exception` in `ui.py` (nota: `ui.py:1604` segnalato dall'AST come `exec` è falso positivo su `QMenu.exec`); 2) `49` `DeprecationWarning` NumPy 2.5 in `skimage.measure._marching_cubes_lewiner` durante `tests/test_local_3d_gen.py`. |

---

## 1. Quality Engineering & Test Gap Analysis

### 1.1 Stato Quantitativo della Test Suite (`tests/`)

Dall'analisi diretta dei `222` file Python in `tests/` e della telemetria in [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md#L339-L428):

| Metrica | Valore Osservato | Note / Riferimenti |
|---|---:|---|
| File di test (`.py`) | **222** | `791.708` LOC totali in `tests/` (inclusi `.html`, `.json`) |
| Funzioni `test_*` (sync + async) | **2.046** | Nessun file `test_*.py` vuoto (`0` file con 0 test) |
| Esito ultima run `pytest` (telemetria) | **Exit code `1`** | `1 FAILED`: `tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token` |
| File con `monkeypatch` / `unittest.mock` | **165 / 222 (74,3%)** | Dipendenza prevalente da stub in-process |
| File con marker `live` | **3** | `test_agent_loop_live.py`, `test_computer_use_live.py`, `test_startup.py` (altri citano `live` in docstring/commenti) |
| Test `@pytest.mark.xfail` (`pre_existing`) | **4** (in 3 file) | `test_deck_pipeline.py:71`, `test_file_processor.py:18,35`, `test_interface_studio.py:150` |
| Istanze `pytest.skip` / `@pytest.mark.skip*` | **20** (in 9 file) | Es. `test_viewer3d.py:15,157,543`, `test_ui_panels.py:114,116`, `test_sidecar_smoke.py` |
| File con `QApplication` | **14** | Tutti eseguiti con `QT_QPA_PLATFORM=offscreen` (`tests/conftest.py:13`) |
| File con `FastAPI TestClient` | **4** | Inclusi `test_audit_remediation.py`, `test_phase4_remediation.py`, `test_server.py` |

### 1.2 Root Cause del Fallimento Corrente (`P0`)

- **`tests/test_audit_remediation.py:177-221`** (`test_a01_hud_bridge_enforces_ephemeral_token`) fallisce a riga `205` su `POST /api/chat` con `ConnectionAbortedError: [WinError 10053] Connessione interrotta dal software del computer host` ([00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md#L382-L413)).
- **Causa nel codice di produzione** (`core/hud_bridge.py:236-239`): `Handler.do_POST()` esegue `return self.send_error(403)` immediatamente quando `!self._api_authorized()` **senza drenare i `Content-Length` byte dal socket** (`self.rfile`). Su Windows/Winsock, chiudere la connessione TCP con dati ancora nel buffer di ricezione genera un `RST` che fa fallire `urllib.request.urlopen()` prima che legga lo status `403`, rendendo il test non deterministico/rosso su Windows (mentre `GET /api/tasks` a riga `194`, privo di body, supera il controllo).

### 1.3 Bug Runtime P0 Mascherato dai Test: `JarvisUI.viewer3d_screenshot()`

- **`ui.py:4524-4538`** definisce `JarvisUI.viewer3d_screenshot()`, che a riga `4531` chiama `self.viewer3d_call("screenshot", [])`.
- **`ui.py:4510-4514`** (`viewer3d_call`) delega la validazione a `core.viewer3d.build_call(function, args)`.
- **`core/viewer3d.py:17-35`** definisce la whitelist `ALLOWED`, nella quale **`"screenshot"` NON esiste** (`build_call("screenshot", [])` solleva `ValueError("Unknown viewer function 'screenshot'.")` a riga `258`). Anche `actions/viewer_3d.py:7-14` (`_MODES`) non espone alcun mode `screenshot`.
- **Perché non è stato intercettato**: `tests/test_viewer3d.py:378-395` (`test_screenshot_event_completes_waiter_and_reports_saved_path`) costruisce uno stub `SimpleNamespace(_viewer3d_shot=shot)` e invoca direttamente `MainWindow._viewer3d_on_event(window, "screenshot", ...)` mockando `save_screenshot`, **senza mai chiamare `JarvisUI.viewer3d_screenshot()`**. In più, `.github/workflows/quality-tests.yml:40` esclude l'intero file con `--ignore=tests/test_viewer3d.py`.

### 1.4 Analisi dei Test `xfail` (`pre_existing`) e `skip` (`P2`)

| File:Riga | Tipo | Causa Verificata | Rischio |
|---|---|---|---|
| [test_deck_pipeline.py:70-88](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_deck_pipeline.py#L70-L88) | `xfail` (`pre_existing`) | `ToolRouter.select_for_request()` non seleziona `deck_pipeline` e `web_search` per `"Prepara una presentazione per gli investitori..."` | Regressione silenziosa sul routing automatico delle presentazioni (`JARVIS_TOOL_ROUTING=1`) |
| [test_file_processor.py:17-31](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_file_processor.py#L17-L31) | `xfail` (`pre_existing`) | Mock `subprocess.run` incompatibile con la firma/chiamata attuale di `file_processor(..., action="run")` | Contratto di conferma esecuzione script non più coperto |
| [test_file_processor.py:34-88](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_file_processor.py#L34-L88) | `xfail` (`pre_existing`) | Flusso di conferma host in `JarvisLive._execute_tool` disallineato dal test (`Ask the user for explicit confirmation`) | Rischio regressione su validazione path script dopo approvazione |
| [test_interface_studio.py:149-175](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_interface_studio.py#L149-L175) | `xfail` (`pre_existing`) | `core/jarvis_hud.html` non contiene nessuno dei 7 handler `case"studio_*"` attesi da `actions/interface_studio.py` | L'intera azione `interface_studio` (`risk_class="write"`) emette comandi verso l'HUD che vengono ignorati dal `default: break` di `handleCommand` (`core/jarvis_hud.html:562-572`) |
| [test_viewer3d.py:15-19](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_viewer3d.py#L15-L19), [test_ui_panels.py:113-118](file:///C:/Users/PC/Downloads/jarvis-vii-app/tests/test_ui_panels.py#L113-L118) | `skip` in CI / `offscreen` | `QWebEngineView` crasha su `windows-latest` con access violation/stack overflow | Tutta l'integrazione reale QtWebEngine (`viewer3d`, `_HudBrowserPage`, `_GEVWebEnginePage`) è non testata in CI |

### 1.5 Mappa dei Moduli di Produzione Senza Copertura Diretta (`105 / 394`)

La scansione AST/regex degli import in `tests/` rispetto ai `394` moduli `.py` non-`__init__` di produzione mostra **105 moduli mai importati direttamente nei test**:

| Package | Moduli senza import diretto | Esempi Critici per Rischio (`Critical` / `High`) |
|---|---:|---|
| `ui_components/` | **5 / 5 (100%)** | `connections_dialog.py`, `hud_host.py`, `overlays.py`, `settings_dialog.py`, `theme.py` (coperti solo marginalmente tramite `ui.py`) |
| `runtime/` | **2 / 4 (50%)** | `runtime/audio_io.py` (674 LOC, 192 branch AST, gestione microfono/output), `runtime/command_queue.py` (328 LOC) |
| `providers/` | **2 / 12 (17%)** | `providers/stt_whisper.py`, `providers/tts_elevenlabs.py` |
| `core/` | **22 / 180 (12%)** | `core/avatar.py`, `core/avatar_mesh.py`, `core/viseme.py`, `core/hw_metrics.py`, `core/undo.py`, `core/llm_client.py`, `core/ollama_adapter.py`, `core/deepseek_adapter.py`, `core/openai_compat_adapter.py`, `core/sqlite_utils.py`, `core/telemetry.py`, `core/widget_renderers.py`, `core/hotkey.py`, `core/_plugin_sandbox_worker.py` |
| `actions/` | **52 / 142 (37%)** | `actions/game_updater.py` (1129 LOC, 271 branch), `actions/computer_control.py`, `actions/computer_use.py`, `actions/use_skill.py`, `actions/task_runner_start.py`, `actions/task_runner_cancel.py`, `actions/task_runner_status.py`, `actions/proxy_launcher.py`, `actions/idea_*.py`, `actions/check_firewall.py`, `actions/list_open_ports.py` |
| `plugins/` | **16 / 24 (67%)** | `plugins/calendar_agenda.py`, `plugins/smart_device_control.py`, `plugins/spotify_music_control.py`, `plugins/kasa_smart_home.py`, `plugins/llm_api_bridge.py`, `plugins/pomodoro_timer.py` (testato solo via `registry.run` sandbox in `test_phase4_remediation.py`) |
| `agents/`, `capabilities/`, `orchestrator/`, `server/` | **6** | `agents/debugger_agent.py`, `agents/research_agent.py`, `agents/supervisor_agent.py`, `capabilities/computer.py`, `orchestrator/conversation.py`, `server/health.py` |

### 1.6 Catalogo "Mock-Only Blind Spots"

1. **n8n Bridge & Outbox (`tests/test_n8n_bridge.py`, `tests/test_n8n_outbox.py`)**: entrambi dichiarano esplicitamente nei docstring `"The webhook is mocked — no network, no real n8n"` (`test_n8n_bridge.py:1-2`, `test_n8n_outbox.py:1-2`). Sostituiscono `httpx.Client` con `FakeClient` e iniettano `http_post` fittizi: nessuna verifica su payload reali n8n Cloud/self-hosted, header TLS, timeout reali, paginazione o replay outbox dopo riavvio.
2. **Voce Locale, Audio I/O & Full-Duplex (`tests/test_voice_turn_controls.py`, `tests/test_stt.py`, `tests/test_audio_output*.py`)**: `runtime/audio_io.py` non è importato nei test; `test_voice_turn_controls.py:56-60` rimpiazza `sd.RawOutputStream` con `BlockingOutputStream` fittizio; mancano test di integrazione su latenza real-time VAD/wake-word, echo cancellation (`core/echo.py`) sotto riproduzione simultanea e device disconnect/hot-plug.
3. **3D Viewer & Generazione 3D (`tests/test_viewer3d.py`, `tests/test_local_3d_gen.py`)**: i test reali con `QWebEngineView` + Three.js + Rapier3D (`needs_local_gpu_stack` a `test_viewer3d.py:15-19`) sono skippati sia in CI sia in `offscreen`; inoltre l'intero file `test_viewer3d.py` è ignorato in CI (`quality-tests.yml:40`). La generazione 3D locale (`TripoSR`/`SF3D`) non è testata su GPU reale in CI.
4. **HUD HTML, Iris Iframe & `interface_studio` (`tests/test_hud_views.py`, `tests/test_hud_sistema.py`, `tests/test_hud_browser_isolation.py`)**: verificano la presenza di stringhe/ID nel file statico `core/jarvis_hud.html` o usano `_Splitter`/`_Stack` fittizi, ma non eseguono **mai il JavaScript del browser** (nessun Playwright/Puppeteer test su `jarvis_hud.html`, nessuna verifica SSE end-to-end in browser, nessun test sui flussi `studio_*` di `interface_studio`, nessun test su `jarvis-hud-react/dist`).
5. **Desktop Live, Browser & Dashboard Mobile (`tests/test_phase5_mechanics.py`, `dashboard/`)**: `test_phase5_mechanics.py` usa `FakeCap` per la webcam (`riga 62`) e `FakeLocator` per Playwright (`riga 100`); `dashboard/server.py` è testato via `FastAPI TestClient` su HTTP/command, ma mancano test WebSocket `/ws/phone-audio`, upload multipart chunked `500 MB`, e client WebCrypto `PBKDF2 + AES-256-GCM` reale nel browser (`dashboard/static/app.html:187-222`).

### 1.7 Piramide dei Test (As-Is vs Target Risk-Based)

```mermaid
flowchart TB
    subgraph ASIS["Situazione Attuale (Sbilanciata su Mock)"]
        A1["Unit / Mocked Logic (~74% file con mock/monkeypatch)\n165 file - veloce ma cieco a contratti reali"]
        A2["Integration Parziale (TestClient, Subprocess Sandbox, Offscreen Qt)\n~20 file - esclude test_viewer3d.py in CI"]
        A3["E2E / Browser JS / Live Audio / GPU 3D\n3 file live + skip in CI/offscreen"]
        A3 --> A2 --> A1
    end
    subgraph TARGET["Strategia Risk-Based Raccomandata"]
        T1["Layer 1: Unit Puri + Contract Tests (70%)\nZero mock su parser/policy/schema + contract parity HTML/Python"]
        T2["Layer 2: Integration Reale Loopback (20%)\nHudBridge HTTP+SSE reale, Dashboard WS+AES-GCM, runtime.audio_io"]
        T3["Layer 3: Browser/Headless Playwright + Smoke Live Opt-In (10%)\njarvis_hud.html in Chromium headless + GPU/n8n/Audio nightly"]
        T3 --> T2 --> T1
    end
```

### 1.8 Piano Test Azionabile (`TODO_quality-engineering` / `TODO_test-analyzer`)

- [ ] **TASK-QE-1.1 (`P0`)**: In `core/hud_bridge.py:236-239`, drenare eventuali byte del body prima di inviare `403` in `do_POST` (o leggere fino a `min(n, 65536)` se presente `Content-Length`) e riattivare `tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token` in verde su Windows.
- [ ] **TASK-QE-1.2 (`P0`)**: Allineare `core/viewer3d.py:17-35` (`ALLOWED`) aggiungendo `"screenshot": 0` (oppure rimuovere la chiamata rotta in `ui.py:4531`) e scrivere un test di contratto non-stub che chiami `JarvisUI.viewer3d_screenshot` con un mock solo sul transport `runJavaScript`.
- [ ] **TASK-QE-1.3 (`P1`)**: Rimuovere `--ignore=tests/test_viewer3d.py` da `.github/workflows/quality-tests.yml:40`: i test puri in `test_viewer3d.py` (`build_call`, `save_screenshot`, `parse_states`, `part_names`) sono deterministici e veloci, mentre quelli WebGL usano già `@needs_local_gpu_stack`.
- [ ] **TASK-QE-1.4 (`P1`)**: Aggiungere test Playwright headless su `core/jarvis_hud.html` servito da `HudBridge(port=0)` reale per validare SSE `/events`, `chat_stream`, `task_dots`, `revealHumanoid` e parità contratti senza dipendere da `mira-humanoid.vercel.app`.
- [ ] **TASK-QE-1.5 (`P1`)**: Coprire con test diretti i package attualmente scoperti: `ui_components/` (istanziando `CustomizeOverlay`, `AudioDeviceOverlay`, `ConnectionsDialog` in `offscreen` Qt), `runtime/audio_io.py`, `runtime/command_queue.py`, `core/avatar.py` (test `step()`/`paint()` su `QImage` offscreen), `core/viseme.py` e `core/hw_metrics.py`.
- [ ] **TASK-TA-2.1 (`P2`)**: Risolvere o rimuovere i `4` `@pytest.mark.xfail` (`pre_existing`) in `test_deck_pipeline.py`, `test_file_processor.py` e `test_interface_studio.py` per eliminare il debito silente.
- [ ] **TASK-TA-2.2 (`P2`)**: Aggiungere copertura su `dashboard/server.py` per `/ws/phone-audio`, `/api/upload` (boundary dimensioni/path traversal) e cifratura end-to-end compatibile con `app.html` (`PBKDF2 200k` + `AES-256-GCM`).

---

## 2. UI/UX & Frontend Audit

### 2.1 Inventario Architetturale delle Superfici UI

JARVIS VII presenta **5 stack UI coesistenti** nello stesso checkout:

| Superficie | File Principali | LOC / Dimensione | Ruolo Runtime Attuale |
|---|---|---|---|
| **1. Desktop Shell PyQt6** | `ui.py` (`5028` LOC), `ui_components/*` (`3381` LOC) | `8.409` LOC | Finestra principale (`MainWindow`), `HudCanvas`, dialog (`SetupOverlay`, `CustomizeOverlay`, `AudioDeviceOverlay`, `ConnectionsDialog`), browser/GEV/3D host (`QWebEngineView`) |
| **2. HUD Web Primaria (Attiva)** | `core/jarvis_hud.html`, `core/hud_bridge.py` (`505` LOC) | `656` LOC HTML/JS + `505` LOC Python | Servita su `http://127.0.0.1:8765` dentro `_hud_browser_view` (`ui.py:1390-1402`). Nasconde `_header_panel`, `_content_panel`, `_footer_panel` di Qt (`ui_components/hud_host.py:174-176`) |
| **3. React HUD (Artefatto Opaco)** | `jarvis-hud-react/dist/` (`index.html`, `index-CmsnDN1r.js`, `index-BCh84v7N.css`) | ~`293 KB` compilati | **Nessun `src/`, nessun `package.json`**, solo output Vite precompilato e `node_modules/`. Non referenziato da `HudBridge` |
| **4. Viewer 3D Locale** | `assets/viewer3d/` (`index.html`, `package.json`), `core/viewer3d.py` (`329` LOC) | `three@0.186.1`, `rapier3d@0.19.3` | Pagina `file://` isolata in `_ViewerPage` con `QWebChannel` (`ViewerBridge`) |
| **5. Remote Mobile Dashboard** | `dashboard/server.py` (`1166` LOC), `dashboard/static/{app,login}.html` | `596` + `224` LOC HTML/JS | FastAPI HTTPS (`8001`) + HTTP redirect (`8000`) con `PBKDF2` + `AES-256-GCM` WebCrypto |

### 2.2 Stato di `jarvis-hud-react/` (`P0`)

- La verifica diretta del filesystem in `C:\Users\PC\Downloads\jarvis-vii-app\jarvis-hud-react` conferma che **esistono esclusivamente due directory: `dist/` e `node_modules/`**.
- File presenti fuori da `node_modules/`: `dist/index.html` (`466` byte), `dist/favicon.svg` (`9.522` byte), `dist/icons.svg` (`5.031` byte), `dist/assets/index-BCh84v7N.css` (`28.858` byte), `dist/assets/index-CmsnDN1r.js` (`249.866` byte).
- **Assenti**: `src/`, `package.json`, `package-lock.json`, `vite.config.*`, `tsconfig.*`, script di test o lint.
- **Impatto**: Impossibile auditare il codice sorgente React, eseguire `npm audit`, patchare vulnerabilità nei pacchetti presenti in `node_modules/`, o rigenerare la build. Inoltre `core/hud_bridge.py:40` punta a `core/jarvis_hud.html` e ignora `jarvis-hud-react/dist/`.

### 2.3 Avatar Olografico, Lip-Sync (`push_visemes`, `glance`) e Gap di Integrazione (`P1`)

Dall'ispezione di `core/avatar.py` (`715` LOC), `core/viseme.py` (`275` LOC), `ui.py` e `ui_components/settings_dialog.py`:

- **Architettura del motore grafico**: `HoloAvatar` (`core/avatar.py:114-715`) implementa un renderer 3D software in `QPainter` basato sulla mesh canonica MediaPipe (`core/avatar_mesh.py`), con cache LUT (`_LUT_N=192`), 4 bucket opachi per il wireframe (`_paint_wire`, `core/avatar.py:578-626`) e costante di tempo frame-rate independent (`_rate(dt, tau)` a riga `86`).
- **Disconnessione `viseme.py` / `push_visemes`**:
  - `core/viseme.py` implementa `text_to_visemes()` e `VisemeStream` (fusione audio + trascrizione con supporto Unicode/Cirillico/Greco), ma **non è importato in nessun modulo di produzione** (confermato anche da `docs/MODULE_TRIAGE.md` / `core/jarvis_hud.html` e dalla scansione di tutti i `.py`).
  - Il metodo **`push_visemes` non esiste** in tutto il repository (`0` occorrenze).
  - In `ui.py:313-318`, `HudCanvas._step()` chiama `self._holo_avatar.step(dt, amp, speaking=self.speaking, muted=self.muted, state=self.state)` **senza passare** `v_open`, `v_wide`, `v_level`, `v_seq`: l'avatar in produzione cade quindi sempre nel fallback solo-ampiezza (`_MIC_FLOOR = 0.14`, `core/avatar.py:218-220`) senza articolazione consonantica né bilabiali `/m/, /b/, /p/`.
- **`HoloAvatar.glance()` orfano**: definito in `core/avatar.py:418-426` (`def glance(self, dx: float, dy: float, hold: float = 1.1)`), ha **zero chiamanti** nell'intero codebase.
- **Nessuna UI per attivare l'avatar**: `ui.py:165-176` abilita `HoloAvatar` solo se `get_hud_style() == "face"`, ma `CustomizeOverlay` (`ui_components/settings_dialog.py:256-589`) **non offre alcun controllo per cambiare `hud_style`** tra `"core"` e `"face"`. L'utente finale non può attivarlo da interfaccia grafica.

### 2.4 Bug Funzionali, Dead Code e Dipendenze Esterne nell'UI (`P1`)

1. **`restoreGeometry()` irraggiungibile (`ui.py:1677-1683`)**:
   ```python
   if problems:
       self._log_sig.emit(...)
       self.restore_layout()
       return
       self.restoreGeometry(data["geometry"])  # <-- DEAD CODE dopo return!
   ```
   La geometria della finestra salvata in `config/ui_layout.json` non viene mai applicata all'avvio.
2. **Titolo finestra hardcoded & salvataggio non atomico (`ui.py:4101,4133`)**: in `_apply_name_update()`, `self.setWindowTitle("JARVIS VII · IRIS")` ignora `display` (il nome scelto dall'utente), e `API_FILE.write_text(...)` scrive senza scrittura atomica (`tmp` + `os.replace`) a differenza di `core/ui_panels.py:111-113`.
3. **Residui di refactoring dock (`ui.py:884-933, 1589-1619`, `core/ui_panels.py:16`)**: `DOCKS = ()` e `_DOCK_TITLES = {}`, ma esistono ancora 4 classi stub `_NullLog`/`_NullInput`/`_NullDropZone`/`_NullLabel` e `_layout_menu()` genera un menu contestuale privo di pannelli.
4. **CDN esterni senza SRI e blocco offline in `core/jarvis_hud.html`**:
   - Riga `7`: carica Google Fonts (`https://fonts.googleapis.com/...`).
   - Riga `214`: carica `<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>` **senza attributo `integrity` (SRI)** e da rete pubblica: in assenza di internet, l'intera mappa 3D dell'HUD HTML non si avvia, pur avendo `three@0.186.1` già installato localmente in `assets/viewer3d/node_modules`.
   - Riga `585`: `const HUMANOID_URL="https://mira-humanoid.vercel.app/";` punta a un deployment esterno su Vercel; `ui_components/hud_host.py:108-151` autorizza quel dominio nei subframe di `_HudBrowserPage` e inietta `_IRIS_AUTO_ENTRY_SCRIPT` (`setInterval` ogni `250 ms` fino a 120 tentativi per cliccare automaticamente il bottone `"ENTER"`).

### 2.5 Accessibilità (WCAG 2.1 AA), Reattività PyQt6 & Retheming (`P2`)

- **Accessibilità PyQt6**: in tutto `ui.py` risultano solo **2** chiamate `setAccessibleName` (`ui.py:1307,1317` per i toggle GEV), e **zero** in `ui_components/settings_dialog.py`, `ui_components/overlays.py` e `ui_components/connections_dialog.py`. Non è definito alcun `setTabOrder` esplicito; tutti i font PyQt6 sono hardcoded su `"Courier New"` in `pt` fissi (`8pt–13pt`), e `CustomizeOverlay` ha dimensioni fisse `_OW, _OH = 420, 740` (`ui_components/settings_dialog.py:261`) che rischiano il taglio verticale su schermi `1366×768` o con scaling Windows al 125–150%.
- **Accessibilità Web (`dashboard/static/login.html`, `core/jarvis_hud.html`)**:
  - `dashboard/static/login.html:5` imposta `user-scalable=no` nel `<meta name="viewport">`, impedendo il pinch-to-zoom su mobile (non conforme WCAG 2.1 AA 1.4.4).
  - `dashboard/static/app.html:147-149` e `core/jarvis_hud.html:160` usano emoji/simboli (`📎`, `🎤`, `▶`, `●`) senza attributi `aria-label` su tutti i pulsanti interattivi (presenti invece su `#panelDots` e `.task-dot` in `core/jarvis_hud.html:157,544`).
- **Retheming parziale (`ui_components/theme.py:85-109`)**: `retheme_all_widgets` fa replace testuale di stringhe hex nei soli `widget.styleSheet()` per i 15 token `_HUE_LINKED`. Restano invariati:
  - Colori hardcoded nei fogli di stile inline come `#000d12` (`settings_dialog.py:89,296,627`, `hud_host.py:195`), `#001a22` (`settings_dialog.py:141`), `#001a24` (`overlays.py:174`);
  - Le CSS custom properties di `core/jarvis_hud.html:9` (`--cy:#00d4ff`, `--tx:#8ffcff`) e di `dashboard/static/app.html:13` (`--accent:#6366f1`).
- **Reattività e CPU idle**:
  - `HudCanvas._tmr` (`ui.py:213-215`) esegue `_step()` ogni `17 ms` (60 Hz) e `paintEvent` a `30 fps` di default (`JARVIS_UI_FPS`), ma **non viene messo in pausa** quando `_hud_browser_view` copre `HudCanvas` nello stack (`ui.py:1400-1402`).
  - `FileDropZone._anim_tmr` (`ui_components/overlays.py:87-89`) gira ogni `40 ms` anche quando il widget è nascosto (`_NullDropZone` oggi lo esclude dal layout principale, ma la classe resta attiva se istanziata).
  - Positivo il supporto a `JARVIS_REDUCED_MOTION=1` in `ui.py:156,212-215` e `@media (prefers-reduced-motion:reduce)` in `core/jarvis_hud.html:123,150`.

### 2.6 Checklist Rimedi UI/UX (`TODO_ui-architect`)

- [ ] **TASK-UI-3.1 (`P0`)**: Chiarire la governance di `jarvis-hud-react/`: o importare il repository sorgente (`src/`, `package.json`, lockfile, test) e migrare `HudBridge` verso `dist/`, oppure rimuovere `jarvis-hud-react/` se `core/jarvis_hud.html` è l'HUD canonica.
- [ ] **TASK-UI-3.2 (`P1`)**: Collegare `core/viseme.py` (`VisemeStream`) al playback vocale o rimuoverlo se deprecato; esporre il selettore `hud_style` (`core` vs `face`) in `CustomizeOverlay` e collegare `HoloAvatar.glance()` agli eventi UI (apertura viewer 3D / alert).
- [ ] **TASK-UI-3.3 (`P1`)**: Spostare `self.restoreGeometry(data["geometry"])` fuori dal blocco `if problems: ... return` in `ui.py:1682`; usare `display` in `setWindowTitle` (`ui.py:4101`) e scrittura atomica su `API_FILE` (`ui.py:4133`).
- [ ] **TASK-UI-3.4 (`P1`)**: Sostituire `three.min.js` CDN in `core/jarvis_hud.html:214` con un bundle locale servito da `HudBridge` (o aggiungere SRI + fallback locale) per garantire funzionamento offline e supply-chain safety.
- [ ] **TASK-UI-3.5 (`P2`)**: Rimuovere `user-scalable=no` in `dashboard/static/login.html:5`, aggiungere `setAccessibleName`/`setTabOrder` nei dialog di `ui_components/`, rendere `CustomizeOverlay` scrollabile (`QScrollArea`) invece di `420x740` fisso, e centralizzare `#000d12` nei token di `ui_components/theme.py`.
- [ ] **TASK-UI-3.6 (`P2`)**: Mettere in pausa `HudCanvas._tmr` quando `_hud_browser_view` o `_gev_stack` nascondono `HudCanvas`, riattivandolo solo su cambio tab/visibilità.

---

## 3. Dependency & CI Hygiene Audit

### 3.1 Confronto Manifest Python & Stato Pinning

Analisi automatica di `pyproject.toml`, `requirements.txt`, `requirements-3d.txt`, `requirements-optional.txt` e `.venv`:

| File | Totale Dipendenze | Pin Esatti (`==`) | Range (`>=`/`<`) | Non Pinnate (rischio drift) | Note Chiave |
|---|---:|---:|---:|---:|---|
| `pyproject.toml` (`[project.dependencies]`) | **48** | **3** | **10** | **35 (72,9%)** | Include `pydantic`, `python-dotenv`, `openpyxl` assenti in `requirements.txt` |
| `pyproject.toml` (`dev` extras) | **10** | **0** | **9** | **1** (`pytest-mock`) | Include `mypy>=1.11`, `ruff>=0.6`, `black>=24`, `pre-commit>=3.7` |
| `requirements.txt` | **45** | **3** | **9** | **33 (73,3%)** | Unico manifest controllato da `pip-audit` in CI |
| `requirements-3d.txt` | **9** | **0** | **9** | **0** | `transformers>=4.40,<5`, `diffusers>=0.30,<0.36`, `huggingface-hub>=0.23,<1` (nota esplicita su breaking change `transformers 5.x` e assenza wheel `torchmcubes` su Windows) |
| `requirements-optional.txt` | **2** | **0** | **2** | **0** | `faster-whisper>=1.0,<2`, `tripo3d>=1.0.0,<2.0.0` |

**Anomalie rilevate tra manifest e ambiente `.venv`**:
1. **Drift `pyproject.toml` vs `requirements.txt`**: `pydantic`, `python-dotenv`, `openpyxl` sono in `pyproject.toml:60-62` ma **mancano in `requirements.txt`**; la CI installa da `requirements.txt` (`quality-tests.yml:32`) e non da `pyproject.toml`, rischiando `ModuleNotFoundError` su runner puliti se un modulo usa quei pacchetti (a meno che non arrivino come transitive di `fastapi`/`fastmcp`).
2. **Assenza di lockfile riproducibile** (`requirements.lock` / `uv.lock` / `poetry.lock`): 35 dipendenze chiave (`requests`, `httpx`, `fastapi`, `uvicorn[standard]`, `cryptography`, `playwright`, `openai`, `numpy`, `opencv-python`, `psutil`) non hanno alcun vincolo superiore o inferiore.
3. **Warning NumPy 2.5 in `.venv`**: `pip check` nell'ambiente locale restituisce `No broken requirements found.`, ma la telemetria `pytest` (`00_TELEMETRIA_GROUND_TRUTH.md:415-423`) mostra **49 `DeprecationWarning` da `skimage` su `NumPy 2.5`** (`ar.shape = shape` deprecato) proprio perché `numpy` non è pinnato (`numpy<2.5` o `<3`).
4. **Pacchetti duali in `.venv`**: dal `pip list` di `.venv` risultano installati sia `google-genai 2.34.0` sia il legacy `google-generativeai 0.8.6`, oltre a `httpx` + `httpx2` e `httpcore` + `httpcore2` (superficie di attacco e peso venv aumentati).
5. **Tool dev mancanti in `.venv`**: `mypy` e `pip-audit` sono **NON installati** in `.venv` locale (solo `ruff`, `pytest`, `pytest_isolated`).

### 3.2 Dipendenze JS/Frontend (`package.json`)

| Directory | `package.json` | Dipendenze Dichiarate | Copertura CI (`npm audit`) |
|---|---|---|---|
| `gods-eye-view-main/_gev-clone/` | Presente (`v0.2.1`) | `cesium@^1.124.0`, `hls.js@^1.7.3`, `satellite.js@^6.0.2`, `vite@^6.0.0`, `puppeteer@^25.10.0`, `sharp@^0.35.4`, ecc. | **Sì** (`quality-tests.yml:41-43`, `--audit-level=high`) |
| `assets/viewer3d/` | Presente (`v1.0.0`) | `three@0.186.1`, `@dimforge/rapier3d-compat@0.19.3`, `esbuild@0.25.11` | **No** (ignorato dalla CI) |
| `jarvis-hud-react/` | **Assente** (`node_modules/` presente senza manifest!) | Non tracciabili via `package.json` / lockfile | **No** (impossibile eseguire `npm audit` senza `package.json`) |

### 3.3 Audit dei Gate CI (`.github/workflows/`)

| Workflow & Step | Configurazione Attuale | Lacuna / Incoerenza Verificata |
|---|---|---|
| `quality-tests.yml:23` vs `build-sidecars.yml:30` | `fast-tests` usa Python `3.11`; `build-sidecars` e `.venv` locale usano Python `3.13` | Drift di runtime tra CI principale (`3.11`) e sviluppo/sidecar (`3.13`, es. `ExceptionGroup`/NumPy 2.5) |
| `quality-tests.yml:34` (`pip-audit`) | `python -m pip_audit -r requirements.txt` | Copre solo `requirements.txt`; ignora `requirements-3d.txt`, `requirements-optional.txt` e `[project.optional-dependencies].dev` |
| `quality-tests.yml:36` (`ruff`) | `--select F821,B023,RUF006,S108,S602` | Esegue solo **5 regole** invece delle 9 famiglie configurate in `pyproject.toml:119` (`E,F,I,UP,B,SIM,RUF006,S108,S602`), dove `ruff` fallisce con **824 errori** (212 `I001`, 143 `F401`, 118 `E701`, 64 `SIM105`, 19 `B904`) |
| `quality-tests.yml` (Type Check) | **Assente** | `mypy` configurato in `pyproject.toml:125-139` per 9 package non viene mai eseguito in CI |
| `quality-tests.yml:40` (`pytest`) | `pytest -q -rs -m "not live" --ignore=tests/test_viewer3d.py` | Ignora l'intero `test_viewer3d.py`; inoltre in `pyproject.toml:146-152` manca la registrazione esplicita di `isolated`? Nota: `isolated` è fornito dal plugin `pytest-isolated`, mentre `needs_local_gpu_stack` è `skipif`, non un custom marker |
| `build-sidecars.yml:10,17` | Path trigger include `pytest.ini` | `pytest.ini` è stato **eliminato** nel commit `029c09a` (spostato in `pyproject.toml`) |

> **Nota forense su `eval_exec` in telemetria**: la scansione AST in [00_TELEMETRIA_GROUND_TRUTH.md](file:///C:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md#L168-L169) segnala `ui.py:1604 — exec`. La lettura diretta di `ui.py:1604` conferma che si tratta di `self._layout_menu().exec(...)` (`QMenu.exec`), quindi **non è `builtins.exec()`** (falso positivo AST).

### 3.4 Checklist Rimedi Dipendenze & CI (`TODO_dep-manager`)

- [ ] **TASK-DEP-4.1 (`P1`)**: Unificare la sorgente delle dipendenze installando in CI da `pyproject.toml` (`pip install -e ".[dev]"`) oppure sincronizzare `pydantic`, `python-dotenv`, `openpyxl` in `requirements.txt` e generare un lockfile con hash/upper-bound sulle librerie critiche (`numpy<2.5` o `<3`, `fastapi`, `cryptography`, `uvicorn`, `httpx`).
- [ ] **TASK-DEP-4.2 (`P1`)**: Allineare la versione Python nei workflow CI (`3.11` vs `3.13` in matrice) e sostituire il trigger orfano `pytest.ini` con `pyproject.toml` in `.github/workflows/build-sidecars.yml:10,17`.
- [ ] **TASK-DEP-4.3 (`P1`)**: Estendere i gate di `.github/workflows/quality-tests.yml`:
  - `npm audit --audit-level=high` anche in `assets/viewer3d/`;
  - `pip_audit` su `requirements-3d.txt` e `requirements-optional.txt`;
  - rimozione graduale del backlog `ruff` (`504` fix automatici disponibili) fino a far rispettare l'intero `select` di `pyproject.toml:119`;
  - aggiunta step `mypy` progressivo sui package `core`, `runtime`, `ui_components`.
- [ ] **TASK-DEP-4.4 (`P2`)**: Rimuovere i pacchetti duplicati/legacy dal venv di sviluppo (`google-generativeai` se non più usato rispetto a `google-genai`, verificare origine `httpx2`/`httpcore2`).

---

## 4. `DA VALIDARE LIVE` (Limiti della Verifica Statica / Offscreen)

Le seguenti aree non sono validabili senza ambiente desktop grafico, hardware locale o servizi esterni attivi e devono essere marcate esplicitamente **`DA VALIDARE LIVE`**:

1. **Rendering WebGL/Three.js & Fisica Rapier3D (`tests/test_viewer3d.py`, `tests/test_viewer_cad.py`)**: i test reali con `QWebEngineView` crashano su runner CI `windows-latest` e vengono skippati in `QT_QPA_PLATFORM=offscreen`. Da validare live su GPU reale: caricamento `cad/pc.glb`, esplosione parti, `setClipping`, `applyPhysics("drop"|"impulse")`, hover raycasting e screenshot (dopo fix `ALLOWED`).
2. **Iris Humanoid Iframe (`https://mira-humanoid.vercel.app/`)**: raggiungibilità esterna, permessi WebRTC/microfono/camera nell'iframe (`core/jarvis_hud.html:197`) e funzionamento reale dello script di auto-click `"ENTER"` (`ui_components/hud_host.py:123-151`).
3. **Pipeline Audio Live & Full-Duplex (`runtime/audio_io.py`, `core/echo.py`, `core/wake_word.py`, `providers/stt_whisper.py`)**: cattura microfono reale via `sounddevice`, qualità dell'echo suppression durante riproduzione altoparlanti, latency turn-taking, bargin-in full-duplex e riconoscimento wake-word/Whisper offline.
4. **Connettività Reale n8n (`actions/n8n_bridge.py`, `core/n8n_outbox.py`)**: handshake TLS verso `n8n.cloud` o istanza locale, formato reale dei webhook/outbox JSON e latenza/retry sotto errori di rete reali.
5. **Generazione 3D Locale GPU (`core/local_3d_gen.py`, `requirements-3d.txt`)**: compatibilità effettiva CUDA + `transformers<5` + `diffusers<0.36` + fallback `scikit-image` su VRAM reale (`>= 6 GB`) per TripoSR/SF3D.
6. **Remote Dashboard su Rete Locale / Smartphone (`dashboard/server.py`, `dashboard/static/*.html`)**: accettazione certificato TLS self-signed su browser mobile, prestazioni `PBKDF2 200k` su CPU mobile, streaming PCM `/ws/phone-audio` e upload fino a `500 MB`.
7. **Automazione Desktop & Browser DRM (`actions/computer_control.py`, `plugins/streaming_services.py`, `plugins/gev_plugin.py`)**: interazione con finestre Windows reali, avvio di Node/Vite GEV (`127.0.0.1:4173`) e discovery dei `30` tool MCP runtime.
8. **Scansione Vulnerabilità Live (`pip-audit` & `npm audit`)**: non eseguita contro database remoti OSV/npm in questa sessione di sola lettura (`pip_audit` assente nel `.venv`).

---

## 5. Raccomandazioni Prioritarie per il Master Report

| Priorità | Intervento | Target Principali | Criterio di Verifica (Exit Criteria) |
|---:|---|---|---|
| **1 (P0)** | Risolvere `WinError 10053` su `POST` non autorizzate nell'HUD Bridge | `core/hud_bridge.py:236-239`, `tests/test_audit_remediation.py:177` | `pytest tests/test_audit_remediation.py` 100% PASS su Windows |
| **2 (P0)** | Riparare `viewer3d_screenshot()` (`ALLOWED["screenshot"] = 0`) e rimuovere `--ignore=tests/test_viewer3d.py` dalla CI | `core/viewer3d.py:17-35`, `ui.py:4524-4538`, `.github/workflows/quality-tests.yml:40` | Test contratto reale su `JarvisUI.viewer3d_screenshot` verde in CI |
| **3 (P0)** | Risolvere la governance di `jarvis-hud-react/` (ripristino `src/` + `package.json` o dismissione pulita) | `jarvis-hud-react/` | Nessun bundle opaco non ricostruibile nel repo |
| **4 (P1)** | Chiudere il cerchio Avatar/Viseme & Layout UI (`restoreGeometry` fuori da `if problems`, `setWindowTitle`, write atomico `api_keys.json`, toggle `hud_style` o rimozione dead code `viseme.py`/`glance`) | `ui.py:1682,4101,4133`, `ui_components/settings_dialog.py`, `core/viseme.py`, `core/avatar.py` | Geometria salvata ripristinata, zero dead code orfano, test offscreen su `ui_components/` |
| **5 (P1)** | Eliminare i blind spot su Browser HUD/JS, `runtime/audio_io.py`, `ui_components/` e `interface_studio` | `tests/`, `core/jarvis_hud.html` | Suite Playwright headless su `jarvis_hud.html` + test unitari diretti su `ui_components/` e `runtime/` |
| **6 (P1)** | Rafforzare Hygiene Dipendenze & CI (bundle locale Three.js senza CDN, sync `pyproject.toml`/`requirements.txt`, pinning `numpy` e core deps, `ruff` completo, `mypy` in CI, `npm audit` su `viewer3d`) | `pyproject.toml`, `requirements.txt`, `.github/workflows/*.yml`, `core/jarvis_hud.html:214` | `ruff check .` = `0` errori; `pip-audit` e `npm audit` verdi su tutti i manifest |
