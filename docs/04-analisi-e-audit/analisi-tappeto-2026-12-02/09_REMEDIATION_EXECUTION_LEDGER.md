# 09 — Remediation Execution Ledger (Wave A–F)

- **Branch esecuzione**: `feat/goal-complete-audit-remediation` (isolato rispetto a `main`, nessun push o merge automatico su `main`)
- **Interprete verificato**: `C:\Users\PC\Downloads\jarvis-vii-app\.venv\Scripts\python.exe` (Python `3.13`)
- **Baseline di partenza**: [`00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md`](./00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md) su `main` (`1de9761`) + commit Phase 6 quick-wins/hardening e organizzazione workspace:
  - `0b85e51` — `fix(phase6): resolve P0 Winsock drain, subprocess guards, gemini_chat sandbox, and quick wins`
  - `3975aad` — `fix(phase6): harden browser/search/MCP/files/memory/server and resolve Ruff bug-risks`
  - `4b78548` — `docs(workspace): reorganize root/docs into labeled categories and add MANUALE_AMBIENTAZIONE`
- **Commit delle Wave eseguite su questo branch**:
  - **Wave A** (`3b33ed3`): `fix(wave-a): close P0/P1 security boundaries, untrusted markers, confirmations, and sandbox hardening`
  - **Wave B** (`4ef6596`): `fix(wave-b): resolve Qt thread-safety, shutdown, scheduler, vision, MCP, xfails, and SQLite lifecycle bugs`
  - **Wave C** (`026dd2f`): `perf(wave-c): optimize telemetry/IO/caches, implement LLMEngine.embed & vision model resolver, enforce arch boundaries`
  - **Wave D** (`bc45630`): `chore(wave-d): fix B904/SIM115 CI gates, align requirements, wire visemes/glance, add non-destructive diagnostics`
  - **Wave E** (`f8626e1`): `feat(wave-e): add opt-in JARVIS VIII foundations (EventEnvelope, DAGTaskEngine, parallel tools, SQLite KG, TTS clauses/barge-in, skill review gate)`
  - **Wave F**: questo documento + allineamento documentale (`LIMITI.md`, `MODULE_TRIAGE.md`, `SECURITY.md`, `docs/INDEX.md`, `MANUALE_AMBIENTAZIONE.md`)

---

## 1. Indice Cliccabile Completo del Corpus Audit (00..09)

1. [00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md](./00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md)
2. [00_TELEMETRIA_GROUND_TRUTH.md](./00_TELEMETRIA_GROUND_TRUTH.md)
3. [01_DIAGNOSTICO_FORENSE.md](./01_DIAGNOSTICO_FORENSE.md)
4. [02_DEBUGGER_RCA.md](./02_DEBUGGER_RCA.md)
5. [03_OTTIMIZZATORE_PERFORMANCE.md](./03_OTTIMIZZATORE_PERFORMANCE.md)
6. [04_SICUREZZA_GUARDRAIL.md](./04_SICUREZZA_GUARDRAIL.md)
7. [05_PIANIFICATORE_ARCHITETTURA.md](./05_PIANIFICATORE_ARCHITETTURA.md)
8. [06_IMPLEMENTATORE_REMEDIATION.md](./06_IMPLEMENTATORE_REMEDIATION.md)
9. [07_QUALITA_TEST_UI_DIPENDENZE.md](./07_QUALITA_TEST_UI_DIPENDENZE.md)
10. [08_VISIONARIO_NEXTGEN.md](./08_VISIONARIO_NEXTGEN.md)
11. [09_REMEDIATION_EXECUTION_LEDGER.md](./09_REMEDIATION_EXECUTION_LEDGER.md) *(questo registro)*

---

## 2. Tracciabilità Top 15 Criticità (`CRIT-01..CRIT-15`)

