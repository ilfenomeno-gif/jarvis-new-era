# 00 — Telemetria Ground-Truth & Ispezione REA (`/reverse-engineer-anything`) — JARVIS VII (`2026-12-06`)

- **Data**: `2026-12-06`
- **Branch / HEAD**: `feat/goal-complete-audit-remediation` @ `6a8b05c` (`fix(audio,context): use real-time sounddevice callback playback, fix 50ms premature flush, add calendar backoff`)
- **Working tree osservata**: `M memory/learned_patterns.json`, `m my-prompt-library/prompts.chat` (preesistenti, non toccate)
- **Ruolo / Prospettiva**: Milestone **M0 — Telemetria Ground-Truth & REA Inspection** (`teamwork_implementer`), angolo operativo `/reverse-engineer-anything` + Repository Indexing & Static Telemetry
- **Metodo di verifica**: Comandi read-only verificati in `.venv` (`Python 3.13.7`), `pytest`, `ruff`, `compileall`, `diagnostics.py --non-destructive`, `git`, analisi AST deterministica su `438` file `.py` di produzione, esecuzione degli script ufficiali estratti da `my-prompt-library/prompts.csv` (`[3163]`, `[3194]`, `[3235]`), e ispezione REA tramite server MCP `rea` (`analyze_javascript_application`, `inspect_analysis_view`, `inspect_sqlite_database`, `inspect_wasm_artifact`) con fallback read-only documentati (zero esecuzione di artefatti target, zero dump di payload o segreti).

---

## 1. Tabella Prompt `my-prompt-library` Applicati

| `CSV Row` / Fonte | `act` / Nome | `for_devs` | `type` | Criteri & Metodologia Estratti e Applicati |
|---:|---|---|---|---|
| `[214]` | `Reverse Prompt Engineer` | `TRUE` | `TEXT` | Ricostruzione dell'intento originale, pattern linguistici e vincoli impliciti a partire dall'artefatto/comportamento generato (applicato a `core/prompt.txt` e ai bundle senza sorgente). |
| `[2421]` | `Reverse Prompt` | `FALSE` | `TEXT` | Reverse-engineering strutturale guidato dai fattori di prompt quality di `prompts.chat` (ruolo, contesto, task, vincoli, formato output, esempi, gestione variabili). |
| `[1429]` | `Repository Indexer Agent Role` | `TRUE` | `TEXT` | Scansione strutturale completa per area (produzione, test, benchmark, subprogetti, configurazione, asset), entry point, confini di servizio, churn e rischio. |
| `[3163]` | `Python Import Cycle Detector` | `FALSE` | `TEXT` | Grafo AST completo delle importazioni (`scripts/import_cycles.py`), algoritmo di Tarjan per SCC, distinzione `top` (`IC01`), `deferred` (`IC02`), tangle `>=5` (`IC03`), `TYPE_CHECKING` (`IC06`) e break candidate. |
| `[3194]` | `Python Complexity Hotspot Finder` | `FALSE` | `TEXT` | Analisi AST per funzione (`scripts/complexity_hotspots.py`): Cyclomatic Complexity (`H01>=15`, `H02>=10`), nesting depth (`H03>=4`), LOC (`H04>=60`), parametri (`H05>=6`), return (`H06>=6`), score con git churn 90gg `cc * (1 + churn)` (`H07`). |
| `[3235]` | `Git Repository Large File and Bloat Finder` | `FALSE` | `TEXT` | Audit storia Git (`scripts/repo_bloat.py` via `git rev-list --objects --all` + `cat-file --batch-check`): `B01` (deleted large), `B02` (large in HEAD), `B03` (binary churn), `B04` (committed `dist`/`node_modules`), `B05` (credential-like paths), più footprint non tracciato su disco. |
| `SKILL.md` (`prompt-lookup`) | `prompt-lookup` skill | — | Skill | Protocollo di ricerca/recupero/miglioramento prompt con filtri `TEXT`/`STRUCTURED`/`IMAGE` e sintassi variabili `${var}` / `${var:default}`. |
| `prompt-manager.md` | `prompt-manager` agent | — | Agent | Tassonomia di gestione libreria prompt (`search_prompts`, `get_prompt`, `save_prompt`, `improve_prompt`), template parametrizzati e separazione formato testo vs JSON/YAML. |

---

## 2. Telemetria Ground-Truth Runtime, Test & Static (`2026-12-06`)

### 2.1 Toolchain, Runtime & Suite Test (da `BASELINE_TELEMETRY.md` + Verifica Live M0)

| Controllo | Comando Canonico (`SPEC.md` §2) | Stato / Exit | Output & Numeri Osservati (`OBSERVED`) |
|---|---|---:|---|
| Python `.venv` | `.\.venv\Scripts\python.exe --version` | `0` | `Python 3.13.7` (`BASELINE_TELEMETRY.md:52`) |
| Node.js | `node --version` | `0` | `v24.13.1` (`BASELINE_TELEMETRY.md:53` — inferiore a `24.15` richiesto da REA SQLite `DatabaseSync.limits` e sotto `engines.node >=24.14.0` in `_gev-clone/package.json:18`) |
| Rust toolchain | `rustc --version` | N/A | Non installato / assente dal `PATH` (`BASELINE_TELEMETRY.md:54`) |
| .NET toolchain | `dotnet --version` | `-2147450735` | Host `C:\Program Files\dotnet\dotnet.exe` presente ma **nessun .NET SDK installato** (`BASELINE_TELEMETRY.md:55`) |
| Suite Test Non-Live | `.\.venv\Scripts\python.exe -m pytest -q --tb=short -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30` | `1` (`2m25s`) | `2727` raccolti, `7` deselezionati, **`2720` eseguiti**: **`2699` passed**, **`1` failed**, **`20` skipped**, **`0` errors** (`BASELINE_TELEMETRY.md:72-78`). Unico failure: `tests/test_gemini_chat_ui.py:288::test_memory_rows_use_dark_background_and_escape_stored_html` (`#010d14` atteso vs `#010e14` osservato); **passa in isolamento** (`1 passed in 0.23s`, exit `0`), indicando state/style bleed order-dependent nella suite (`BASELINE_TELEMETRY.md:106-113`). |
| Ruff CI Gate | `.\.venv\Scripts\python.exe -m ruff check --select F821,B023,B008,B904,SIM115,RUF006,S108,S602 --exclude ".venv,node_modules,jarvis-hud-react,third_party,gods-eye-view-main,my-prompt-library,docs" .` | `0` | `All checks passed!` (`BASELINE_TELEMETRY.md:122-127`, confermato `SPEC.md` §2.2) |
| Ruff Full Audit | `.\.venv\Scripts\python.exe -m ruff check --statistics --exclude my-prompt-library .` | `1` | **`831` errori totali** (`536` auto-fixable con `--fix`, `91` unsafe fixes) — dettaglio nella tabella §2.2 (`BASELINE_TELEMETRY.md:130-165`). |
| Bytecode Compileall | `.\.venv\Scripts\python.exe -m compileall -q actions adapters agents capabilities config core dashboard kernel memory orchestrator plugins providers runtime server sidecars ui_components main.py ui.py diagnostics.py` | `0` | **Verificato live in M0**: `compileall exit: 0` (zero `SyntaxError` su tutto il codice di produzione). |
| Diagnostica Read-Only | `.\.venv\Scripts\python.exe diagnostics.py --non-destructive` | `0` | `[SKIP] SQLite Health` (`0.3 ms` — "Nessun database SQLite trovato"), `[OK] Porte Locali` (`618.9 ms` — `8000:free, 8765:free, 8768:free, 4173:free`), `[OK] Ollama Locale` (`114.7 ms` — `3 modelli`), `[OK] SecretStore` (`0.4 ms` — `12 chiavi indicizzate`) (`BASELINE_TELEMETRY.md:172-180`). |

> **Nota diagnostica (`OBSERVED`)**: `diagnostics.py --non-destructive` riporta `[SKIP] SQLite Health - Nessun database SQLite trovato` nonostante la presenza reale su disco di `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` (`184.3 KB`), `data\agent_os.db` (`16.3 KB`) e `n8n-data\.n8n\database.sqlite` (`2.47 MB` + `-wal` `4.14 MB`). I path ispezionati da `diagnostics.py` non intercettano lo state store reale né `data/agent_os.db` (da approfondire in M1).

