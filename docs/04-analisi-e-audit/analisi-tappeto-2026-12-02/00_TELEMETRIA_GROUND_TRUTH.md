# 00 — Telemetria Ground-Truth di JARVIS VII

- **Repository**: `C:\Users\PC\Downloads\jarvis-vii-app`
- **Interprete verifiche**: `C:\Users\PC\Downloads\jarvis-vii-app\.venv\Scripts\python.exe`
- **Libreria prompt**: `C:\Users\PC\Downloads\jarvis-vii-app\my-prompt-library\prompts.csv` (3259 righe)

## 1. Mappatura Prompt Estratti da `my-prompt-library/prompts.csv`

| Track | Report Target | CSV Row | Nome Prompt (`act`) | `for_devs` | Caratteri |
|---|---|---:|---|---|---:|
| `track_01` | `01_DIAGNOSTICO_FORENSE.md` | `1429` | Repository Indexer Agent Role | `TRUE` | 20783 |
| `track_01` | `01_DIAGNOSTICO_FORENSE.md` | `1317` | Comprehensive Python Codebase Review - Forensic-Level Analysis Prompt | `FALSE` | 34670 |
| `track_01` | `01_DIAGNOSTICO_FORENSE.md` | `1906` | Codebase Ecosystem Atlas | `FALSE` | 21635 |
| `track_02` | `02_DEBUGGER_RCA.md` | `1422` | Root Cause Analysis Agent Role | `TRUE` | 22894 |
| `track_02` | `02_DEBUGGER_RCA.md` | `1427` | Bug Risk Analyst Agent Role | `TRUE` | 21229 |
| `track_02` | `02_DEBUGGER_RCA.md` | `1418` | Error Handler Agent Role | `TRUE` | 12613 |
| `track_02` | `02_DEBUGGER_RCA.md` | `318` | Comprehensive Repository Analysis and Bug Fixing Framework | `FALSE` | 3195 |
| `track_03` | `03_OTTIMIZZATORE_PERFORMANCE.md` | `1406` | Optimization Auditor Agent Role | `TRUE` | 15646 |
| `track_03` | `03_OTTIMIZZATORE_PERFORMANCE.md` | `1407` | Performance Tuning Agent Role | `TRUE` | 15639 |
| `track_03` | `03_OTTIMIZZATORE_PERFORMANCE.md` | `1312` | Dead Code Surgeon - Phased Codebase Audit & Cleanup Roadmap | `FALSE` | 3556 |
| `track_03` | `03_OTTIMIZZATORE_PERFORMANCE.md` | `1423` | Refactoring Expert Agent Role | `TRUE` | 13360 |
| `track_04` | `04_SICUREZZA_GUARDRAIL.md` | `1409` | Vulnerability Auditor Agent Role | `TRUE` | 17401 |
| `track_04` | `04_SICUREZZA_GUARDRAIL.md` | `1363` | Repository Security & Architecture Audit Framework | `FALSE` | 6205 |
| `track_04` | `04_SICUREZZA_GUARDRAIL.md` | `357` | AI Agent Security Evaluation Checklist | `FALSE` | 1729 |
| `track_05` | `05_PIANIFICATORE_ARCHITETTURA.md` | `1387` | System Architect Agent Role | `TRUE` | 15292 |
| `track_05` | `05_PIANIFICATORE_ARCHITETTURA.md` | `1420` | Product Planner Agent Role | `TRUE` | 14096 |
| `track_05` | `05_PIANIFICATORE_ARCHITETTURA.md` | `524` | Project Evaluation for Production Decision | `FALSE` | 1239 |
| `track_06` | `06_IMPLEMENTATORE_REMEDIATION.md` | `728` | Comprehensive Repository Audit & Remediation Prompt | `FALSE` | 8514 |
| `track_06` | `06_IMPLEMENTATORE_REMEDIATION.md` | `1419` | Post-Implementation Audit Agent Role | `TRUE` | 21331 |
| `track_06` | `06_IMPLEMENTATORE_REMEDIATION.md` | `2273` | Implementation Workflow | `FALSE` | 5191 |
| `track_06` | `06_IMPLEMENTATORE_REMEDIATION.md` | `1993` | Multi-Agent Coding Workflow & Implementation Prompt Generator | `FALSE` | 4462 |
| `track_07` | `07_QUALITA_TEST_UI_DIPENDENZE.md` | `1411` | Quality Engineering Agent Role | `TRUE` | 18973 |
| `track_07` | `07_QUALITA_TEST_UI_DIPENDENZE.md` | `1412` | Test Analyzer Agent Role | `TRUE` | 14786 |
| `track_07` | `07_QUALITA_TEST_UI_DIPENDENZE.md` | `1403` | UI Architect Agent Role | `FALSE` | 13775 |
| `track_07` | `07_QUALITA_TEST_UI_DIPENDENZE.md` | `1417` | Dependency Manager Agent Role | `TRUE` | 14158 |
| `track_08` | `08_VISIONARIO_NEXTGEN.md` | `1921` | AI Agent Architect — Design Production-Ready Agents in 15 Steps | `FALSE` | 2167 |
| `track_08` | `08_VISIONARIO_NEXTGEN.md` | `1428` | Deep Research Agent Role | `FALSE` | 22021 |
| `track_08` | `08_VISIONARIO_NEXTGEN.md` | `2594` | Event-Driven Architecture taste | `TRUE` | 2529 |
| `track_08` | `08_VISIONARIO_NEXTGEN.md` | `1434` | Apple-Level UI System Designer (2026 Standard) | `FALSE` | 1758 |

## 2. Struttura Codebase e LOC per Cartella (escluse `.venv`, `node_modules`, `my-prompt-library`, ecc.)

- **File Python di produzione**: `422`
- **File Python di test (`tests/`)**: `222`