| ID | Titolo | Stato | Commit | File coinvolti | Verifica test |
|---|---|---|---|---|---|
| `CRIT-01` | `WinError 10053` su `HudBridge`/`tool_server` | `RISOLTO & VERIFICATO` (e2e SSE carico reale `DA VALIDARE LIVE`) | `0b85e51` | `core/hud_bridge.py`, `core/tool_server.py` | `tests/test_audit_remediation.py`, `tests/test_tool_server.py` |
| `CRIT-02` | Bypass conferme su `file_processor(action="run")` & `dev_agent` | `RISOLTO & VERIFICATO` | `3b33ed3` | `runtime/tool_dispatcher.py`, `actions/file_processor.py`, `tests/test_file_processor.py` | `tests/test_security_wave_a.py`, `tests/test_file_processor.py` |
| `CRIT-03` | `outcome.untrusted()` mancante & prompt boundary | `RISOLTO & VERIFICATO` (efficacia LLM reale `DA VALIDARE LIVE`) | `3b33ed3` | `core/prompt.txt`, `actions/n8n_bridge.py`, `runtime/tool_dispatcher.py` | `tests/test_security_wave_a.py`, `tests/test_n8n_bridge.py` |
| `CRIT-04` | Zip-Slip e path traversal (`file_processor`, `file_controller`, `code_helper`) | `RISOLTO & VERIFICATO` | `3975aad` | `actions/file_processor.py`, `actions/file_controller.py`, `actions/code_helper.py` | `tests/test_phase4_remediation.py`, `tests/test_file_processor.py` |
| `CRIT-05` | Sovrascrittura silenziosa `long_term.json` su JSON corrotto | `RISOLTO & VERIFICATO` | `3975aad` | `memory/memory_manager.py` | `tests/test_phase4_remediation.py` |
| `CRIT-06` | Deadlock GUI Qt in `BrowserAutomation.close()` | `RISOLTO & VERIFICATO` (timeout Playwright reale `DA VALIDARE LIVE`) | `3975aad` | `core/browser_automation.py` | `tests/test_phase4_remediation.py` |
| `CRIT-07` | Regressione `DockerSandbox` & `dev_agent` vs subprocess guards | `RISOLTO & VERIFICATO` (container Docker reale `DA VALIDARE LIVE`) | `0b85e51` | `core/guardrails.py`, `core/coder_agent.py`, `actions/dev_agent.py` | `tests/test_phase4_remediation.py` |
| `CRIT-08` | Plugin `gemini_chat` rotto da `sandboxed=True` | `RISOLTO & VERIFICATO` (UI Qt reale `DA VALIDARE LIVE`) | `0b85e51` | `plugins/gemini_chat.py` | `tests/test_phase4_remediation.py` |
| `CRIT-09` | `viewer3d_screenshot` in `ValueError` & CI `--ignore=test_viewer3d.py` | `RISOLTO & VERIFICATO` (stack WebGL/GPU reale `DA VALIDARE LIVE`) | `0b85e51`, `bc45630` | `core/viewer3d.py`, `.github/workflows/quality-tests.yml` | `tests/test_viewer3d.py`, `tests/test_quality_ui_diag_wave_d.py` |
| `CRIT-10` | Split-brain & collisione porta `8765` + inversione `capabilities` | `RISOLTO & VERIFICATO` (unificazione runtime totale graduale dietro flag opt-in) | `3975aad`, `026dd2f`, `f8626e1` | `server/app.py`, `capabilities/providers.py`, `providers/base.py`, `kernel/dag.py`, `orchestrator/conversation.py` | `tests/test_architecture_boundaries.py`, `tests/test_nextgen_pillars_wave_e.py` |
| `CRIT-11` | Quadrupla telemetria HW & I/O sincrono `dashboard/server.py` | `RISOLTO & VERIFICATO` | `0b85e51`, `026dd2f` | `ui.py`, `core/hw_metrics.py`, `actions/system_monitor.py`, `dashboard/server.py` | `tests/test_performance_arch_wave_c.py` |
| `CRIT-12` | `restoreGeometry` unreachable (`ui.py:1682`) & `jarvis-hud-react/` orfano | `RISOLTO & VERIFICATO` (`jarvis-hud-react/dist` ispezionato con REA, lasciato intatto perché untracked) | `0b85e51`, `026dd2f` | `ui.py`, ispezione REA su `jarvis-hud-react/dist/` | `tests/test_phase4_remediation.py` |
| `CRIT-13` | `tool_server.py` write default & `dashboard/server.py` headers/upload TOCTOU | `RISOLTO & VERIFICATO` | `3b33ed3` | `core/tool_server.py`, `dashboard/server.py` | `tests/test_security_wave_a.py`, `tests/test_tool_server.py` |
| `CRIT-14` | Hardening `browser_control`, `web_search`, `connectors`/`mcp_transport` | `RISOLTO & VERIFICATO` (endpoint live `DA VALIDARE LIVE`) | `3975aad`, `4ef6596` | `actions/browser_control.py`, `actions/web_search.py`, `core/connectors.py`, `core/mcp_transport.py` | `tests/test_stability_wave_b.py`, `tests/test_phase5_mechanics.py` |
| `CRIT-15` | Gap CI (`ruff B904/SIM115`, `requirements`), `diagnostics.py`, `LLMEngine.embed` | `RISOLTO & VERIFICATO` (`mypy` ancora assente da `.venv`, documentato in `LIMITI.md`) | `0b85e51`, `026dd2f`, `bc45630` | `core/logging_config.py`, `core/llm_engine.py`, `.github/workflows/quality-tests.yml`, `requirements.txt`, `diagnostics.py` | `tests/test_performance_arch_wave_c.py`, `tests/test_quality_ui_diag_wave_d.py` |