### 2.2 Breakdown Completo Debito Statico Ruff (`831` errori, `OBSERVED`)

| Codice Ruff | Conteggio | Auto-fix | Descrizione |
|---|---:|:---:|---|
| `I001` | `223` | `[*]` | `unsorted-imports` |
| `F401` | `160` | `[-]` | `unused-import` |
| `E701` | `114` | `[ ]` | `multiple-statements-on-one-line-colon` |
| `SIM105` | `65` | `[ ]` | `suppressible-exception` (`try/except/pass` sostituibile da `contextlib.suppress`) |
| `UP045` | `44` | `[*]` | `non-pep604-annotation-optional` (`Optional[X]` -> `X | None`) |
| `UP035` | `42` | `[-]` | `deprecated-import` |
| `E402` | `36` | `[ ]` | `module-import-not-at-top-of-file` |
| `E702` | `17` | `[ ]` | `multiple-statements-on-one-line-semicolon` |
| `SIM112` | `17` | `[ ]` | `uncapitalized-environment-variables` |
| `UP017` | `16` | `[*]` | `datetime-timezone-utc` |
| `F541` | `11` | `[*]` | `f-string-missing-placeholders` |
| `E741` | `10` | `[ ]` | `ambiguous-variable-name` |
| `F841` | `10` | `[-]` | `unused-variable` |
| `B905` | `10` | `[ ]` | `zip-without-explicit-strict` |
| Altri 14 codici (`UP015`, `UP037`, `UP041`, `E731`, `E401`, `SIM300`, `SIM102`, `UP012`, `SIM108`, `SIM114`, `B017`, `SIM109`, `B027`, `SIM117`, `UP022`) | `56` | Misto | `9 UP015`, `8 UP037`, `7 UP041`, `6 E731`, `6 E401`, `5 SIM300`, `3 SIM102`, `3 UP012`, `2 SIM108`, `2 SIM114`, `1 B017`, `1 SIM109`, `1 B027`, `1 SIM117`, `1 UP022` |
| **Totale** | **`831`** | **`536`** | `91` unsafe fixes aggiuntivi disponibili (`BASELINE_TELEMETRY.md:133-165`) |

---

### 2.3 Delta Git `f8626e1..6a8b05c` (`OBSERVED`)

- Verifica commit storici: `1de9761` (`main` del `2026-12-02`) e `f8626e1` (Wave F precedente) **entrambi presenti** nella storia Git locale (`git rev-parse --verify` exit `0`).
- Intervallo `f8626e1..6a8b05c`: **`46` commit**, **`1,950` file modificati**, **`+1,229,751` righe aggiunte / `-1,035` righe rimosse**.
- **Nota sul volume `+1.23M` LOC (`INFERRED`)**: l'enorme salto di file e inserzioni tra `f8626e1` e `6a8b05c` riflette l'ingestione in repo di subprogetti/dataset statici (`my-prompt-library/`, `gods-eye-view-main/_gev-clone/`), oltre al massiccio lavoro su UI, Audio I/O e Brain DAG.
- **Cluster dei 46 commit (`bd4110b..6a8b05c`)**:
  - **Audio / Voice / Echo / Barge-In**: `6a8b05c` (sounddevice callback playback, fix flush 50ms, calendar backoff), `547d817` (adaptive jitter thread), `23f4530` (transcript doubled greetings/echo), `79379d8` (stutter/barge-in loop), `b27218b` (WASAPI jitter), `d37f4c9` (Stereo Mix bypass/resampling), `ddc1433` (GEV Italian geo routing + URL TTS strip).
  - **Brain / Watchdog / Process / Capabilities**: `ac33c41` (`MultifunctionalBrain` parallel DAG + blackboard + telemetry), `35c507a` (watchdog circuit breaker/backoff), `b4af0c7` (Windows orphans vs zombies + Job objects), `75aa537` (hybrid screen/web perception, 13-type study whiteboard, web chatbot bridge), `ff58df9` (turn correlator timeout), `76a9c41` (policy obedience/EU law), `94d111e` (`core/prompt.txt` line wrap/typo fix).
  - **UI / Mark-LVIII Deck / Lab IDE / HUD / GEV Dock**: `e8bdae4`, `64b1652` (`CodeEditorWidget` + Jedi + QProcess runner), `051af6c` (QPixmap cache Mark-LVIII + recap bat), `b043392`, `ab39547`, `4398dac`, `5181ef1`, `b5298d2`, `7ac1ef4`, `2369d29`, `3e8acec`, `d6a2704`, `1b42d2f`, `db2bf9b`, `ed2b568`, `5140ad7`, `f528338`, `bbe5ac8`, `d2513d8`, `4287f69`, `5e4da04`, `d87e8ae`, `10cbcf1`, `ccd3e9c`, `7e86227`, `379ec29`, `9cabbd2`, `43a3bc8`, `9ec6f26`.
  - **Housekeeping / Docs**: `bd4110b` (Wave F docs), `f8259f9` (refactor), `6df1cdb` (`commit git`).

---

### 2.4 Inventario Codebase Python (`689` file `.py`, `173,752` LOC, `OBSERVED`)

Esclusioni applicate allo scan `.py`: `.venv`, `.git`, `node_modules`, `my-prompt-library`, `__pycache__`, `.next`. Zero errori di parsing AST (`parse_errors: []`).

| Categoria / Directory | File `.py` | LOC | Quota LOC | Ruolo |
|---|---:|---:|---:|---|
| `core/` | `189` | `50,519` | `29.1%` | Core runtime, brain, security, bridge, viewer3d, audio pipeline |
| `actions/` | `148` | `22,208` | `12.8%` | Tool/azioni esposte al router LLM |
| `ui_components/` | `14` | `12,922` | `7.4%` | Mark-LVIII Deck, Native HUD, Lab IDE, Hybrid Center, Widgets |
| `<root *.py>` (`main.py`, `ui.py`, `diagnostics.py`, `gemini_chat_window.py`, `gev_chat.py`, `setup.py`) | `6` | `12,006` | `6.9%` | Entry point monolitici e utility CLI |
| `providers/` | `12` | `4,707` | `2.7%` | Provider LLM/TTS/ASR/Engine pipeline |
| `plugins/` | `24` | `4,347` | `2.5%` | Plugin dinamici (`gev_plugin.py`, `llm_api_bridge.py`, ecc.) |
| `runtime/` | `5` | `2,903` | `1.7%` | `audio_io.py`, `command_queue.py`, `tool_dispatcher.py`, ecc. |
| `memory/` | `3` | `1,326` | `0.8%` | `memory_manager.py`, `config_manager.py`, ecc. |
| `dashboard/` | `2` | `1,198` | `0.7%` | Web dashboard server (`dashboard/server.py`) |
| `agents/` | `12` | `1,099` | `0.6%` | `supervisor_agent.py`, worker specializzati |
| `server/` | `5` | `553` | `0.3%` | Server HTTP/Queue/Heartbeat |
| `kernel/` | `5` | `438` | `0.3%` | Event bus / DAG kernel |
| `orchestrator/` | `3` | `320` | `0.2%` | Conversation orchestrator |
| `capabilities/` | `5` | `259` | `0.1%` | Dichiarazioni capability |
| `scripts/` (`1`), `sidecars/` (`1`), `adapters/` (`2`), `config/` (`1`) | `5` | `287` | `0.2%` | Supporto, smoke sidecar, adapter, config |
| **Subtotale Produzione** | **`438`** | **`115,092`** | **`66.2%`** | — |
| `tests/` | `243` | `56,930` | `32.8%` | Suite pytest |
| `benchmarks/` | `7` | `1,646` | `0.9%` | Benchmark micro/runtime |
| **Subtotale Test & Benchmark** | **`250`** | **`58,576`** | **`33.7%`** | — |
| `gods-eye-view-main/` (`_gev-clone/scripts/build-military-names.py`) | `1` | `84` | `0.05%` | Script ausiliario dati GEV |
| **Totale Repository `.py`** | **`689`** | **`173,752`** | **`100%`** | — |