| Cartella | LOC (codice/doc) | Conteggio estensioni |
|---|---:|---|
| `.` | 14701 | `.bak-20261103-230306:1, .code-workspace:2, .conf:1, .html:1, .md:14, .ps1:1, .py:6, .toml:1, .txt:5, <noext>:5` |
| `.github` | 148 | `.yml:2` |
| `.vscode` | 25 | `.json:2` |
| `GEV-Jarvis-Project` | 2486 | `.code-workspace:1, .md:43, .png:6` |
| `actions` | 20631 | `.py:142` |
| `adapters` | 34 | `.py:2` |
| `agents` | 1091 | `.py:12` |
| `assets` | 6114 | `.glb:1, .hdr:1, .html:1, .js:4, .json:2, .md:1, .txt:2, .wasm:1` |
| `benchmarks` | 1730 | `.json:1, .py:7` |
| `capabilities` | 141 | `.py:5` |
| `config` | 287 | `.ico:1, .json:10, .jsonl:2, .py:1, .yaml:3` |
| `connectors` | 136 | `.json:6` |
| `core` | 45052 | `.html:1, .obj:1, .py:180, .qss:1, .txt:5` |
| `dashboard` | 1986 | `.html:2, .py:2` |
| `docs` | 5094 | `.json:2, .md:29` |
| `gods-eye-view-main` | 368694 | `.bat:2, .cmd:3, .css:56, .csv:1, .example:1, .exe:1, .geojson:1, .geojsonl:4, .gif:18, .glb:18, .html:12, .jpg:53, .js:1003, .json:83, .jsonl:1, .md:47, .mjs:600, .pbf:5, .png:157, .ps1:2, .py:1, .sh:4, .sha256:1, .sql:1, .svg:20, .txt:2, .wasm:4, .wav:1, .webp:4, .xml:1, .yml:4, <noext>:11` |
| `jarvis-hud-react` | 24 | `.css:1, .html:1, .js:1, .svg:2` |
| `kernel` | 255 | `.py:4` |
| `memory` | 1286 | `.json:2, .py:3` |
| `orchestrator` | 298 | `.py:3` |
| `plugins` | 4345 | `.py:24, <noext>:1` |
| `prompts` | 390 | `.md:1` |
| `providers` | 4788 | `.py:12` |
| `regole e vincoli` | 91 | `.md:1, .txt:1` |
| `runtime` | 2417 | `.py:5` |
| `scripts` | 135 | `.py:1` |
| `server` | 525 | `.py:5` |
| `sidecars` | 92 | `.cs:1, .csproj:1, .py:1, .rs:1, .toml:1` |
| `skills` | 223 | `.md:4` |
| `tests` | 791708 | `.html:5, .json:88, .md:1, .py:222, .yaml:1, <noext>:1` |
| `ui_components` | 3381 | `.py:6` |

## 3. Top 35 File Python di Produzione più Grandi (LOC & Complessità)

| # | File | LOC | Classi | Funzioni | Branch AST |
|---:|---|---:|---:|---:|---:|
| 1 | `main.py` | 5529 | 5 | 199 | 974 |
| 2 | `ui.py` | 5028 | 12 | 297 | 551 |
| 3 | `actions/browser_control.py` | 1589 | 2 | 66 | 299 |
| 4 | `providers/engine_pipeline.py` | 1287 | 2 | 46 | 207 |
| 5 | `dashboard/server.py` | 1166 | 2 | 53 | 263 |
| 6 | `core/computer_loop.py` | 1141 | 5 | 22 | 307 |
| 7 | `plugins/gev_plugin.py` | 1141 | 3 | 25 | 242 |
| 8 | `actions/game_updater.py` | 1129 | 0 | 40 | 271 |
| 9 | `core/network_security.py` | 1037 | 2 | 41 | 245 |
| 10 | `actions/computer_settings.py` | 981 | 0 | 70 | 207 |
| 11 | `actions/dev_agent.py` | 976 | 2 | 29 | 157 |
| 12 | `core/action_loader.py` | 941 | 4 | 39 | 212 |
| 13 | `ui_components/settings_dialog.py` | 941 | 5 | 34 | 63 |
| 14 | `runtime/tool_dispatcher.py` | 926 | 0 | 46 | 184 |
| 15 | `actions/screen_processor.py` | 883 | 2 | 39 | 157 |
| 16 | `core/process_master.py` | 877 | 3 | 35 | 227 |
| 17 | `ui_components/connections_dialog.py` | 870 | 4 | 28 | 125 |
| 18 | `actions/file_controller.py` | 867 | 0 | 39 | 217 |
| 19 | `actions/file_processor.py` | 857 | 1 | 21 | 221 |
| 20 | `ui_components/overlays.py` | 840 | 9 | 39 | 48 |
| 21 | `actions/code_helper.py` | 833 | 2 | 27 | 137 |
| 22 | `core/deck_pipeline.py` | 791 | 0 | 27 | 147 |
| 23 | `core/connectors.py` | 774 | 6 | 52 | 143 |
| 24 | `core/multi_monitor.py` | 745 | 2 | 36 | 136 |
| 25 | `core/local_3d_gen.py` | 737 | 0 | 34 | 168 |
| 26 | `core/oauth_flow.py` | 736 | 3 | 15 | 148 |
| 27 | `core/avatar.py` | 715 | 1 | 14 | 62 |
| 28 | `memory/config_manager.py` | 715 | 0 | 53 | 155 |
| 29 | `core/fables_live_executor.py` | 711 | 7 | 16 | 98 |
| 30 | `core/browser_automation.py` | 704 | 5 | 106 | 120 |
| 31 | `core/computer_use.py` | 690 | 0 | 28 | 143 |
| 32 | `providers/llm_openai.py` | 689 | 2 | 21 | 118 |
| 33 | `runtime/audio_io.py` | 674 | 0 | 16 | 192 |
| 34 | `core/internal_workflow.py` | 654 | 1 | 18 | 66 |
| 35 | `core/copilot_bridge.py` | 639 | 7 | 21 | 88 |