---

## 3. Tracciabilità Pacchetti `IMPL-101..IMPL-112`

| ID | Descrizione | Stato | Commit | Note / Verifica |
|---|---|---|---|---|
| `IMPL-101` | Fix `WinError 10053` + lock `HudBridge` + skip idle | `RISOLTO & VERIFICATO` | `0b85e51` | `core/hud_bridge.py`, `core/tool_server.py`, `tests/test_audit_remediation.py` |
| `IMPL-102` | `trusted_internal_subprocess()` in `DockerSandbox` e `dev_agent` | `RISOLTO & VERIFICATO` | `0b85e51` | `core/guardrails.py`, `core/coder_agent.py`, `actions/dev_agent.py` |
| `IMPL-103` | `plugins/gemini_chat.py` `"sandboxed": False` | `RISOLTO & VERIFICATO` | `0b85e51` | `plugins/gemini_chat.py` |
| `IMPL-104` | Hardening `browser_control` exe + `resolve_safe_path` screenshot | `RISOLTO & VERIFICATO` | `3975aad` | `core/guardrails.py`, `actions/browser_control.py` |
| `IMPL-105` | `connectors` `streamable-http` + `mcp_transport` fresh headers in retry | `RISOLTO & VERIFICATO` | `3975aad` | `core/connectors.py`, `core/mcp_transport.py` |
| `IMPL-106` | `_save_config_key` atomico + testo DPAPI + `max_width >= 1` | `RISOLTO & VERIFICATO` | `3975aad` | `actions/screen_processor.py` |
| `IMPL-107` | `_run_bounded` in `web_search` (`_research`, `_price`, `_compare`) | `RISOLTO & VERIFICATO` | `3975aad` | `actions/web_search.py` |
| `IMPL-108` | Fix Ruff `B008`/`B023` + `B904`/`SIM115` ed estensione CI | `RISOLTO & VERIFICATO` | `3975aad`, `bc45630` | `dashboard/server.py`, `core/llm_client.py`, `actions/n8n_bridge.py`, `plugins/*`, `.github/workflows/quality-tests.yml` |
| `IMPL-109` | `LLMEngine.embed()`, `LLMCapabilityError`, adapter `Ollama`/`Gemini` | `RISOLTO & VERIFICATO` (chiamata rete live `DA VALIDARE LIVE`) | `026dd2f` | `core/llm_engine.py`, `core/ollama_adapter.py`, `core/gemini_adapter.py`, `tests/test_llm_engine.py` |
| `IMPL-110` | Lifecycle `MemoryStore.close()` allo shutdown runtime + redaction | `RISOLTO & VERIFICATO` | `4ef6596` | `core/memory_store.py`, `core/jarvis_runtime.py`, `tests/test_stability_wave_b.py` |
| `IMPL-111` | Riallineamento `LIMITI.md`, `MODULE_TRIAGE.md`, `SECURITY.md`, `INDEX.md`, `MANUALE_AMBIENTAZIONE.md` | `RISOLTO & VERIFICATO` | Wave F | File docs aggiornati al codice effettivo |
| `IMPL-112` | Centralizzazione `resolve_vision_model()` da `llm_policy.yaml` | `RISOLTO & VERIFICATO` | `026dd2f` | `core/llm_engine.py`, `actions/screen_processor.py`, `core/gui_observer.py`, `tests/test_capture_and_analyze_screen.py` |