---

### 2.5 Telemetria AST sulle `438` Sorgenti di Produzione (`OBSERVED`)

#### A. Complexity Hotspots (`[3194]` `complexity_hotspots.py --churn 90`)
Su `4,748` funzioni/metodi analizzati nei moduli di produzione: **CC media = `5.27`**, **`871` funzioni segnalate** (`H01–H07`), **`102` funzioni > `100` LOC**, **`14` God classes > `500` LOC**.

**Top 15 Hotspot per Churn-Weighted Score (`score = cc * (1 + churn_90d)`)**:

| Rank | Funzione (`file:line`) | CC | Depth | LOC | Params | Returns | Churn 90gg | Score | Codici |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | `JarvisLive._handle_local_text` (`main.py:3725`) | `91` | `7` | `364` | `2` | `2` | `32` | `3003` | `H01, H03, H04, H07` |
| 2 | `JarvisLive._process_text_command` (`main.py:2599`) | `51` | `4` | `236` | `2` | `19` | `32` | `1683` | `H01, H03, H04, H06, H07` |
| 3 | `MainWindow._on_gev_send` (`ui.py:2931`) | `38` | `4` | `190` | `1` | `13` | `37` | `1444` | `H01, H03, H04, H06, H07` |
| 4 | `HudCanvas._step` (`ui.py:340`) | `37` | `4` | `139` | `0` | `0` | `37` | `1406` | `H01, H03, H04, H07` |
| 5 | `NativeJarvisHud.handle_command` (`ui_components/native_hud.py:2165`) | `44` | `3` | `109` | `2` | `22` | `25` | `1144` | `H01, H04, H06, H07` |
| 6 | `MainWindow._apply_name_update` (`ui.py:4378`) | `30` | `3` | `130` | `8` | `0` | `37` | `1140` | `H01, H04, H05, H07` |
| 7 | `HudCanvas.paintEvent` (`ui.py:535`) | `29` | `3` | `155` | `1` | `1` | `37` | `1102` | `H01, H04, H07` |
| 8 | `JarvisLive._route_voice_transcript` (`main.py:3281`) | `33` | `2` | `104` | `1` | `22` | `32` | `1089` | `H01, H04, H06, H07` |
| 9 | `_handle_fables_cli` (`main.py:5419`) | `33` | `3` | `200` | `5` | `16` | `32` | `1089` | `H01, H04, H06, H07` |
| 10 | `JarvisUI.send_to_gev` (`ui.py:5192`) | `26` | `4` | `58` | `1` | `0` | `37` | `988` | `H01, H03, H07` |
| 11 | `NativeJarvisHud.update_stats` (`ui_components/native_hud.py:2099`) | `34` | `2` | `65` | `2` | `0` | `25` | `884` | `H01, H04, H07` |
| 12 | `MainWindow._viewer3d_on_event` (`ui.py:1859`) | `20` | `3` | `48` | `2` | `0` | `37` | `760` | `H01, H07` |
| 13 | `ToolRouter._matched_groups` (`core/tool_router.py:348`) | `62` | `1` | `63` | `1` | `12` | `11` | `744` | `H01, H04, H06, H07` |
| 14 | `_ProcessVoiceCapture.feed` (`main.py:313`) | `22` | `3` | `63` | `4` | `8` | `32` | `726` | `H01, H04, H06, H07` |
| 15 | `JarvisLive._observe_pattern_tool_result` (`main.py:2108`) | `22` | `4` | `55` | `3` | `0` | `32` | `726` | `H01, H03, H07` |

**Top Picchi Assoluti di Complessità Ciclomatica (CC) e Lunghezza**:
- `plugins/gev_plugin.py:787` (`run`): **CC `109`–`110`**, `314` LOC, `41` return (`score=654`, `churn=5`)
- `core/safe_calculator.py:49` (`interpret`): **CC `108`** (incl. `with`/`boolop`), `146` LOC
- `dashboard/server.py:617` (`_build_app`): **CC `90`**, `448` LOC
- `core/oauth_flow.py:263` (`begin_loopback_oauth`): **CC `76`**, `474` LOC
- `runtime/audio_io.py:673` (`play_audio`): **CC `75`**, `298` LOC; `listen_audio` (`runtime/audio_io.py:145`): **CC `59`**, `204` LOC
- `core/harness/policy.py:35` (`evaluate`): **CC `72`**, `166` LOC
- `core/diagnostic_agent.py:840` (`sample`): **CC `62`**, `180` LOC
- `ui_components/hybrid_center.py:33` (`build_hybrid_center_html`): **`1,233` LOC** (template HTML/JS inline in Python, `CC=2`)

**Tutte le `14` God Classes (`> 500` LOC) in Produzione**:

| Rank | Classe | File (`line–end`) | LOC | Metodi |
|---:|---|---|---:|---:|
| 1 | `JarvisLive` | `main.py:1295–5417` | `4,123` | `150` |
| 2 | `MainWindow` | `ui.py:1103–4771` | `3,669` | `161` |
| 3 | `NativeJarvisHud` | `ui_components/native_hud.py:522–2325` | `1,804` | `62` |
| 4 | `JarvisLabIdeWidget` | `ui_components/lab_ide.py:222–1659` | `1,438` | `57` |
| 5 | `ComputerLoop` | `core/computer_loop.py:208–1136` | `929` | `16` |
| 6 | `PipelineEngine` | `providers/engine_pipeline.py:110–901` | `792` | `27` |
| 7 | `DashboardServer` | `dashboard/server.py:411–1198` | `788` | `19` |
| 8 | `_BrowserSession` | `actions/browser_control.py:471–1203` | `733` | `39` |
| 9 | `HudCanvas` | `ui.py:183–821` | `639` | `17` |
| 10 | `HoloAvatar` | `core/avatar.py:114–715` | `602` | `11` |
| 11 | `FablesLiveExecutor` | `core/fables_live_executor.py:131–711` | `581` | `11` |
| 12 | `JarvisUI` | `ui.py:4782–5355` | `574` | `96` |
| 13 | `TaskManager` | `core/task_manager.py:66–606` | `541` | `26` |
| 14 | `PlaywrightBrowser` | `core/browser_automation.py:76–606` | `531` | `34` |

#### B. `silent_except_pass` (`except ...: pass` / `...`, `OBSERVED`)
- **Totale esatto nei `438` file `.py` di produzione**: **`181` occorrenze** distribuite su **`80` file unici** (vs `65` segnalazioni Ruff `SIM105` perché `SIM105` esclude alcuni blocchi multi-handler o `try/except/else`).
- **Distribuzione per tipo di eccezione soppressa**:
  - `except Exception: pass` -> **`127` (`70.2%`)**
  - `except ImportError: pass` -> `8`
  - `except ValueError: pass` -> `6`
  - `except FileNotFoundError: pass` -> `3`; `(TypeError, ValueError)` -> `3`; `OSError` -> `3`
  - `KeyboardInterrupt`, `TimeoutError`, `(psutil.Error, OSError)`, `BrokenPipeError`, `RuntimeError`, `WebSocketDisconnect` -> `2` ciascuno (`12` tot)
  - Altre 19 tuple/tipi specifici (inclusi `asyncio.CancelledError`, `queue.Full`, `LLMConfigError`, ecc.) -> `1` ciascuno (`19` tot)
- **Top 12 file di produzione per `silent_except_pass`**:
  1. `ui.py` (`14`)
  2. `dashboard/server.py` (`13`)
  3. `actions/game_updater.py` (`11`)
  4. `actions/browser_control.py` (`10`)
  5. `actions/open_app.py` (`7`)
  6. `actions/computer_settings.py` (`6`)
  7. `ui_components/hud_widgets.py` (`5`)
  8. `actions/computer_control.py` (`4`)
  9. `core/wake_word.py` (`4`)
  10. `plugins/gev_plugin.py` (`4`)
  11. `main.py`, `core/confirm.py`, `core/diagnostic_agent.py`, `core/hud_bridge.py`, `core/hw_metrics.py`, `core/llm_client.py`, `memory/config_manager.py`, `plugins/llm_api_bridge.py`, `providers/tts_piper.py` (`3` ciascuno)