## 4. Top 40 Funzioni di Produzione più Complesse (>80 LOC o >15 branch)

| # | File:Riga | Funzione | LOC | Branch |
|---:|---|---|---:|---:|
| 1 | `plugins/gev_plugin.py:824` | `run` | 314 | 107 |
| 2 | `core/safe_calculator.py:49` | `interpret` | 146 | 100 |
| 3 | `dashboard/server.py:616` | `_build_app` | 417 | 84 |
| 4 | `main.py:3557` | `_handle_local_text` | 361 | 78 |
| 5 | `core/oauth_flow.py:263` | `begin_loopback_oauth` | 474 | 72 |
| 6 | `core/harness/policy.py:35` | `evaluate` | 166 | 69 |
| 7 | `actions/capture_and_analyze_screen.py:244` | `_capture_and_analyze_screen` | 189 | 58 |
| 8 | `core/computer_loop.py:491` | `_execute_action` | 176 | 58 |
| 9 | `core/proactive_engine.py:141` | `_hardware_candidates` | 89 | 58 |
| 10 | `core/computer_loop.py:668` | `_execute_browser_action` | 160 | 55 |
| 11 | `core/safe_calculator.py:118` | `execute` | 74 | 53 |
| 12 | `core/computer_loop.py:675` | `execute` | 124 | 52 |
| 13 | `actions/viewer_3d.py:28` | `viewer_3d` | 107 | 50 |
| 14 | `core/hud_bridge.py:104` | `start` | 170 | 48 |
| 15 | `actions/interface_studio.py:45` | `interface_studio` | 139 | 48 |
| 16 | `core/harness/capabilities.py:57` | `from_tool_dict` | 117 | 48 |
| 17 | `actions/browser_control.py:1340` | `browser_control` | 188 | 47 |
| 18 | `core/harness/capabilities.py:266` | `_schema_definition_errors` | 90 | 47 |
| 19 | `core/proactive_engine.py:231` | `tick` | 83 | 45 |
| 20 | `actions/computer_settings.py:850` | `computer_settings` | 132 | 43 |
| 21 | `main.py:2486` | `_process_text_command` | 181 | 42 |
| 22 | `runtime/audio_io.py:83` | `listen_audio` | 153 | 41 |
| 23 | `actions/app_launcher.py:473` | `launch_app` | 125 | 41 |
| 24 | `core/symbiosis_hub.py:88` | `get_context_summary` | 83 | 39 |
| 25 | `actions/game_updater.py:1007` | `game_updater` | 116 | 38 |
| 26 | `ui.py:2670` | `_on_gev_send` | 190 | 37 |
| 27 | `core/scheduler.py:70` | `add` | 55 | 36 |
| 28 | `core/fables_live_executor.py:269` | `diagnose_request_transition` | 194 | 35 |
| 29 | `core/registry_cli.py:34` | `run` | 146 | 35 |
| 30 | `plugins/gev_plugin.py:678` | `_run_open_with_context` | 95 | 35 |
| 31 | `core/computer_loop.py:948` | `run` | 189 | 34 |
| 32 | `core/avatar.py:250` | `step` | 167 | 34 |
| 33 | `core/deck_pipeline.py:669` | `run_pipeline` | 123 | 34 |
| 34 | `actions/code_helper.py:339` | `_build` | 120 | 33 |
| 35 | `core/viewer3d.py:255` | `build_call` | 75 | 33 |
| 36 | `core/action_loader.py:248` | `_eval_static_ast` | 70 | 33 |
| 37 | `core/harness/capabilities.py:358` | `_validate_value` | 58 | 33 |
| 38 | `core/system_pulse.py:377` | `_collect_sample` | 150 | 32 |
| 39 | `ui.py:293` | `_step` | 139 | 32 |
| 40 | `main.py:3113` | `_route_voice_transcript` | 104 | 32 |

## 5. Scansione AST — Pattern di Sicurezza, Affidabilità ed Error Handling

### `eval_exec` — Produzione: 1, Test: 1
- `ui.py:1604` — `exec`

### `other_shell_true` — Produzione: 0, Test: 2

### `sqlite_connect_no_with` — Produzione: 2, Test: 0
- `core/memory_store.py:67` — `sqlite3.connect outside with-statement`
- `core/sqlite_utils.py:25` — `sqlite3.connect outside with-statement`

### `subprocess_call` — Produzione: 215, Test: 27
- `diagnostics.py:229` — `subprocess.run`
- `setup.py:36` — `subprocess.run`
- `setup.py:39` — `subprocess.run`
- `setup.py:14` — `subprocess.run`
- `ui.py:3004` — `subprocess.Popen`
- `ui.py:3073` — `subprocess.run`
- `actions/app_launcher.py:564` — `subprocess.Popen`
- `actions/browser_control.py:1317` — `subprocess.Popen`
- `actions/browser_control.py:427` — `subprocess.Popen`
- `actions/browser_control.py:444` — `subprocess.run`
- `actions/browser_control.py:446` — `subprocess.Popen`
- `actions/browser_control.py:413` — `subprocess.run`
- `actions/browser_control.py:346` — `subprocess.run`
- `actions/browser_control.py:356` — `subprocess.run`
- `actions/code_helper.py:303` — `subprocess.run`
- `actions/computer_control.py:265` — `subprocess.run`
- `actions/computer_control.py:280` — `subprocess.run`
- `actions/computer_control.py:291` — `subprocess.run`
- `actions/computer_control.py:301` — `subprocess.run`
- `actions/computer_settings.py:207` — `subprocess.run`
- `actions/computer_settings.py:47` — `subprocess.run`
- `actions/computer_settings.py:116` — `subprocess.run`
- `actions/computer_settings.py:152` — `subprocess.run`
- `actions/computer_settings.py:191` — `subprocess.run`
- `actions/computer_settings.py:200` — `subprocess.run`
- `actions/computer_settings.py:216` — `subprocess.run`
- `actions/computer_settings.py:239` — `subprocess.run`
- `actions/computer_settings.py:327` — `subprocess.run`
- `actions/computer_settings.py:578` — `subprocess.run`
- `actions/computer_settings.py:611` — `subprocess.run`
- *...altri 185 in produzione*