---

## 4. Tracciabilità `BUG-01..BUG-24` e `SEC-001..SEC-016`

| ID | Stato | Commit | Verifica chiave |
|---|---|---|---|
| `BUG-01`, `SEC-002` | `RISOLTO & VERIFICATO` | `3b33ed3` | Gate conferme `file_processor(action="run")` + `dev_agent`; rimossi 2 `xfail` in `tests/test_file_processor.py` |
| `BUG-02` | `RISOLTO & VERIFICATO` | `3975aad` | `_quarantine_corrupt_memory` + blocco sovrascrittura `long_term.json` |
| `BUG-03` | `RISOLTO & VERIFICATO` | `3975aad` | `BrowserAutomation.close(timeout=5.0)` |
| `BUG-04` | `RISOLTO & VERIFICATO` | `0b85e51` | Drain bounded HTTP body in `HudBridge` / `tool_server` |
| `BUG-05`, `BUG-06`, `BUG-07`, `BUG-19` | `RISOLTO & VERIFICATO` (test GUI desktop reale `DA VALIDARE LIVE`) | `4ef6596` | Segnali Qt `_phone_connected_sig`, `_muted_sig`, `_quit_sig`, `JarvisUI.quit()`, `_ready_evt` in `wait_for_api_key()`, `_cam_lock` |
| `BUG-08`, `BUG-09` | `RISOLTO & VERIFICATO` | `0b85e51` | `restoreGeometry` fuori da `if problems:`, `"screenshot": 0` in `core/viewer3d.py` |
| `BUG-10`, `BUG-11` | `RISOLTO & VERIFICATO` | `4ef6596` | `_vision_busy` reset su fallimento/eccezione in `runtime/audio_io.py`; `except Exception:` in `Scheduler` |
| `BUG-12`, `BUG-13` | `RISOLTO & VERIFICATO` | `4ef6596` | Gruppo `"deck"` in `ToolRouter` e handler `studio_*` in `core/jarvis_hud.html`; rimossi gli ultimi 2 `xfail` |
| `BUG-14` | Nota: compatibilità stringhe `outcome` mantenuta su moduli esistenti; parser completo tool legacy fuori scope quick-fix | `PARTIAL / BY DESIGN` | Nuova telemetria/KG/MCP usa contratti strutturati; 40 azioni legacy non modificate |
| `BUG-15`, `BUG-20` | `RISOLTO & VERIFICATO` | `4ef6596` | Windowing `_local_messages` senza messaggi `role=="tool"` orfani; `tests/test_stability_wave_b.py` |
| `BUG-16` | `RISOLTO & VERIFICATO` | `4ef6596` | `WeakSet` su `_watched_pages` + stop loop e `join()` in `_BrowserSession.close()` |
| `BUG-17` | `RISOLTO & VERIFICATO` | `4ef6596` | `record_failure` su decode error + guard `isinstance(err, dict)` in `core/mcp_transport.py` |
| `BUG-18` | `RISOLTO & VERIFICATO` | `3b33ed3` | Upload anti-TOCTOU `os.open(..., os.O_CREAT | os.O_EXCL, 0o600)` in `dashboard/server.py` |
| `BUG-21`, `BUG-22`, `IMPL-108` | `RISOLTO & VERIFICATO` | `bc45630` | Tutte le 21 violazioni `B904`/`SIM115` chiuse; CI esteso; `mypy` documentato come `dev` opzionale non installato in `.venv` |
| `BUG-23`, `BUG-24` | Coperti nelle checklist di hardening/audit | `0b85e51`..`bc45630` | `rotating jarvis.diagnostics.log`, `OutboxPoller._seen` `OrderedDict` bounded (`10_000`) |
| `SEC-001` | `RISOLTO & VERIFICATO` | `3b33ed3` | `core/prompt.txt` boundary, `n8n_bridge`, `_wrap_untrusted_result` in `runtime/tool_dispatcher.py` |
| `SEC-003` | `RISOLTO & VERIFICATO` | `3975aad` | Anti Zip-Slip & path traversal chiusi |
| `SEC-004` | `RISOLTO & VERIFICATO` | `3975aad` | `server/app.py` porta `8768` + token auth middleware |
| `SEC-005`, `SEC-006` | `RISOLTO & VERIFICATO` | `3b33ed3` | Security headers & atomic upload su `dashboard/server.py`; `tool_server.py` default solo `read` |
| `SEC-007` | `RISOLTO & VERIFICATO` (confinamento low-rights OS `DA VALIDARE LIVE`) | `3b33ed3` | `install_subprocess_guards()` in `_plugin_sandbox_worker.py` + Job Object `ActiveProcessLimit=4` / `512MB` in `core/plugin_sandbox.py` |
| `SEC-008`, `SEC-009` | `RISOLTO & VERIFICATO` | `3b33ed3` | Denylist `.ssh`/`.aws`/`.gnupg`/`long_term.json`/`*.key/*.pem` in `resolve_safe_path`; allowlist `gh`; `core.api_keys.gemini_api_key()` in `file_processor.py` |
| `SEC-010..016` | `RISOLTO & VERIFICATO` | `3b33ed3`, `bc45630` | `trusted_internal_subprocess()` in `network_security.py`, `redact_sensitive` in `AuditLog` e `MemoryStore`, `append_rule(..., confirmed=True)`, `requirements.txt` allineato |