#### C. Grafo Importazioni & Cicli (`[3163]` `import_cycles.py`, `OBSERVED`)
Analisi su tutti i `689` moduli (`1,661` archi interni) e focus sugli 8 package di produzione (`core/`, `runtime/`, `actions/`, `ui_components/`, `providers/`, `kernel/`, `orchestrator/`, `server/`):
- **Cicli a import-time (`IC01`, archi `top`-level)**: **`0`** (`exit 0`, sia a livello modulo sia a livello package).
- **Importazioni solo `TYPE_CHECKING` (`IC06`)**: **`18`** ignorate a runtime.
- **Cicli tramite import differiti in funzione (`IC02` / `IC03`) — `6` gruppi SCC trovati tutti dentro `core/`**:
  1. `[IC02]` `core.connectors` <-> `core.oauth_flow` (`core/connectors.py:183` deferred; `core/oauth_flow.py:286` deferred `resolve_oauth_client_secret`)
  2. `[IC03 + IC02]` **Tangle di `6` moduli**: `core.confirm`, `core.context_awareness`, `core.network_security`, `core.process_master`, `core.symbiosis_hub`, `core.system_pulse` — ciclo minimo `core.network_security` (`:1057`) <-> `core.symbiosis_hub` (`:49`), più `core/process_master.py:24` (`top` su `core.confirm`) e altri 6 archi differiti verso `get_symbiosis_hub` / `current_context`
  3. `[IC02]` `core.log_filters` <-> `core.logging_config` (`core/log_filters.py:9` `top` `RedactSensitiveFilter`; `core/logging_config.py:122` deferred `is_external`)
  4. `[IC02]` `core.make_pc_cad` <-> `core.viewer3d` (`core/make_pc_cad.py:13` `top` `MODELS_DIR`; `core/viewer3d.py:116` deferred `make_pc_cad`)
  5. `[IC02]` `core.local_3d_gen` <-> `core.model_gen` (`core/local_3d_gen.py:30` `top`; `core/model_gen.py:115` deferred)
  6. `[IC02]` `core.harness.eval` <-> `core.harness.judge` (`core/harness/judge.py:10` `top`; `core/harness/eval.py:63` deferred `RuleBasedJudge`)
- **Livello package (8 package target)**:
  - Archi `top`-level: `actions -> core` (`144`), `ui_components -> core` (`7`), `runtime -> core` (`5`), `server -> core` (`4`), `core -> kernel` (`1`), `orchestrator -> kernel` (`1`), `providers -> core` (`1`).
  - **1 SCC package con import differiti**: **`actions` <-> `core`** (esistono import differiti dentro `core/` verso `actions/`, mentre `actions/` importa `core/` al top level in 144 moduli).

#### D. Large Files & Repo Bloat (`[3235]` `repo_bloat.py` + Footprint Disco, `OBSERVED`)
- **Storia Git (`git rev-list --objects --all`)**: `4,487` path (`4,387` in `HEAD`), `6,363` blob unici, **`402.86 MB` (`402,861,395` B)** non compressi, **`30.57 MB` (`30,566,626` B)** solo in storia (cancellati da `HEAD`), **`227.36 MB` (`227,361,792` B)** pack su disco (`.git` totale `228.36 MB`).
- **Findings `[3235]` (`--threshold-mb 1`)**:
  - `B01` (**3 file cancellati da HEAD ma in history**): `struttura_progetto.txt` (`2.99 MB`), `struttura_progetto1.txt` (`2.98 MB`), `logs/jarvis.session.jsonl` (`18` versioni, `17.66 MB` cumulativi / `1.68 MB` max).
  - `B02` (**47 file `>= 1 MB` in HEAD**): guidati da `my-prompt-library/PROMPTS.md` (`12.81 MB`), `my-prompt-library/prompts.csv` (`12.47 MB`), `my-prompt-library/public/book-pdf/*.pdf` (`14+` PDF multilingua, fino a `11.83 MB`), `my-prompt-library/public/animation.mp4` (`6.42 MB`), `gods-eye-view-main/_gev-clone/docs/media/*.gif` (10+ GIF fino a `8.55 MB`), `gods-eye-view-main/_gev-clone/src/data/local_data/...` (`names.json` `3.86 MB`, `states_provinces.json` `3.65 MB`), `assets/viewer3d/viewer.bundle.js` (`2.94 MB`, 3 versioni = `8.83 MB` in storia).
  - `B04` (**2 cartelle build/dist committate**): `jarvis-hud-react/dist/` (`5` file in HEAD, `286.9 KB`), `gods-eye-view-main/_gev-clone/build/` (`5` file in HEAD, `17.1 KB`).
  - `B05` (**file tipo credenziali in storia Git**): **`0`** rilevati dallo scanner di nomi di `repo_bloat.py`.
- **Footprint Totale su Disco (incluse directory git-ignored / submodule)**:
  1. `my-prompt-library/` — **`3.53 GB`** (`3,533,724,584` B): include submodule `.git/objects/pack/*.pack` (`970.05 MB`!) + doppi `node_modules/` (`my-prompt-library/node_modules` e `my-prompt-library/prompts.chat/node_modules` con `@next/swc` `125.2 MB` x2, `@swc/core` `37.7 MB` x2, Prisma engines `21.2 MB` x6).
  2. `.venv/` — **`2.47 GB`** (`2,465,534,589` B): `torch_cpu.dll` (`309.5 MB`), `Qt6WebEngineCore.dll` (`203.4 MB`), `llvmlite.dll` (`120.4 MB`), `playwright/driver/node.exe` (`93.9 MB`), `cv2.pyd` (`86.3 MB`), `ctranslate2.dll` (`61.3 MB`).
  3. `gods-eye-view-main/` — **`601.67 MB`** (`601,668,589` B): include `.node/node.exe` (`91.38 MB`), `eccodes.wasm` (`39.58 MB`), `cesium.js.map` (`20.04 MB`), `dist/` + `9` `.glb` in `dist/models/` e `9` `.glb` duplicati in `public/models/`.
  4. `.git` — **`228.36 MB`**.
  5. `jarvis-hud-react/` — **`106.86 MB`** (praticamente tutto `node_modules/` incluso `@rolldown/binding` `23.15 MB` per servire un `dist/` orfano da `293.7 KB` senza `src/`!).
  6. `n8n-data/` — **`54.48 MB`**, `assets/` — **`44.95 MB`** (include `viewer3d/node_modules` + `pc.glb` `46.1 KB`), `tests/` — **`39.08 MB`**, `logs/` — **`22.66 MB`**.

---

## 3. Ispezione Completa `/reverse-engineer-anything` (REA) (`SPEC.md` §3.2)

### 3.1 Riepilogo Target REA, Evidence ID & Confini