### `silent_except_pass` — Produzione: 165, Test: 11
- `main.py:5455` — `except KeyboardInterrupt: pass`
- `main.py:5445` — `except asyncio.CancelledError: pass`
- `main.py:5124` — `except TimeoutError: pass`
- `ui.py:2984` — `except ImportError: pass`
- `ui.py:3257` — `except Exception: pass`
- `ui.py:4307` — `except Exception: pass`
- `ui.py:4718` — `except Exception: pass`
- `ui.py:317` — `except Exception: pass`
- `ui.py:564` — `except Exception: pass`
- `ui.py:1965` — `except Exception: pass`
- `ui.py:3012` — `except Exception: pass`
- `ui.py:3053` — `except Exception: pass`
- `ui.py:3067` — `except Exception: pass`
- `ui.py:3078` — `except Exception: pass`
- `ui.py:3089` — `except Exception: pass`
- `ui.py:3172` — `except Exception: pass`
- `actions/app_launcher.py:139` — `except ValueError: pass`
- `actions/browser_control.py:210` — `except Exception: pass`
- `actions/browser_control.py:233` — `except Exception: pass`
- `actions/browser_control.py:363` — `except Exception: pass`
- `actions/browser_control.py:455` — `except Exception: pass`
- `actions/browser_control.py:586` — `except Exception: pass`
- `actions/browser_control.py:591` — `except Exception: pass`
- `actions/browser_control.py:738` — `except PlaywrightTimeout: pass`
- `actions/browser_control.py:851` — `except Exception: pass`
- `actions/browser_control.py:864` — `except Exception: pass`
- `actions/browser_control.py:1236` — `except Exception: pass`
- `actions/code_helper.py:710` — `except Exception: pass`
- `actions/code_helper.py:729` — `except Exception: pass`
- `actions/computer_control.py:75` — `except Exception: pass`
- *...altri 135 in produzione*

## 6. Segnalini `TODO` / `FIXME` / `HACK` / `XXX`

- **`TODO`**: 3 in produzione, 1 in test
  - `actions/dev_agent.py:258`: `- Write COMPLETE, RUNNABLE code — no placeholders, no "# TODO", no "pass" stubs.`
  - `core/llm_engine.py:171`: `raise NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`
  - `core/llm_engine.py:456`: `raise NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`

## 7. Moduli Candidati Orfani (non importati staticamente né riferiti in config)

Totale candidati: **10**

- `actions/proactive.py` (`actions.proactive`)
- `benchmarks/bench_computer_browser.py` (`benchmarks.bench_computer_browser`)
- `benchmarks/bench_computer_use.py` (`benchmarks.bench_computer_use`)
- `benchmarks/bench_core.py` (`benchmarks.bench_core`)
- `benchmarks/bench_sqlite_concurrent.py` (`benchmarks.bench_sqlite_concurrent`)
- `core/_plugin_sandbox_worker.py` (`core._plugin_sandbox_worker`)
- `core/gev_layers.py` (`core.gev_layers`)
- `core/installer.py` (`core.installer`)
- `core/safe_calculator.py` (`core.safe_calculator`)
- `core/viseme.py` (`core.viseme`)

## 8. Import Locali Non Risolti & Riferimenti `save_screenshot`

Import locali non risolti: **106**
- `diagnostics.py:220` → `actions`
- `actions/idea_delete.py:2` → `actions`
- `actions/idea_list.py:2` → `actions`
- `actions/idea_remind.py:2` → `actions`
- `actions/idea_research.py:2` → `actions`
- `actions/idea_save.py:2` → `actions`
- `actions/idea_update.py:2` → `actions`
- `core/registry_cli.py:70` → `actions`
- `tests/test_app_launcher.py:11` → `actions`
- `tests/test_app_launcher.py:12` → `actions`
- `tests/test_audio_output_selection.py:149` → `actions`
- `tests/test_audit_remediation.py:19` → `actions`
- `tests/test_browser_control_zoom.py:9` → `actions`
- `tests/test_capture_and_analyze_screen.py:10` → `actions`
- `tests/test_capture_and_analyze_screen.py:11` → `actions`
- `tests/test_check_context_latency.py:6` → `actions`
- `tests/test_chromium_logging.py:3` → `actions`
- `tests/test_code_helper.py:6` → `actions`
- `tests/test_command_fifo.py:213` → `actions`
- `tests/test_computer_read_screen.py:5` → `actions`
- `tests/test_computer_settings_confirmation.py:5` → `actions`
- `tests/test_connect_service.py:7` → `actions`
- `tests/test_context_app_names.py:6` → `actions`
- `tests/test_context_awareness.py:9` → `actions`
- `tests/test_deck_pipeline.py:7` → `actions`
- `tests/test_diagnostics_launcher.py:6` → `actions`
- `tests/test_fifo_deadlock.py:10` → `actions`
- `tests/test_file_processor.py:13` → `actions`
- `tests/test_focus_mode_action.py:5` → `actions`
- `tests/test_generate_3d_model.py:6` → `actions`