---

## 5. Tracciabilità Performance (`03`), Qualità/UI/CI (`07`), Next-Gen (`08`) & Ispezione REA

| Area | Interventi eseguiti | Commit | File / Test |
|---|---|---|---|
| **Telemetria HW & I/O async (`03`)** | Init lazy `_get_metrics()` in `ui.py`; memoizzazione errori WMI/pynvml/Windows GPU in `core/hw_metrics.py`; delega `actions/system_monitor.py`; `asyncio.to_thread` in `dashboard/server.py:/api/files` | `026dd2f` | `ui.py`, `core/hw_metrics.py`, `actions/system_monitor.py`, `dashboard/server.py`, `tests/test_performance_arch_wave_c.py` |
| **Caching, Walk & Boot (`03`)** | Client `httpx` pooled compatibile con monkeypatch in `core/brain_router.py`; cache `rag_file_meta` `(size, mtime_ns)` in `core/local_rag.py`; cache `(mtime_ns, size)` con `deepcopy` in `memory/memory_manager.py`; `_iter_pruned_files` (`os.walk` potato) in `core/computer_loop.py`; skip `stdlib_module_names` in `core/action_loader.py`; `MockChatbot` lazy in `main.py` | `026dd2f` | `tests/test_performance_arch_wave_c.py` |
| **Architettura & Dead code (`03`/`05`)** | Spostati protocolli canonici in `capabilities/providers.py` (0 import da `providers.*`, test AST in `tests/test_architecture_boundaries.py`); rimossi `actions/proactive.py` e `core/installer.py` | `026dd2f` | `capabilities/providers.py`, `providers/base.py`, `tests/test_architecture_boundaries.py` |
| **UI Avatar / CI / Diagnostica (`07`)** | Cablati `HudBridge.push_visemes(text)` e `HudCanvas.glance()`/`JarvisUI.glance()`; `B904`/`SIM115` a 0 errori in CI; rimosso `--ignore=tests/test_viewer3d.py` in favore di marker; rimosso `pytest.ini` da `build-sidecars.yml`; allineato `requirements.txt`; aggiunto `diagnostics.py --non-destructive` (`check_sqlite_health`, `check_local_ports`, `check_ollama_local`, `check_secret_store`) | `bc45630` | `.github/workflows/quality-tests.yml`, `.github/workflows/build-sidecars.yml`, `requirements.txt`, `core/hud_bridge.py`, `ui.py`, `diagnostics.py`, `tests/test_quality_ui_diag_wave_d.py` |
| **JARVIS VIII Opt-In (`08` Pilastri 1–6)** | `EventEnvelope` (`kernel/events.py`); `DAGTaskEngine` (`kernel/dag.py`); `parallel_tools=True` (`orchestrator/conversation.py`); tabelle SQLite KG `kg_nodes`/`kg_edges` + `upsert_entity`/`link_entities`/`query_neighbors`/`hybrid_search` con redaction (`core/memory_store.py`); `split_tts_clauses` + `barge_in`/`cancel_speaking()` (`providers/engine_pipeline.py`); `mark_review_required` & audit blocco su `review_required` (`core/skills.py`) | `f8626e1` | `tests/test_nextgen_pillars_wave_e.py` |
| **Ispezione REA `jarvis-hud-react/dist/`** | Eseguito tool MCP REA `analyze_javascript_application` su `C:\Users\PC\Downloads\jarvis-vii-app\jarvis-hud-react\dist` (evidence `ev_fafbbf8fbdee741cddadcf06c9ca2c735b9d34fd581cf9b92a6dadead2b50f6d`): rilevato entrypoint Vite `index.html` (`466` B, sha256 `2425bef...`) che carica `/assets/index-CmsnDN1r.js` (`249.866` B, sha256 `cf8a671...`) e `/assets/index-BCh84v7N.css`. Il parser AST JavaScript interno di REA ha raggiunto il limite heap worker (`1024` MB, exit code `134`), lasciando il grafo semantico in stato `partial`; cartella lasciata non modificata e non tracciata su Git. | `N/A (untracked)` | Evidenza REA + `jarvis-hud-react/dist/index.html` |