| # | Artefatto Target | Tool / Metodo Eseguito | `Evidence ID` / SHA-256 | Search Boundary & Stato Copertura |
|---|---|---|---|---|
| **a** | `jarvis-hud-react\dist` | REA `analyze_javascript_application` (`max_heap_mb: 4096`) + `inspect_analysis_view(summary)` + scan statico inerte | `ev_6d817822b931cec2a3d8e2a08287c8944506265de790ef33af771382a96ed136` / `ev_799cff2918c21b3fda43ec6f47f987bffa46df039d1c2aa4c3a0baf5639ddeb6`<br>Root SHA-256: `718bec2bf46ff1d82461cb327d082fad9ac17c2b425904c727910dfe1afe528e` | **Partial (OOM worker)** su `index-CmsnDN1r.js` anche a `4096 MiB`; inventario completo (`2` file rilevanti, `250,332` B) + scan letterale statico completo su `index-CmsnDN1r.js` (`249,866` B). |
| **b** | `assets\viewer3d` (`src/viewer.js` vs `viewer.bundle.js`) | REA `analyze_javascript_application` (`source_paths`, `max_heap_mb: 4096`) + `inspect_analysis_view` (`summary`, `page`, `javascript-facts`, `references`) + check cross-boundary `core/viewer3d.py` & `ui.py` | `ev_ba4680b081df21a6074785b6c7a0b8b88c6da04fd52d8701ad42739dfc94d4a6` / `ev_1f4d49346de0aa838b19466599b54cc3b255f4507549ffa7f6703c500175c245` / `ev_668af5d0...` / `ev_73480504...`<br>Root SHA-256: `c2f1fe8c992d23760367716d8db52e3170f3688e23aaa7cafbf348a8293ee681` | **Partial per `source_paths`** (`package.json`, `index.html`, `src/viewer.js`, `viewer.bundle.js` analizzati: `206,731` nodi AST, `40` findings; `1,312` file in `node_modules` esclusi). |
| **c** | 5 `.wasm` (`assets\viewer3d\draco\draco_decoder.wasm` + 4 Cesium in `_gev-clone\dist\cesium\ThirdParty\`) | REA `inspect_wasm_artifact` + Parser binario WASM statico read-only | Errore REA `capability_unavailable` (`REA_WABT_BIN_DIRECTORY` non configurato) | Intestazioni magiche (`\x00asm` v1), SHA-256 e sezioni binarie (`type..data`, `custom`) **verificati**; disassemblaggio WAT / nomi import-export **UNKNOWN** senza WABT `1.0.42`. |
| **d** | `gods-eye-view-main\_gev-clone\dist` vs `_gev-clone\src` | REA `analyze_javascript_application` (`source_paths` non-Cesium, `max_heap_mb: 4096`) + `inspect_analysis_view` + parity check `package.json` / `index.html` / mtime | `ev_1d1a05e6de85f4806445a1b0d7558781dc140d4ebda83d8828ffed02943f06c9` / `ev_4fb84cb5f00ee5e41f8ffad31baf7aa0d65d28c386624ec9558cdf2bfd852c61` / `ev_f05d900f...` / `ev_9b765d6f...`<br>Root SHA-256: `e0253ca77a4288cdc9dc45e097417438094a9a8dee883c258354bdf8173a2a80` | **Partial per `source_paths`** (`8` file app/worker core: `6.38 MB`, `954,180` nodi AST, `340` findings; `153` file statici/Cesium esclusi dal parse AST). |
| **e** | `data/agent_os.db`, `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`, `n8n-data\.n8n\database.sqlite` | REA `inspect_sqlite_database` + Fallback `sqlite3 ?mode=ro` (`sqlite_master` + `PRAGMA` + `COUNT(*)` — **zero row payload**) | Errore REA `capability_unavailable` (`Node.js v24.13.1 < 24.15` privo di `DatabaseSync.limits`)<br>SHA-256 verificati in §3.2e | **Schema completo, indici, journal mode, WAL/SHM e conteggi aggregati verificati**; zero letture di payload testuali/credenziali. |
| **f** | `sidecars\dotnet` & `sidecars\rust` | Verifica filesystem + toolchain (`BASELINE_TELEMETRY.md` + `sidecars/smoke.py`, `.csproj`, `Cargo.toml`) | Nessun binario presente (`0` `.exe`/`.dll`/`.so`/`.dylib`) | **Source-Only / Build Target Not Present** (nessun `open_binary` invocato). |

---

### 3.2 Analisi Dettagliata per Target REA (`OBSERVED` vs `INFERRED` vs `UNKNOWN`)

#### (a) `jarvis-hud-react\dist` — Bundle React Orfano senza `src/`
- **OBSERVED**:
  - `jarvis-hud-react/` contiene `dist/` (`5` file: `index.html` `466 B`, `favicon.svg` `9,522 B`, `icons.svg` `5,031 B`, `assets/index-BCh84v7N.css` `28,858 B`, `assets/index-CmsnDN1r.js` `249,866 B`, SHA-256 `cf8a67189819e11343e88b84efa1cc2559e3823b9319cba46ee41d5a711195d4`) e `node_modules/` (`~106.5 MB`), ma **nessuna directory `src/`** e nessun `package.json` visibile nel tree di lavoro.
  - Il bundle JS minificato provoca `Resource constraint` (heap exhaustion del worker REA anche a `max_heap_mb: 4096` / `4,320,133,120 B`, `ev_6d817822...` -> `skipped_javascript_files: 1`, `visited_ast_nodes: 0`, `1` application unknown + `12` semantic unknowns).
  - La scansione letterale inerte di `index-CmsnDN1r.js` rileva:
    * Runtime **React `19.3.1`** (`title` in `index.html`: `jarvis-hud-react`).
    * Comunicazione bridge verso `` `ws://${window.location.host}/ws` `` e helper `fetch(e, t)` con errore `"Bridge non connesso. Controlla npm run boot."`.
    * Provider TTS configurati in UI: `Browser Voice`, `Fish Audio`, `ElevenLabs`, `Kokoro` (`"Kokoro deve essere già avviato in locale su 127.0.0.1:8880."`, `"Richiede il server locale sulla porta 8880"`).
    * Schermata `Connections` con riferimenti `Instagram`, `YouTube` e stringa `"Il bridge usa il SecretStore già presente in Jarvis VII ("`.
    * Chiavi `localStorage`: `jarvis-browser-voice`, `jarvis-pinned-skills`, `jarvis-voice-id`, `jarvis-voice-provider`.
    * Logo SVG `NEURAL CORE` / `JARVIS` (`viewBox="0 0 600 600"`).
  - Ricerca su tutto il codice Python/config/CI del repository: **zero file di produzione importano, servono o referenziano `jarvis-hud-react/` o `index-CmsnDN1r.js`** (le uniche citazioni stanno in `MANUALE_AMBIENTAZIONE.md`, `docs/`, e nella lista `--exclude` di `.github/workflows/quality-tests.yml`).
- **INFERRED**:
  - `jarvis-hud-react` è un **prototipo legacy React+Vite dismesso** costruito attorno a un vecchio script `npm run boot` + server TTS Kokoro su `:8880` e WebSocket `/ws`, completamente sostituito dall'architettura Qt6/PyQt6 attuale (`ui.py`, `Mark-LVIII Deck`, `NativeJarvisHud`, `hybrid_center.py`). La sua permanenza + `node_modules/` pesa `106.86 MB` inutilizzati su disco (`B04` in git per `dist/`).
- **UNKNOWN**:
  - AST semantico completo di `index-CmsnDN1r.js` tramite worker REA (bloccato da OOM su file minificato single-line) e storia dei sorgenti originali `src/` (mai committati in questo repository).

#### (b) `assets\viewer3d\viewer.bundle.js` vs `assets\viewer3d\src\viewer.js`
- **OBSERVED**:
  - Manifest `assets/viewer3d/package.json`: `"name": "jarvis-viewer3d"`, `three: "0.186.1"`, `@dimforge/rapier3d-compat: "0.19.3"`, `esbuild: "0.25.11"`.
  - REA (`ev_ba4680b0...`, `206,731` AST nodi, `40` findings) analizza `package.json`, `index.html`, `src/viewer.js` (`44,062 B` su disco, `1,129` LOC, SHA-256 `3a74ede5...`) e `viewer.bundle.js` (`2,941,292 B`, `4,252` LOC, SHA-256 `b39768de...`).
  - `src/viewer.js` importa `three`, `GLTFLoader`, `DRACOLoader`, `MeshoptDecoder`, `OrbitControls`, `RGBELoader`, `@dimforge/rapier3d-compat` (`ev_73480504...`); `viewer.bundle.js` inizia con IIFE esbuild minificato (`(()=>{var nB={LEFT:0...`) e istanzia `new Worker(this.workerSourceURL)` (`jag_node_631b001b...`, line `4221` di `viewer.bundle.js`).
  - Timestamp su disco: `viewer.bundle.js` è più recente di `src/viewer.js` di `+12.85s` (quindi il bundle è stato rigenerato dopo l'ultima modifica a `src/viewer.js`).
  - **Gap di contratto cross-boundary rilevato**: `core/viewer3d.py:17-36` definisce `ALLOWED` con **`18` metodi**, e `ui.py:4832-4839` (`viewer3d_screenshot`) invoca `self.viewer3d_call("screenshot", [])` attendendo il messaggio `screenshot` a `ui.py:1895`. Tuttavia, **né `assets/viewer3d/src/viewer.js:1040-1120` né `assets/viewer3d/viewer.bundle.js` implementano o espongono `screenshot`** (presenti `17/18` metodi: `flyTo`, `addMarker`, `clearMarkers`, `spin`, `setFlights`, `clearFlights`, `loadModel`, `clearModel`, `explodeModel`, `highlightPart`, `setHologram`, `setMaterialStyle`, `setPartInfo`, `setControls`, `setClipping`, `applyPhysics`, `setHudState`; `screenshot` è **assente** in entrambi).
- **INFERRED**:
  - Il build esbuild `src/viewer.js -> viewer.bundle.js` è sincronizzato (`+12.85s`), ma **il contratto `core/viewer3d.py:ALLOWED["screenshot"]` <-> `ui.py:4839` è rotto a monte già in `src/viewer.js`**, rendendo `viewer3d_screenshot()` destinato a timeout (`10.0s`) se invocato in Qt WebEngine (`DA VALIDARE LIVE`).
- **UNKNOWN**:
  - Copertura semantica completa di tutte le relazioni interne di `three` + `rapier3d` dentro `viewer.bundle.js` (`37,398` semantic unknowns / truncation ai limiti `20,000` nodi per file e `100,000` globali).

#### (c) Artefatti WebAssembly (`draco_decoder.wasm` & `cesium/ThirdParty/*.wasm`)
- **OBSERVED**:
  - `inspect_wasm_artifact` su `assets/viewer3d/draco/draco_decoder.wasm` ha restituito `capability_unavailable` perché `REA_WABT_BIN_DIRECTORY` non è configurato con WABT `1.0.42`.
  - L'ispezione binaria statica read-only (header `\x00asm` version `1`) conferma integrità strutturale di tutti e **5 i moduli WASM**:

| File WASM | Dimensione (B) | SHA-256 | Sezioni Presenti (`payload_bytes`) | Custom Sections |
|---|---:|---|---|---|
| `assets/viewer3d/draco/draco_decoder.wasm` | `192,420` | `a680d927bed9cb864ddbd63521868891af2bfbe755092761b4837487618df8ac` | `type(132), import(25), function(435), table(7), memory(7), global(8), export(794), element(505), code(179881), data(10591)` | Nessuna |
| `gods-eye-view-main/_gev-clone/dist/cesium/ThirdParty/basis_transcoder.wasm` | `500,839` | `96849a2719b431008533806199ad4e513ef5a5f632b87e452fb1eea961d5730e` | `type(388), import(217), function(241), table(7), memory(7), global(9), export(37), element(280), code(204434), data(295183)` | Nessuna |
| `gods-eye-view-main/_gev-clone/dist/cesium/ThirdParty/draco_decoder.wasm` | `285,948` | `2516a4e43526d71787bf2f678f951329f7f858f8f15f42d4bc9e370b31a0da3a` | `type(148), import(43), function(517), table(7), memory(7), global(8), export(811), element(647), code(269244), data(14481)` | Nessuna |
| `gods-eye-view-main/_gev-clone/dist/cesium/ThirdParty/wasm_splats_bg.wasm` | `26,522` | `530cb068ddd94b7267db1e1690ebdfcd94c552b2886d79398438841c42a1a14d` | `type(207), import(443), function(73), table(9), memory(3), global(15), export(276), element(36), code(22845), data(2371), custom(124+82)` | `producers`, `target_features` |
| `gods-eye-view-main/_gev-clone/dist/cesium/ThirdParty/zip-module.wasm` | `50,264` | `d5f896af3951ccf51c8ac79e2871eab92a55b891efeadc67d4057277cb87a154` | `type(69), function(66), table(5), memory(6), global(8), export(522), element(18), code(45729), data(3811)` | Nessuna (`0` import esterni) |

  - Nota aggiuntiva da bloat scan: `assets/viewer3d/draco/draco_decoder.wasm` (`192 KB`) e `cesium/ThirdParty/draco_decoder.wasm` (`286 KB`) hanno hash/dimensioni diversi; esiste inoltre `eccodes.wasm` (`39.58 MB`) in `gods-eye-view-main/_gev-clone/node_modules/@meri-imperiumi/eccodes-wasm/`.
- **UNKNOWN**:
  - Interfacce simboliche esatte (nomi import/export decodificati in WAT) e verifica `wasm-validate` tramite WABT `1.0.42` (`REA_WABT_BIN_DIRECTORY` mancante).

#### (d) `gods-eye-view-main\_gev-clone\dist` vs `_gev-clone\src`
- **OBSERVED**:
  - `gods-eye-view-main/_gev-clone` è un checkout di `gods-eye-view` `v0.2.1` (`cesium ^1.124.0`, `vite ^6.0.0`, `hls.js ^1.7.3`, `egm96-universal ^1.1.1`, `satellite.js ^6.0.2`), lanciato da `plugins/gev_plugin.py:29` sulla porta `4173` (`http://127.0.0.1:4173/`) usando la copia Node locale `.node/node.exe` (`91.38 MB`).
  - REA (`ev_1d1a05e6...`, `954,180` AST nodi, `340` findings) su `dist/index.html` e i 7 bundle core (`assets/index-B8Dsdxi-.js`, `assets/index-CxDq13pP.js`, `assets/services-UupdvQbI.js`, `assets/places-dpiaAJAI.js`, `assets/sdr.worker-DkgJubnS.js`, `assets/egm96-universal.esm-D6y_VLZc.js`, `assets/hls-bsuTaLC4.js`) rileva:
    * Entry HTML allineato (`dist/index.html` carica `/cesium/Cesium.js` + `/assets/index-B8Dsdxi-.js` + `/assets/index-jCj1pn04.css`, con blocchi Cockpit HUD, Sonar, Detection, Radio, Context, Signal Stream).
    * Dynamic import `assets/index-B8Dsdxi-.js` -> `assets/index-CxDq13pP.js` (`jag_node_08fd4255...`) ed export `LIMIT_SCHEMA`, `toFunctionOutput` in `index-CxDq13pP.js`.
    * `2` `sender_validation_observations` statiche rilevate da REA nei bundle (`ev_4fb84cb5...`).
    * Modifica timestamp: `dist/index.html` ha `mtime` più recente dell'ultimo file in `src/` di `+1,548,701.6s` (`~17.9` giorni), quindi `dist/` non presenta segnali di drift posteriore rispetto a `src/`.
- **INFERRED**:
  - Il build Vite `dist/` servito da `plugins/gev_plugin.py` è coerente e aggiornato rispetto ai sorgenti `_gev-clone/src/`, anche se `engines.node` in `package.json:18` richiede `>=24.14.0` mentre il sistema ospite usa `v24.13.1` (`BASELINE_TELEMETRY.md:53` — da verificare live la versione di `.node/node.exe`).
- **UNKNOWN**:
  - Comportamento runtime effettivo dei `153` file non selezionati (incluso `dist/cesium/` vendor) e verifica endpoint MCP/live di `plugins/gev_plugin.py` su `:4173` (`DA VALIDARE LIVE`).

#### (e) Database SQLite Locali (Solo Schema, Indici, WAL & Conteggi Aggregati — Zero Payload)
`inspect_sqlite_database` ha restituito `capability_unavailable` (Node.js host `v24.13.1 < 24.15`, privo di `DatabaseSync.limits`). L'ispezione è stata eseguita in sola lettura URI (`sqlite3 ...?mode=ro`) interrogando **esclusivamente** `sqlite_master`, `PRAGMA table_info`, `PRAGMA journal_mode` e `SELECT COUNT(*)`:

| DB Path | Size (B) | SHA-256 (primi 16 hex) | `journal_mode` | WAL / SHM su Disco | Tabelle / Indici | Righe Totali | Dettaglio Tabelle Popolate (`COUNT(*)`) |
|---|---:|---|---|---|---|---:|---|
| `data/agent_os.db` | `16,384` | `9636ae23198d5dc0...` | `delete` | No (`0 B`) | `2` / `0` | **`0`** | Tutte vuote: `tasks` (`6` col, `0`), `steps` (`6` col, `0`). |
| `C:\Users\PC\AppData\Local\Jarvis VII\state\workflows.sqlite3` | `184,320` | `21c26dc840c0b6b6...` | `wal` | No (`0 B`, checkpoint pulito) | `15` / `0` | **`112`** | `server_heartbeats`: `64`, `workflow_steps`: `32`, `workflow_events`: `7`, `terminal_policies`: `4`, `workflows`: `2`, `workflow_context`: `2`, `copilot_handoffs`: `1`. **8 vuote**: `jarvis_checkpoints`, `jarvis_intellectual_events`, `jarvis_memory`, `jarvis_records`, `kg_edges`, `kg_nodes`, `server_tasks`, `terminal_overrides`. |
| `n8n-data\.n8n\database.sqlite` | `2,469,888` | `a76158a13a923cd4...` | `wal` | **Sì!** `-wal` = **`4,136,512 B`** (`e6e145e82bd5282e...`), `-shm` = `32,768 B` | `166` / `221` | **`1,366`** | Solo seed/sistema (`12` tabelle): `role_scope`: `730`, `migrations`: `306`, `scope`: `218`, `mcp_registry_server`: `79`, `role`: `15`, `deployment_key`: `8`, `settings`: `5`, `user`: `1`, `project`: `1`, `project_relation`: `1`, `instance_version_history`: `1`, `trusted_source`: `1`. **`154` tabelle vuote** (incl. `workflow_entity=0`, `execution_entity=0`, `credentials_entity=0`). |

- **INFERRED**:
  - `workflows.sqlite3` contiene stato reale di `server_heartbeats`, `workflows` e `copilot_bridge` (`copilot_handoffs=1`), mentre `jarvis_memory`, `kg_nodes/kg_edges` e `jarvis_intellectual_events` hanno `0` righe (quindi l'uso prevalente di memoria/pattern resta ancora sui JSON in `memory/`).
  - `n8n-data/.n8n/database.sqlite` ha un file `-wal` non checkpointato da **`4.14 MB`** (più grande del DB stesso) pur avendo **`0` workflow utente** configurati.
  - `data/agent_os.db` ha `0` righe ed è uno snapshot vuoto (schema `tasks` + `steps` creato ma non popolato in sessione attiva).

#### (f) `sidecars\dotnet` & `sidecars\rust`
- **OBSERVED**:
  - Presenti solo file sorgente e di test: `sidecars/smoke.py` (`92` LOC, JSON-RPC v1 health probe con `JARVIS_POLYGLOT_TOKEN` + `JARVIS_SIDECAR_PORT`), `sidecars/dotnet/Jarvis.Sidecar.csproj` (`net8.0`), `sidecars/dotnet/Program.cs` (`5,038 B`), `sidecars/rust/Cargo.toml` (`serde_json = "1"`), `sidecars/rust/src/main.rs` (`3,537 B`).
  - **0 binari compilati** (`.exe`, `.dll`, `.pdb`, `.so`, `.dylib`) trovati su disco; toolchain `rustc` assente e `.NET SDK` assente (`BASELINE_TELEMETRY.md:54-55, 239-244`).
  - Stato REA: **`Source-Only / Build Target Not Present`** (nessuna chiamata `open_binary` applicabile).

---

### 3.3 Reverse-Prompting Strutturale: `core/prompt.txt` vs `my-prompt-library` (`[214]`, `[2421]`, `prompt-lookup`, `prompt-manager`)

Applicando `[214]` (*Reverse Prompt Engineer*) e `[2421]` (*Reverse Prompt*) a `core/prompt.txt` (`323` righe, `32,275` caratteri, `32,418` B) e confrontandolo con i `3,259` record di `my-prompt-library/prompts.csv` (`2,844` `TEXT`, `394` `STRUCTURED`, `21` `IMAGE`; `930` con prefisso `Act as ...`) e gli schemi `prompts.chat` (`quality-check.prompt.yml`, `improve-prompt.prompt.yml`):

1. **Prompt Originario Ricostruito (`INFERRED` da `core/prompt.txt`)**:
   > *"Agisci come System Prompt Architect per un assistente vocale/agentico Windows bilingue (IT/EN) chiamato Jarvis, con doppio backend (Gemini Live cloud + Ollama/Qwen locale), controllo desktop/browser/giochi/3D/GEV, delega background worker, integrazione Copilot handoff e guardrail di sicurezza su dati non attendibili (`<<<UNTRUSTED>>>`). Evolvi iterativamente il prompt accumulando tutte le regole operative, di routing tool e di persona in un unico file `core/prompt.txt`."*
2. **Confronto Strutturale (`OBSERVED`)**:
   - **Monolite cumulativo vs Template modulari**: `core/prompt.txt` fonde **12+ layer eterogenei** in un singolo blocco da `32.4 KB` (`IDENTITY`, `EXECUTION RULES`, `[GLOBAL EXECUTION DIRECTIVE]`, `[UNIVERSAL AI FRAMEWORK]`, `WORLD MODEL`, `BRAIN ROUTER`, `LANGUAGE`, `TOOL ROUTING`, `SECURITY BOUNDARY`, `# MASTER PROMPT — JARVIS INTELLECTUAL & AGENTIC CORE`, `DELEGA DEI TASK IN BACKGROUND`, `FORMATO DI RISPOSTA`). Al contrario, `my-prompt-library/src/lib/ai/*.prompt.yml` isola ogni responsabilità in YAML con `model`, `modelParameters` (`temperature`, `maxTokens`), `messages` (`system`/`user`), variabili tipizzate `{{var}}` / `${var}` e `testData` di regressione (`quality-check.prompt.yml:56-62`).
   - **Conflitti interni rilevati in `core/prompt.txt` (`OBSERVED`)**:
     * *Lingua*: `LANGUAGE` (righe 68–73) ordina di rispondere sempre nella lingua dell'ultimo messaggio utente, ma la riga 74 impone *"Lingua di risposta: italiano. Rispondi SEMPRE in italiano"*.
     * *Conferme vs Auto-approval*: riga 25 dichiara *"JARVIS approves tool actions automatically, so never ask the user to confirm"* (eccetto `restart`/`shutdown`/`toggle_wifi`), mentre riga 10 (terminal app launch), riga 61 (terminale), riga 125 (`app_launcher`) e riga 284 richiedono conferma esplicita; riga 25 contiene persino una `"Legacy note:"` inline.
     * *Lunghezza & Stile*: riga 54 dice *"Match response length to the task"* mentre righe 293–305 impongono un template fisso a 8 sezioni (`Sintesi esecutiva`, `Handoff a Copilot`, `Stato del mondo Fables...`) nato per la modalità Master Intellectual Core.
     * *Ruolo Coding*: riga 22–23 dà istruzioni dettagliate per creare script `.py` (`terminal_assistant action=create_python`), mentre riga 131 dichiara *"Non sei un coding agent ... l'implementazione del codice è delegata a Copilot"*.
   - **Leva di miglioramento da `improve-prompt.prompt.yml` & `prompt-manager.md`**: separare `core/prompt.txt` in prompt componibili per modalità (Voice Fast-Path vs Intellectual/Research Mode vs Fables Mode), sostituire le note legacy con variabili/sezioni condizionali, e introdurre `testData` deterministici stile `quality-check.prompt.yml` nei test eval (`tests/eval/harness_suite.yaml`).

---

## 4. Evidence Ledger & Unknown Ledger REA

### 4.1 Evidence Ledger

| Evidence ID | Target | Tool Usato | Search Boundary | `OBSERVED` (Fatti Verificati) | `INFERRED` (Conclusioni) |
|---|---|---|---|---|---|
| `EV-M0-01` (`ev_6d817822...` / `ev_799cff29...`) | `jarvis-hud-react\dist` | `analyze_javascript_application` (`max_heap_mb: 4096`) + `inspect_analysis_view(summary)` + scan stringhe inerti | Directory `dist/` (`2` file rilevanti, `250,332` B); worker OOM su `index-CmsnDN1r.js`; grep sull'intero repo | React `19.3.1`, `ws://${window.location.host}/ws`, Kokoro `127.0.0.1:8880`, `npm run boot`, `Instagram`/`YouTube` Connectors; `0` import in codice Python | Bundle prototipo legacy orfano (senza `src/`), dismesso e rimpiazzato da PyQt6; candidato a rimozione |
| `EV-M0-02` (`ev_ba4680b0...` / `ev_1f4d4934...` / `ev_668af5d0...` / `ev_73480504...`) | `assets\viewer3d` (`src/viewer.js` vs `viewer.bundle.js`) | `analyze_javascript_application` (`source_paths`, `max_heap_mb: 4096`) + `inspect_analysis_view` + diff con `core/viewer3d.py` & `ui.py` | `4` file selezionati (`2,986,526` B, `206,731` AST nodi); `1,312` file `node_modules` fuori scope | Bundle esbuild (`+12.85s` vs `src`), `three 0.186.1`, `rapier3d 0.19.3`, `new Worker(...)`; `17/18` metodi `ALLOWED` presenti; **`screenshot` assente sia in `src/viewer.js` che in `viewer.bundle.js`** | Build allineato al sorgente, ma **`ui.py:4839` (`viewer3d_screenshot`) è disallineato dal runtime JS** (bug di contratto) |
| `EV-M0-03` | `5` `.wasm` (`viewer3d/draco` + `_gev-clone/dist/cesium/ThirdParty`) | `inspect_wasm_artifact` (errore WABT) + Parser binario WASM read-only | Header `\x00asm` v1, SHA-256 e sezioni binarie di tutti i 5 file | Tutti i 5 `.wasm` hanno header valido v1 e sezioni integre; `wasm_splats_bg.wasm` espone custom sections `producers`/`target_features`; `zip-module.wasm` ha `0` import | Artefatti binari non corrotti; `viewer3d` e Cesium usano build diverse di `draco_decoder.wasm` (`192 KB` vs `286 KB`) |
| `EV-M0-04` (`ev_1d1a05e6...` / `ev_4fb84cb5...` / `ev_f05d900f...` / `ev_9b765d6f...`) | `gods-eye-view-main\_gev-clone\dist` vs `src` | `analyze_javascript_application` (`source_paths`, `max_heap_mb: 4096`) + `inspect_analysis_view` + check mtime/HTML | `8` file non-Cesium (`6,376,299` B, `954,180` nodi AST); `153` file statici/Cesium fuori scope | `dist/index.html` e chunk `index-B8Dsdxi-.js` / `index-CxDq13pP.js` coerenti con `package.json` (`v0.2.1`, Cesium `1.124.0`, Vite `6.0.0`); `dist` più recente di `src` (`+17.9g`) | Nessun drift statico rilevato tra `_gev-clone/src` e `dist/` servito da `gev_plugin.py:4173` |
| `EV-M0-05` | `data/agent_os.db`, `workflows.sqlite3`, `n8n-data/.n8n/database.sqlite` | `inspect_sqlite_database` (errore Node `<24.15`) + `sqlite3 ?mode=ro` schema & `COUNT(*)` | Solo `sqlite_master`, `PRAGMA`, `COUNT(*)`; zero row payload | `agent_os.db`: 2 tab, `0` righe; `workflows.sqlite3`: 15 tab, `112` righe (no WAL attivo); `n8n`: 166 tab, `1,366` righe seed (`0` workflow), **WAL attivo `4.14 MB`** | Persistenza runtime reale concentrata in `workflows.sqlite3` (`heartbeats`/`workflows`/`handoffs`), mentre `n8n` è inizializzato ma inutilizzato con WAL pendente |
| `EV-M0-06` | `sidecars\dotnet` & `sidecars\rust` | Inventario filesystem + check toolchain | Directory `sidecars/` + `rustc`/`dotnet` | `0` binari compilati; assenza di `rustc` e `.NET SDK` sul sistema | Target puramente `Source-Only`; test e bridge live sidecar non eseguibili nell'ambiente corrente |
| `EV-M0-07` | Repository completo `.py` + `.git` + `core/prompt.txt` | AST (`m0_telemetry.py`), `compileall`, `[3163]`, `[3194]`, `[3235]`, `ruff`, `pytest` | `689` `.py` (`438` prod), `4,487` git paths, `prompts.csv` (`3,259` righe) | `compileall` OK, Ruff gate OK (`831` full), `2699/2720` pass (`1` order-dependent), `181` `silent_except_pass`, `0` `IC01`, `6` `IC02/IC03`, `4.49 GB` pack/submoduli (`my-prompt-library` `3.53 GB`) | Debito tecnico concentrato in `main.py`/`ui.py` (churn score `3003`/`1444`), `181` silent catch, bloat disco in `my-prompt-library` e `jarvis-hud-react/node_modules` |

### 4.2 Unknown Ledger (`UNKNOWN` & `DA VALIDARE LIVE`)

| ID | Voce Sconosciuta (`UNKNOWN`) | Causa / Limite Tecnico | Verifica Esatta Richiesta (`DA VALIDARE LIVE` / Tooling) |
|---|---|---|---|
| `UNK-M0-01` | AST completo e call-graph interno di `jarvis-hud-react/dist/assets/index-CmsnDN1r.js` | Worker JS REA ha esaurito la memoria (`4096 MiB` limit) su bundle minificato single-line (`ev_6d817822...`) | Eseguire `recover_javascript_sources` (richiede Wakaru su Linux x64) o pretty-print/unbundle offline prima di ripassare a `analyze_javascript_application` |
| `UNK-M0-02` | Import/export WAT simbolici e validazione formale dei `5` file `.wasm` | Variabile `REA_WABT_BIN_DIRECTORY` non configurata e WABT `1.0.42` assente su host | Installare WABT `1.0.42`, impostare `REA_WABT_BIN_DIRECTORY` e rieseguire `inspect_wasm_artifact(detail="summary")` sui 5 `.wasm` |
| `UNK-M0-03` | Ispezione REA nativa SQLite con limiti `DatabaseSync.limits` + contenuto testuale record | Host Node.js `v24.13.1` (`< 24.15`); inoltre lettura payload vietata da policy privacy/segreti | Aggiornare Node.js a `>=24.15` (o `26+`) per abilitare `inspect_sqlite_database` senza alterare il divieto di dump PII |
| `UNK-M0-04` | Comportamento a runtime di `ui.py:4832` (`viewer3d_screenshot()`) e WebGL/Rapier in Qt WebEngine | Analisi statica non esegue Qt WebEngine né `viewer.bundle.js` | `DA VALIDARE LIVE`: test runtime di `viewer_3d` in sessione Qt per confermare timeout/errore di `screenshot` e corretto boot `rapier_wasm3d` |
| `UNK-M0-05` | Versione runtime esatta e avvio HTTP/MCP di `gods-eye-view-main/_gev-clone/.node/node.exe` su `:4173` | Nessun processo GEV avviato in M0 (solo analisi statica di `dist/`) | `DA VALIDARE LIVE`: `.\gods-eye-view-main\_gev-clone\.node\node.exe --version` e smoke test `plugins/gev_plugin.py` su `:4173` |
| `UNK-M0-06` | Esecuzione reale e comportamento JSON-RPC v1 dei sidecar Rust e .NET | Toolchain `rustc` e `.NET SDK` assenti; `0` binari compilati | Installare `rustup` + `.NET 8 SDK`, compilare i sidecar ed eseguire `.\.venv\Scripts\python.exe sidecars\smoke.py` + test `@requires_sidecar_binary` |
| `UNK-M0-07` | Copertura dinamica / reachability dei `153` file esclusi in `_gev-clone/dist/cesium/` e `1,312` file in `assets/viewer3d/node_modules/` | `source_paths` selettivo usato per evitare timeout >3m su vendor bundle | Copertura di vendor noto (`three`, `cesium`); eventuale audit MIR/CVE solo su manifest `package-lock.json` |