Riferimenti `save_screenshot` trovati (13):
- `ui.py:1768`: `from core.viewer3d import save_screenshot`
- `ui.py:1805`: `path = save_screenshot(payload.get("dataUrl"))`
- `core/viewer3d.py:49`: `def save_screenshot(data_url: str, output_dir: Path | None = None) -> Path:`
- `tests/test_viewer3d.py:313`: `def test_save_screenshot_validates_and_writes_png(tmp_path):`
- `tests/test_viewer3d.py:318`: `from core.viewer3d import save_screenshot`
- `tests/test_viewer3d.py:330`: `saved = save_screenshot(`
- `tests/test_viewer3d.py:339`: `def test_save_screenshot_rejects_corrupt_png_chunks(tmp_path):`
- `tests/test_viewer3d.py:344`: `from core.viewer3d import save_screenshot`
- `tests/test_viewer3d.py:360`: `save_screenshot(data_url, output_dir=tmp_path)`
- `tests/test_viewer3d.py:371`: `def test_save_screenshot_rejects_invalid_data_url(tmp_path, data_url):`
- `tests/test_viewer3d.py:372`: `from core.viewer3d import save_screenshot`
- `tests/test_viewer3d.py:375`: `save_screenshot(data_url, output_dir=tmp_path)`
- `tests/test_viewer3d.py:384`: `monkeypatch.setattr(viewer_core, "save_screenshot", lambda _data: target)`

## 9. Inventario Config (solo chiavi non segrete), Docs, HUD e GEV

- **Root `.md`**: `CLAUDE-HUD.md, IMPLEMENTATION.md, INSTALL_WINDOWS.md, JARVIS_FILE_IMPLEMENTATIVO_MASTER.md, JARVIS_IMPLEMENTAZIONE_VSCODE.md, LIMITI.md, LOOP_MEMORY.md, OPEN_QUESTIONS.md, PIANO_TECNICO_JARVIS.md, PROGRESS.md, SECURITY.md, TEST_REPORT.md, readme.md, soul.md`
- **Workflows CI**: `build-sidecars.yml, quality-tests.yml`
- **`jarvis-hud-react/` top-level**: `dist, node_modules`
- **`gods-eye-view-main/` top-level**: `_gev-clone`
- **`config/` chiavi**:
  - `config/__init__.py`: `<non-json config>`
  - `config/__pycache__/__init__.cpython-313.pyc`: `<non-json config>`
  - `config/api_keys.json`: `<REDACTED_SECRET_FILE>`
  - `config/audit.jsonl`: `<non-json config>`
  - `config/clipboard_history.json`: `list[100]`
  - `config/connectors_state.json`: `errors, granted`
  - `config/gui_allowlist.json`: `Notepad, Calc`
  - `config/harness_policy.yaml`: `<non-json config>`
  - `config/harness_runs.jsonl`: `<non-json config>`
  - `config/hud_states.json`: `states`
  - `config/hud_transitions.json`: `default_duration, transitions`
  - `config/jarvis.ico`: `<non-json config>`
  - `config/llm_policy.yaml`: `<non-json config>`
  - `config/rag_allowlist.json`: `roots`
  - `config/secrets.json`: `<REDACTED_SECRET_FILE>`
  - `config/task_checkpoint.json`: `run_id, objective, status, index, steps`
  - `config/terminal_policy.yaml`: `<non-json config>`
  - `config/ui_layout.json`: `version, workspace, panels, floating, qt_state, geometry`

## 10. Risultati Verifiche Automatiche (`pytest`, `ruff`, `mypy`)

### Pytest (exit code `1`)
```text
..sss.s...........ss..sss.s...s......s.................................. [  2%]
........................................................................ [  5%]
........................................................F............... [  8%]
........................................................................ [ 11%]
........................................................................ [ 14%]
........................................................................ [ 16%]
........................................................................ [ 19%]
........................................................................ [ 22%]
........................................................................ [ 25%]
..............x......................................................... [ 28%]
.......................................xx............................... [ 31%]
........................................................................ [ 33%]
........................................................................ [ 36%]
........................................................................ [ 39%]
........................................................................ [ 42%]
........................................................................ [ 45%]
.....................................................................x.. [ 48%]
........................................................................ [ 50%]
........................................................................ [ 53%]
........................................................................ [ 56%]
........................................................................ [ 59%]
........................................................................ [ 62%]
........................................................................ [ 64%]
........................................................................ [ 67%]
........................................................................ [ 70%]
........................................................................ [ 73%]
........................................................................ [ 76%]
........................................................................ [ 79%]
........................................................................ [ 81%]
........................................................................ [ 84%]
........................................................................ [ 87%]
........................................................................ [ 90%]
........................................................................ [ 93%]
..........sss...ssss........s........................................... [ 96%]
........................................................................ [ 98%]
............................                                             [100%]
E2E report: C:\Users\PC\AppData\Local\Temp\jarvis-e2e-reports\report-20261202-171513-897595.json

================================== FAILURES ===================================
________________ test_a01_hud_bridge_enforces_ephemeral_token _________________
tests\test_audit_remediation.py:205: in test_a01_hud_bridge_enforces_ephemeral_token
    urlopen(req, timeout=2)
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:189: in urlopen
    return opener.open(url, data, timeout)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:489: in open
    response = self._open(req, data)
               ^^^^^^^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:506: in _open
    result = self._call_chain(self.handle_open, protocol, protocol +
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:466: in _call_chain
    result = func(*args)
             ^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:1348: in http_open
    return self.do_open(http.client.HTTPConnection, req)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\urllib\request.py:1323: in do_open
    r = h.getresponse()
        ^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\http\client.py:1430: in getresponse
    response.begin()
..\..\AppData\Local\Programs\Python\Python313\Lib\http\client.py:331: in begin
    version, status, reason = self._read_status()
                              ^^^^^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\http\client.py:292: in _read_status
    line = str(self.fp.readline(_MAXLINE + 1), "iso-8859-1")
               ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
..\..\AppData\Local\Programs\Python\Python313\Lib\socket.py:719: in readinto
    return self._sock.recv_into(b)
           ^^^^^^^^^^^^^^^^^^^^^^^
E   ConnectionAbortedError: [WinError 10053] Connessione interrotta dal software del computer host
============================== warnings summary ===============================
tests/test_local_3d_gen.py: 48 warnings
  C:\Users\PC\Downloads\jarvis-vii-app\.venv\Lib\site-packages\skimage\measure\_marching_cubes_lewiner.py:237: DeprecationWarning: Setting the shape on a NumPy array has been deprecated in NumPy 2.5.
  As an alternative, you can create a new view using np.reshape (with copy=False if needed).
    ar.shape = shape

tests/test_local_3d_gen.py::test_marching_cubes_fallback_matches_torchmcubes_convention
  C:\Users\PC\Downloads\jarvis-vii-app\.venv\Lib\site-packages\skimage\measure\_marching_cubes_lewiner.py:213: DeprecationWarning: Setting the shape on a NumPy array has been deprecated in NumPy 2.5.
  As an alternative, you can create a new view using np.reshape (with copy=False if needed).
    faces.shape = -1, 3

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
FAILED tests/test_audit_remediation.py::test_a01_hud_bridge_enforces_ephemeral_token
```