---

## 6. Riepilogo Elementi Residui `DA VALIDARE LIVE`

Nessuno di questi punti è certificabile in assenza di hardware fisico, display desktop Windows 11 o credenziali/servizi esterni reali:

1. **Audio & Gemini Live**: microfono fisico, altoparlanti, driver PortAudio/WASAPI, `EchoGuard` live e conversazione vocale completa (`models/gemini-2.5-flash-native-audio-preview-*`).
2. **Pipeline Locale Vocale**: esecuzione end-to-end STT (`faster-whisper`) + LLM (`Ollama`) + TTS (`Piper`) con `barge_in=True` reale.
3. **Desktop Qt + WebEngine + WebGL (`viewer3d`)**: test marcati `@pytest.mark.live` / `@pytest.mark.needs_local_gpu_stack` (`tests/test_viewer3d.py`, `tests/test_ui_panels.py`), rendering 3D/Cesium GEV su `:4173` e segnale visemi/glance su GUI reale.
4. **Servizi Esterni & Infrastruttura**: workflow reali `n8n` Cloud, flussi OAuth PKCE (`Gmail`/`Calendar`/`Spotify`/`Canva`/`Higgsfield`), server HTTPS Dashboard su rete LAN mobile, `DockerSandbox` su Docker Desktop, build/smoke dei sidecar nativi `.NET` e `Rust` (`requires_sidecar_binary`), ed efficacia empirica dei marcatori `<<<UNTRUSTED>>>` verso LLM live.

---

## 7. Esito Verifica Finale (Post-Ultima Modifica)

Tutti i gate locali seguenti sono stati rieseguiti **dopo l'ultima modifica al codice** sul branch `feat/goal-complete-audit-remediation`:

| Verifica | Comando Eseguito | Esito |
|---|---|---|
| **Bytecode Compile** | `.\.venv\Scripts\python.exe -m compileall -q actions capabilities core dashboard kernel memory orchestrator plugins providers runtime server main.py ui.py diagnostics.py` | **Exit `0`** |
| **Ruff Static Gate (Esteso)** | `.\.venv\Scripts\python.exe -m ruff check --select F821,B023,B008,B904,SIM115,RUF006,S108,S602 --exclude my-prompt-library .` | **Exit `0`** (`All checks passed!`) |
| **Diagnostica Non Distruttiva** | `.\.venv\Scripts\python.exe diagnostics.py --non-destructive` | **Exit `0`** (`SQLite` SKIP assenza db, `Porte Locali` OK, `Ollama Locale` OK 3 modelli, `SecretStore` OK 12 chiavi, 0 segreti stampati) |
| **Pytest Non-Live (Run #1)** | `.\.venv\Scripts\python.exe -m pytest -q --tb=short -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30` | **Exit `0`** |
| **Pytest Non-Live (Run #2 consecutiva)** | `.\.venv\Scripts\python.exe -m pytest -q --tb=short -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30` | **Exit `0`** (**`2547` PASS**, `8` SKIP condizionali, `0` FAIL, `0` xfail in `110.81 s`) |
| **Scansione Secret Leak su Diff** | `git diff -U0 main..HEAD` vs pattern chiavi (`AIza`, `sk-`, `ghp_`, `github_pat_`, `AKIA`) | **`SECRET_HITS: 0`** |