### Ruff Statistics (exit code `1`)
```text
212	I001  	[*] unsorted-imports
143	F401  	[-] unused-import
118	E701  	[ ] multiple-statements-on-one-line-colon
 64	SIM105	[ ] suppressible-exception
 42	UP045 	[*] non-pep604-annotation-optional
 41	UP035 	[-] deprecated-import
 35	E402  	[ ] module-import-not-at-top-of-file
 19	B904  	[ ] raise-without-from-inside-except
 17	E702  	[ ] multiple-statements-on-one-line-semicolon
 16	UP017 	[*] datetime-timezone-utc
 15	SIM112	[ ] uncapitalized-environment-variables
 11	F541  	[*] f-string-missing-placeholders
 10	E741  	[ ] ambiguous-variable-name
 10	UP015 	[*] redundant-open-modes
 10	F841  	[-] unused-variable
 10	B905  	[ ] zip-without-explicit-strict
  7	UP037 	[*] quoted-annotation
  7	UP041 	[*] timeout-error-alias
  6	E731  	[ ] lambda-assignment
  6	E401  	[*] multiple-imports-on-one-line
  5	SIM300	[*] yoda-conditions
  3	SIM102	[ ] collapsible-if
  3	B023  	[ ] function-uses-loop-variable
  3	UP012 	[*] unnecessary-encode-utf8
  2	SIM108	[ ] if-else-block-instead-of-if-exp
  2	SIM115	[ ] open-file-with-context-handler
  1	B017  	[ ] assert-raises-exception
  1	SIM109	[ ] compare-with-tuple
  1	B027  	[ ] empty-method-without-abstract-decorator
  1	B008  	[ ] function-call-in-default-argument
  1	SIM114	[*] if-with-same-arms
  1	SIM117	[*] multiple-with-statements
  1	UP022 	[ ] replace-stdout-stderr
Found 824 errors.
[*] 504 fixable with `--fix` (90 unsafe fixes available with `--fix --unsafe-fixes`).
```

### Ruff Primi 80 Dettagli (totale righe: 826)
```text
actions\app_launcher.py:96:24: SIM112 Use capitalized environment variable `PROGRAMFILES` instead of `ProgramFiles`
actions\app_launcher.py:97:24: SIM112 Use capitalized environment variable `PROGRAMFILES(X86)` instead of `ProgramFiles(x86)`
actions\app_launcher.py:98:24: SIM112 Use capitalized environment variable `PROGRAMW6432` instead of `ProgramW6432`
actions\app_launcher.py:148:24: SIM112 Use capitalized environment variable `PROGRAMFILES` instead of `ProgramFiles`
actions\app_launcher.py:149:24: SIM112 Use capitalized environment variable `PROGRAMFILES(X86)` instead of `ProgramFiles(x86)`
actions\app_launcher.py:364:35: UP017 [*] Use `datetime.UTC` alias
actions\background_monitor.py:6:1: I001 [*] Import block is un-sorted or un-formatted
actions\background_monitor.py:10:21: F401 [*] `pathlib.Path` imported but unused
actions\background_monitor.py:46:5: I001 [*] Import block is un-sorted or un-formatted
actions\browser_control.py:2:1: I001 [*] Import block is un-sorted or un-formatted
actions\browser_control.py:135:31: UP045 [*] Use `X | None` for type annotations
actions\browser_control.py:150:19: UP045 [*] Use `X | None` for type annotations
actions\browser_control.py:174:30: UP045 [*] Use `X | None` for type annotations
actions\browser_control.py:215:42: UP045 [*] Use `X | None` for type annotations
actions\browser_control.py:299:19: F541 [*] f-string without any placeholders
actions\browser_control.py:390:42: UP045 [*] Use `X | None` for type annotations
actions\browser_control.py:584:13: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\browser_control.py:589:13: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\browser_control.py:645:19: F541 [*] f-string without any placeholders
actions\browser_control.py:660:19: F541 [*] f-string without any placeholders
actions\browser_control.py:789:17: I001 [*] Import block is un-sorted or un-formatted
actions\browser_control.py:1234:13: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\browser_control.py:1565:9: I001 [*] Import block is un-sorted or un-formatted
actions\capture_and_analyze_screen.py:245:5: I001 [*] Import block is un-sorted or un-formatted
actions\check_wifi.py:3:1: I001 [*] Import block is un-sorted or un-formatted
actions\code_helper.py:1:1: I001 [*] Import block is un-sorted or un-formatted
actions\code_helper.py:3:8: F401 [*] `json` imported but unused
actions\code_helper.py:312:18: E701 Multiple statements on one line (colon)
actions\code_helper.py:313:17: E701 Multiple statements on one line (colon)
actions\code_helper.py:379:17: E701 Multiple statements on one line (colon)
actions\code_helper.py:383:17: E701 Multiple statements on one line (colon)
actions\code_helper.py:422:21: E701 Multiple statements on one line (colon)
actions\code_helper.py:446:21: E701 Multiple statements on one line (colon)
actions\code_helper.py:450:21: E701 Multiple statements on one line (colon)
actions\code_helper.py:457:13: E701 Multiple statements on one line (colon)
actions\code_helper.py:621:5: SIM108 Use ternary operator `save_path = Path(file_path) if file_path else _resolve_save_path(output_path, lang)` instead of `if`-`else`-block
actions\code_helper.py:672:9: F841 Local variable `image_base64` is assigned to but never used
actions\code_helper.py:706:15: F541 [*] f-string without any placeholders
actions\code_helper.py:708:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\code_helper.py:727:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\coder_agent.py:10:5: I001 [*] Import block is un-sorted or un-formatted
actions\computer_control.py:14:1: I001 [*] Import block is un-sorted or un-formatted
actions\computer_settings.py:2:1: I001 [*] Import block is un-sorted or un-formatted
actions\computer_settings.py:2:8: F401 [*] `json` imported but unused
actions\computer_settings.py:63:26: E701 Multiple statements on one line (colon)
actions\computer_settings.py:74:26: E701 Multiple statements on one line (colon)
actions\computer_settings.py:101:13: I001 [*] Import block is un-sorted or un-formatted
actions\computer_settings.py:101:20: F401 [*] `math` imported but unused
actions\computer_settings.py:166:13: I001 [*] Import block is un-sorted or un-formatted
actions\computer_settings.py:261:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:262:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:267:5: I001 [*] Import block is un-sorted or un-formatted
actions\computer_settings.py:314:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:315:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:318:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:319:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:322:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:323:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:345:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\computer_settings.py:351:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\computer_settings.py:361:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\computer_settings.py:367:9: SIM105 Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`
actions\computer_settings.py:374:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:375:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:378:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:379:26: E701 Multiple statements on one line (colon)
actions\computer_settings.py:380:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:395:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:396:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:401:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:402:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:405:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:406:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:409:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:410:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:413:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:414:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:417:23: E701 Multiple statements on one line (colon)
actions\computer_settings.py:418:9: E701 Multiple statements on one line (colon)
actions\computer_settings.py:421:23: E701 Multiple statements on one line (colon)
```

### Mypy (exit code `1`, totale righe output: 1)
```text
C:\Users\PC\Downloads\jarvis-vii-app\.venv\Scripts\python.exe: No module named mypy
```

## 11. Stato Git & Ultimi 25 Commit
```text
feat/perf-polyglot-phase-1-close
  fix/phase4-stabilization-hardening
* main
+ publish/jarvis-new-gens
  refactor/src-layout
  test/quality-hardening
  wip/hud-react-and-workspace
  remotes/origin/HEAD -> origin/main
  remotes/origin/main
  remotes/origin/test/quality-hardening
--- LOG ---
1de9761 feat: complete phase 5 core mechanics upgrade (screen, chrome, python/terminal, web sources, MCP/API health)
7501a4c feat(phase5-batch-4): add unified MCP/API health checks, transient retries, and circuit breaker
 actions/connectors_status.py   |  10 ++-
 core/connectors.py             |  52 ++++++++++++
 core/mcp_transport.py          | 175 +++++++++++++++++++++++++++++++++-----
 core/public_apis_catalog.py    |  30 +++++++
 core/tool_server.py            |  11 +++
 tests/test_phase5_mechanics.py | 186 +++++++++++++++++++++++++++++++++++++++++
 6 files changed, 443 insertions(+), 21 deletions(-)
f4877ec feat(phase5-batch-3): unify web search with canonical URL dedup and verifiable Markdown sources
 actions/web_search.py          | 277 ++++++++++++++++++++++++++++++++++++-----
 tests/test_phase5_mechanics.py |  60 +++++++++
 2 files changed, 309 insertions(+), 28 deletions(-)
2bcce99 feat(phase5-batch-2): add structured Python verify/fix loop and ergonomic terminal diagnostics
 actions/dev_agent.py           | 278 +++++++++++++++++++++++++++++++++++------
 actions/terminal_exec.py       | 221 +++++++++++++++++++++++++++-----
 core/coder_agent.py            |  24 ++++
 core/terminal_agent.py         |  66 +++++++---
 tests/test_phase5_mechanics.py |  86 +++++++++++++
 5 files changed, 597 insertions(+), 78 deletions(-)
f94a69d feat(phase5-batch-1): upgrade screen context capture and Chrome semantic automation
 actions/browser_control.py     | 306 +++++++++++++++++++++++++++++++++++++++--
 actions/screen_processor.py    | 181 ++++++++++++++++++++++--
 core/computer_loop.py          |  17 ++-
 tests/test_phase5_mechanics.py | 221 +++++++++++++++++++++++++++++
 4 files changed, 696 insertions(+), 29 deletions(-)
029c09a fix(phase4-batch-3): enforce atomic stores, non-blocking event loop, bounded caches/executors, and CI/config hygiene
 .coverage                           |   Bin 53248 -> 0 bytes
 .github/workflows/quality-tests.yml |     8 +-
 .gitignore                          |     1 +
 actions/terminal_exec.py            |    61 +-
 core/api_keys.py                    |    26 +-
 core/hud_bridge.py                  |    27 +-
 core/plugin_sandbox.py              |    10 +-
 core/secret_store.py                |    50 +-
 dashboard/server.py                 |   122 +-
 higgsfield_test.py                  |    23 -
 memory/memory_manager.py            |    63 +-
 per_claude.txt                      |  2001 --
 plugins/requirements.txt            |    40 -
 pyproject.toml                      |    12 +-
 pytest.ini                          |    13 -
 requirements.txt                    |     5 -
 struttura_progetto.txt              | 64056 ----------------------------------
 struttura_progetto1.txt             | 63850 ---------------------------------
 tests/test_api_keys.py              |    11 +-
 tests/test_phase4_remediation.py    |   183 +
 tests/test_setup_key_ui.py          |     2 +-
 ui.py                               |    22 +-
 22 files changed, 500 insertions(+), 130086 deletions(-)
db453c5 fix(phase4-batch-2): harden subprocess, file, memory, dashboard, tool_server, and ws_server security boundaries
 actions/dev_agent.py             | 112 +++++++++++++++--
 actions/file_controller.py       |  22 +++-
 actions/open_app.py              |  47 ++++---
 actions/terminal_exec.py         |   5 +-
 core/coder_agent.py              |  10 +-
 core/computer_loop.py            |  25 ++--
 core/gev_chrome.py               |  15 ++-
 core/guardrails.py               |  72 +++++++++--
 core/plugin_sandbox.py           |  19 +--
 core/terminal_agent.py           | 107 ++++++++++++----
 core/terminal_guard.py           |  96 +++++++++++++-
 core/tool_server.py              |  83 +++++++-----
 core/ws_server.py                |  58 ++++++---
 dashboard/server.py              |  98 +++++++++++----
 main.py                          |   3 +-
 plugins/_gev_mcp_client.py       |  31 ++---
 plugins/automation_shortcuts.py  |  10 +-
 runtime/tool_dispatcher.py       |  16 ++-
 sidecars/smoke.py                |  18 +--
 tests/conftest.py                |  22 ++++
 tests/test_guardrails.py         |  16 ++-
 tests/test_phase4_remediation.py | 263 +++++++++++++++++++++++++++++++++++++++
 tests/test_terminal_agent.py     |  42 ++++---
 tests/test_terminal_guard.py     |   8 +-
 tests/test_ws_server.py          |   6 +-
 25 files changed, 979 insertions(+), 225 deletions(-)
367f3dc fix(phase4-batch-1): restore plugin sandbox, flatten ExceptionGroup, fix scheduler/vision lifecycle, close SQLite handle leaks
 agents/social_agent.py           |  15 +-
 agents/world_designer_agent.py   |  12 +-
 core/_plugin_sandbox_worker.py   |  10 ++
 core/account_manager.py          |  12 +-
 core/copilot_bridge.py           |  63 ++++----
 core/fables_diagnoser.py         |  13 +-
 core/fables_live_executor.py     |  15 +-
 core/game_loop.py                |  14 +-
 core/internal_workflow.py        |  14 +-
 core/local_rag.py                |  20 +--
 core/plugin_sandbox.py           | 240 ++++++++++++++++++++++------
 core/sqlite_utils.py             |  35 ++++
 core/terminal_agent.py           |  16 +-
 dashboard/server.py              |  18 ++-
 plugins/pomodoro_timer.py        | 249 ++++++++++++++++++-----------
 runtime/live_session.py          |  53 +++++--
 runtime/tool_dispatcher.py       |  57 +++++--
 server/heartbeat.py              |  13 +-
 server/queue.py                  |  13 +-
 tests/test_phase4_remediation.py | 334 +++++++++++++++++++++++++++++++++++++++
 20 files changed, 939 insertions(+), 277 deletions(-)
27c3751 Merge origin/main (keep updated GitHub readme.md)
64d652d refactor: complete phase 3 architecture, lazy discovery and CI gates
f2ebf5d fix(runtime): support direct python main.py execution in lazy loader and runtime._main
 main.py                    | 10 +++++-----
 runtime/__init__.py        | 16 ++++++++++++++++
 runtime/audio_io.py        |  5 +----
 runtime/live_session.py    |  7 ++-----
 runtime/tool_dispatcher.py |  5 +----
 5 files changed, 25 insertions(+), 18 deletions(-)
5550a5a chore(batch-5): align pyproject.toml, add heartbeat pruning & module triage, enforce CI quality gates
 .github/workflows/quality-tests.yml |  10 +++-
 docs/MODULE_TRIAGE.md               |  14 +++++
 pyproject.toml                      | 105 +++++++++++++++++++++++++++++-------
 pytest.ini                          |   2 +
 server/heartbeat.py                 |  18 ++++++-
 tests/test_server.py                |  15 ++++++
 6 files changed, 143 insertions(+), 21 deletions(-)
c3aaade refactor(batch-4): unify hardware metrics and extract ui_components (connections_dialog, hud_host, settings_dialog, overlays)
 core/hud_bridge.py                  |   19 +-
 core/hw_metrics.py                  |  290 +++
 core/system_pulse.py                |   47 +-
 ui.py                               | 3515 ++---------------------------------
 ui_components/__init__.py           |   19 +
 ui_components/connections_dialog.py |  870 +++++++++
 ui_components/hud_host.py           |  595 ++++++
 ui_components/overlays.py           |  840 +++++++++
 ui_components/settings_dialog.py    |  941 ++++++++++
 ui_components/theme.py              |  116 ++
 10 files changed, 3798 insertions(+), 3454 deletions(-)
eed2f43 refactor(batch-3): extract runtime modules (tool_dispatcher, command_queue, audio_io, live_session) from main.py
 main.py                    | 2401 ++------------------------------------------
 runtime/__init__.py        |    1 +
 runtime/audio_io.py        |  677 +++++++++++++
 runtime/command_queue.py   |  328 ++++++
 runtime/live_session.py    |  440 ++++++++
 runtime/tool_dispatcher.py |  894 +++++++++++++++++
 6 files changed, 2418 insertions(+), 2323 deletions(-)
f78ac4e refactor(batch-2): add AST lazy action discovery and defer heavy boot-time imports
 core/action_loader.py       | 399 ++++++++++++++++++++++++++++++++++++++------
 core/gemini_chat.py         |   4 +-
 
```
