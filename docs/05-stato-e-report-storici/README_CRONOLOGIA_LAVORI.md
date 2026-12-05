# JARVIS VII — Cronologia dei lavori (chat di remediation, UI e conferme HUD)

Documento riepilogativo di tutto ciò che è stato analizzato, implementato e corretto nelle sessioni di lavoro su `jarvis-vii-app`.
Ogni capitolo ha: **contesto**, **bug / problemi**, **come sono stati sistemati**, **verifiche**.

> Nota: i capitoli 1–13 riassumono il lavoro già committato sui branch `fix/phase6-*`, `chore/organize-workspace-and-onboarding` e `feat/goal-complete-audit-remediation` (hash dei commit indicati dove noti). Il capitolo 14 descrive l'ultima sessione (conferme HUD / GEV), le cui correzioni risultano ancora **non committate** nell'albero di lavoro.

## Indice

1. [Batch Quick Wins P0](#1-batch-quick-wins-p0)
2. [Batch Hardening P0/P1](#2-batch-hardening-p0p1)
3. [Riorganizzazione workspace e manuale](#3-riorganizzazione-workspace-e-manuale)
4. [Remediation Wave A→F](#4-remediation-wave-af)
5. [Pannelli HUD che laggano](#5-pannelli-hud-che-laggano)
6. [Nuove capacità: schermo, terminale, lavagna, chatbot web](#6-nuove-capacità-schermo-terminale-lavagna-chatbot-web)
7. [Regola di obbedienza e limite legge UE](#7-regola-di-obbedienza-e-limite-legge-ue)
8. [Analisi e hardening dei watchdog](#8-analisi-e-hardening-dei-watchdog)
9. [Processi zombie e orfani](#9-processi-zombie-e-orfani)
10. [Evoluzione della UI: nativa → ibrida → cockpit](#10-evoluzione-della-ui-nativa--ibrida--cockpit)
11. [Bug della nuova interfaccia](#11-bug-della-nuova-interfaccia)
12. [JARVIS controlla la propria UI (`hud_control`)](#12-jarvis-controlla-la-propria-ui-hud_control)
13. [Chat capsula e cockpit finale](#13-chat-capsula-e-cockpit-finale)
14. [Ultima sessione: conferme HUD e GEV](#14-ultima-sessione-conferme-hud-e-gev)
15. [Cose ancora da validare / aperte](#15-cose-ancora-da-validare--aperte)
16. [Comandi di verifica usati](#16-comandi-di-verifica-usati)

---

## 1. Batch Quick Wins P0

Branch `fix/phase6-quick-wins-p0` (commit `0b85e51`).

### Bug
| ID | Problema |
|---|---|
| IMPL-101 | `WinError 10053` e race condition su `HudBridge` / `tool_server` (body POST non drenato su reject precoci, stato condiviso senza lock) |
| IMPL-102 | `DockerSandbox` e `dev_agent` bloccati dai subprocess guard (mancava `trusted_internal_subprocess()`) |
| IMPL-103 | `plugins/gemini_chat.py` non funzionava sotto sandbox (apre una finestra Qt) |
| BUG-08 / BUG-09 | `viewer3d` non permetteva `screenshot`; `restoreGeometry` in `ui.py` non veniva eseguito se c'erano problemi |
| Log | `jarvis.diagnostics.log` cresceva senza limite |

### Fix
- `hud_bridge.py` / `tool_server.py`: `_drain_request_body()` bounded (≤ 65536 B) e `close_connection = True`; stato protetto da `self._lock`; polling hardware saltato senza client SSE.
- `guardrails.py`, `coder_agent.py`, `dev_agent.py`: chiamate docker/venv/VS Code avvolte in `trusted_internal_subprocess()`.
- `gemini_chat.py`: `"sandboxed": False`.
- `viewer3d.py`: `"screenshot": 0` in `ALLOWED`; `ui.py`: `restoreGeometry` spostato fuori dal blocco `if problems`.
- `logging_config.py`: `RotatingFileHandler` (10 MB × 3 backup).

### Verifiche
Suite non-live exit 0; 5/5 run di `test_a01_hud_bridge_enforces_ephemeral_token`; ruff bug-risk pulito sui file di produzione.

---

## 2. Batch Hardening P0/P1

Branch `fix/phase6-hardening-p0` (commit `3975aad`).

| ID | Problema → Fix |
|---|---|
| IMPL-104 | Browser lanciati senza guard → `trusted_internal_subprocess()` + validazione path screenshot (`resolve_safe_path`, solo png/jpg) |
| IMPL-105 | Health check MCP `streamable-http` dava falso "ready"; header non rinnovati nei retry → stato `unreachable`; header ricalcolati nel loop di retry |
| IMPL-106 | `screen_processor` scriveva config non atomicamente → `_atomic_write_json` + lock; validazione `max_width` |
| IMPL-107 | `web_search` senza timeout → `_run_bounded(..., timeout)` su research/price/compare |
| CRIT-04 | **Zip-Slip / path traversal** in `file_processor`, `file_controller`, `code_helper` → `_safe_extract_archive()` con limiti anti zip-bomb; blocco `..`/separatori in `rename_file` |
| CRIT-05 | `long_term.json` corrotto veniva sovrascritto → quarantena `.corrupt.<ts>.bak` + `RuntimeError` |
| CRIT-06 | `BrowserAutomation.close()` bloccante → lock + timeout 5 s |
| SEC-004 | Server headless sulla stessa porta di `HudBridge` (8765) → porta 8768 + `api_token` con `hmac.compare_digest` |
| IMPL-108 | B008 / B023 di ruff risolti |

Verifiche: suite non-live exit 0; ruff `F821,B023,B008,RUF006,S108,S602` pulito.

---

## 3. Riorganizzazione workspace e manuale

Branch `chore/organize-workspace-and-onboarding` (commit `4b78548`).

- Root ripulita: restano solo entrypoint, config/packaging, policy/licenze e i due ingressi documentali.
- `docs/` suddiviso e **etichettato**: `01-guide-e-setup`, `02-architettura`, `03-piani-e-implementazione`, `04-analisi-e-audit`, `05-stato-e-report-storici`, `06-archivio-varie`, `07-gev-project-archive`.
- Creati `MANUALE_AMBIENTAZIONE.md` (mappa a tag, tabella porte, quickstart Windows, "dove trovo / dove metto cosa") e `docs/INDEX.md`.
- **Problema segnalato:** i 10 file di analisi "erano scomparsi" → in realtà spostati in `docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/` (nulla perso); link aggiornati.
- Verifiche: 73/73 link relativi validi, suite non-live e ruff exit 0.

---

## 4. Remediation Wave A→F

Branch `feat/goal-complete-audit-remediation`, a partire dai 10 documenti di audit (`00_MASTER_REPORT…` → `08_VISIONARIO_NEXTGEN`) più il registro `09_REMEDIATION_EXECUTION_LEDGER.md`.

| Wave | Commit | Tema | Problemi risolti / contenuto |
|---|---|---|---|
| A | `3b33ed3` | Sicurezza | Contenuti esterni marcati `<<<UNTRUSTED>>>` (prompt, n8n, dispatcher); conferma su `file_processor(run)` e `dev_agent`; `tool_server` read-only; headers/upload sicuri nella dashboard; Job Object nei plugin; blocco path sensibili (`.ssh`, `.aws`, `.pem`…); redazione `AuditLog` |
| B | `4ef6596` | Stabilità | Segnali Qt thread-safe; reset `_vision_busy` su errore; resilienza Scheduler; cache bounded; circuit breaker MCP; chiusura pulita SQLite/browser allo shutdown |
| C | `026dd2f` | Performance/architettura | Init lazy metriche; cache `mtime_ns`; scanner che salta `.git`/`node_modules`/`.venv`; `asyncio.to_thread`; `LLMEngine.embed()`; `resolve_vision_model()`; rimossi `actions/proactive.py` e `core/installer.py` |
| D | `bc45630` | Qualità/diagnostica | 21 violazioni B904/SIM115; CI più severa; `requirements.txt` allineato; `diagnostics.py --non-destructive` |
| E | `f8626e1` | Fondamenta JARVIS VIII (opt-in) | `EventEnvelope`, `DAGTaskEngine`, tool paralleli, knowledge graph SQLite, `split_tts_clauses`/barge-in, gate su skill `review_required` |
| F | `bd4110b` | Documentazione | Manuali allineati + ledger 09 |

Verifica finale: compileall 0, ruff 0, anti-secret-leak `SECRET_HITS: 0`, suite completa due volte consecutive: **2547 pass, 0 fail**.

---

## 5. Pannelli HUD che laggano

**Sintomo:** pannelli che vanno a scatti, spariscono e ricompaiono.

**Diagnosi:** collasso del compositor Chromium/QtWebEngine: `backdrop-filter` + `clip-path` + `zoom` sopra un canvas WebGL che ridisegna a 30 fps; gauge SVG con `drop-shadow` animato ogni secondo; timer Qt inutili sul thread GUI.

**Fix** (commit `9ec6f26`, poi `43a3bc8`):
- Rimossi `backdrop-filter`, `contain`, `clip-path`, `zoom`, overlay `body::before/after`, `drop-shadow` delle gauge.
- Pannelli con layer stabile (`translateZ(0)`, `isolation:isolate`); pixel ratio WebGL ≤ 1; particelle ridotte; niente scritture DOM se la posizione non cambia.
- Broadcast SSE stats da 1 s a 2 s; stop di `_hud_reload_timer` e `_clock_tmr` quando l'HUD web è attivo.
- Three.js **lazy e fault-tolerant** (`ensureSystem`, `webglcontextlost/restored`, auto-fallback `low-gpu`, modalità ⚡ 2D SAFE).
- Auto-recovery del renderer WebEngine (`renderProcessTerminated`, max 3 tentativi).
- Verifica: 112 passed / 7 skipped (richiedono display reale).

---

## 6. Nuove capacità: schermo, terminale, lavagna, chatbot web

Piano `/grill-me` in 4 fasi (commit `75aa537`).

| Fase | Contenuto |
|---|---|
| 1 — Schermo & web | `browser_automation`: back/forward, scroll, `list_elements`, `read_full`, `highlight`, `explain_page`, profilo persistente; nuovo `screen_assistant` (UIA + OCR, `click_label` con conferma) |
| 2 — Terminale | `core/terminal_helper.py` + `terminal_assistant`: ricerca file/eseguibili, comandi rapidi con blocco dei distruttivi, creazione/esecuzione script Python (validazione AST) |
| 3 — Lavagna | `core/study_maps.py` + `study_whiteboard`: **13 tipi di mappe** (mentale, concettuale, a punti, tematica, fisica, politica, timeline, Ishikawa, matrice, flowchart, Cornell, Venn, albero/piramide), export SVG/PNG/HTML |
| 4 — Chatbot web | `web_chatbot`: DeepSeek, ChatGPT, Claude, Perplexity su profilo Chrome persistente; rilevamento login/CAPTCHA → `needs_user_action`, **nessun bypass** |

Verifica: 200 passed; 105 azioni scoperte da `discover_actions`.

---

## 7. Regola di obbedienza e limite legge UE

Commit `76a9c41`. JARVIS obbedisce all'utente con il solo limite di danno alla comunità/terzi e violazione di leggi UE. Aggiunta a `regole e vincoli.md`, `core/prompt.txt`, `soul.md`, `core/gemini_chat.py`; test `test_prompt_obedience_rule.py`. I gate tecnici di conferma per azioni distruttive restano intatti.

---

## 8. Analisi e hardening dei watchdog

Mappati 6 supervisori Python (+ 1 JS `aisWatchdog.js` in GEV). Commit `35c507a`.

| Problema | Fix |
|---|---|
| `ProcessWatchdog` senza backoff → crash-loop infinito | `max_consecutive_restarts=5`, backoff esponenziale, `status()`, `unregister()`, reset su ripresa |
| `register()` impossibile dopo `start()` | Consentito (protetto da `RLock`) |
| Timeout coda 20 s troppo bassi per nuovi tool | `web_chatbot` 110 s, `terminal_assistant` 75 s, `screen_assistant` 45 s, `study_whiteboard` 30 s |
| `HeartbeatThread.start()` non riavviabile | Ricrea il `Thread` dopo `stop()` |
| `ScreenWatchdog` solo stop su pagamenti | Opzione `watch_keywords` → `keyword_matched` (pagamento ha sempre priorità) |

Verifica: 54 passed.

---

## 9. Processi zombie e orfani

Commit `b4af0c7`.

| Problema | Fix |
|---|---|
| Falsi positivi su Windows (processi di sistema/launcher chiusi contati come orfani) | `find_zombies()` ignora i protetti; `_is_zombie_alert_row()` allarma solo per vero `STATUS_ZOMBIE` o orfani con CPU/RAM ≥ 80% |
| Allarme proattivo continuo "Rilevati processi zombie." | Risolto dalla stessa distinzione |
| Chrome/Playwright di `web_chatbot` lasciato aperto alla chiusura | `close_default_bridge()` in `atexit` e `shutdown_runtime()` |
| Sottoprocessi senza Job Object | Nuovo `attach_kill_on_close_job()` in `core/process_lifecycle.py`, usato da `_gev_mcp_client`, `local_3d_gen`, `sidecar_runtime` |

Verifica: 182 passed.

---

## 10. Evoluzione della UI: nativa → ibrida → cockpit

| Passo | Commit | Cosa |
|---|---|---|
| UI PyQt6 nativa di default | `9cabbd2` | `use_html_hud()` (HTML con `JARVIS_HTML_HUD=1`); lavagna nativa `NativeStudyWhiteboard` (QGraphicsView + SVG) |
| Contenuto HTML portato in nativo | `379ec29` | `NativeJarvisHud`: 17 moduli, gauge QPainter, 4 tab (Chat/Dati/Sistema/Plugins), scenari |
| HUD ibrido | `7e86227` | Centro HTML5 Canvas offline (`hybrid_center.py`) + cornice PyQt6; `JARVIS_HYBRID_CENTER=0` per forzare il nativo |
| Immagine J.A.R.V.I.S in 2D SAFE | `10cbcf1` | `assets/jarvis_2d_safe.jpg` (poi rimossa la modalità, vedi sotto) |
| Anelli robotici | `d87e8ae`, `5e4da04` | Cerchi tagliati blu metallico su nero, menu ad arco per punti/sezioni/sotto-sezioni, zoom/pan |
| Redesign a 3 anelli (stile Iron Man) | `bbe5ac8` | Nucleo ora/JARVIS, telemetria a 8 tacche, 4 settori (DATI, SISTEMA, PLUGINS, AZIONI RAPIDE) con callout orizzontali; palette per stato (ciano, oro, smeraldo, rosso) |
| Callout dal lato cliccato | `f528338` | La tabella si apre dal lato del settore, non sempre a destra |

---

## 11. Bug della nuova interfaccia

| Bug | Causa | Fix (commit) |
|---|---|---|
| **Crash all'apertura del microfono** | `set_audio_level()` chiamato da thread audio → `QWidget.update()` / `runJavaScript()` fuori dal thread GUI | Livello atomico + timer 50 ms sul thread GUI; segnale `_js_dispatch_sig` (`ccd3e9c`) |
| Risposte scritte non visibili in chat | Routing case-sensitive (`JARVIS:` vs `Jarvis:`) | Routing case-insensitive (`10cbcf1`) |
| Barra/cornice vecchia riappariva e schiacciava il centro (463 px) | `_render_panels()` non copriva `_native_hud` | Protezione estesa; centro a 622 px (`4287f69`) |
| Click/hover sfasati su HiDPI 125–150% | Matrice DPR non riapplicata a ogni frame, niente `ResizeObserver` | `setTransform` per frame + `ResizeObserver`; soglia drag 8 px |
| Archi espansi tagliati fuori schermo | Nessun fit | `autoFit` 0.86 / 0.74 in rendering e hit-test |
| Testo dei settori sborda | Etichette lunghe | Etichette `short` + `maxWidth` sulla corda |
| Anello telemetria sempre a 0% | Nessuna sorgente live | `_poll_live_stats` ogni 2 s con psutil |
| "Integrazioni" e "Gestione plugins" non si aprivano | `dialog.exec()` dentro il callback `javaScriptConsoleMessage` e overlay coperto dalla superficie GPU | `QTimer.singleShot(0, …)`; `PluginManagerOverlay` come `QDialog` always-on-top (`ed2b568`) |
| `ERR: Dictation is already recording` | `_system_action("dictation")` passava sempre `True` | Toggle con `_dictation_active`, pulsante 🎙/■ sincronizzato |

---

## 12. JARVIS controlla la propria UI (`hud_control`)

Commit `d2513d8`: azioni `open_ring`, `close_ring`, `zoom`, `open_panel`, `toggle_2d_safe`, `ring_action`; bridge Qt ↔ HTML5 via `_native_hud_cmd_sig`. Commit `bbe5ac8`: ring `azioni` / alias `quick`.

### Bug: "apri anello sistema" → "la richiesta è scaduta" (commit `ff58df9`)
- **Causa 1:** `hud_control(action="status")` non esisteva → timeout 20 s.
- **Causa 2:** `_release_command_after_timeout()` liberava la coda ma lasciava il `task_id` scaduto in `_LiveTurnCorrelator._turns`, quindi la richiesta seguente veniva rifiutata.
- **Fix:** `discard_task()` nel correlatore; nuova azione `status` che elenca anelli, pannelli e azioni.

---

## 13. Chat capsula e cockpit finale

- **Capsula chat** (`5140ad7`): centrata, 3 altezze (115/185/320 px), bolle asimmetriche con orario (tu = oro a destra, JARVIS = ciano a sinistra, errori rosso/arancione), codice inline in Consolas con escape HTML, mic/dettatura, TaskRunner sottile.
- **Cockpit** (`ed2b568`): `hud_widgets.py` con badge J.A.R.V.I.S., radar Wi-Fi (netsh + ARP, senza admin), log live, integrità, meteo Open-Meteo (refresh 15 min, fallback offline), sotto-agenti, onde vocali. Rimosso 2D SAFE.
- **Senza cornici / integrità circolare** (`db2bf9b`) e **colonne e chat nere `#000000`** (`1b42d2f`), verificato campionando i pixel.
- **Allineamento all'immagine di riferimento** (`d6a2704`): 4 mini-anelli, radar con etichette `E-…`, barre sistema, log terminale `>`, timeline a 19 giorni, orologio digitale, integrità 360° con scritta INTEGRITY, meteo a 4 giorni, Agent Roster, onda ECG, chat a tutta larghezza in basso.

---

## 14. Ultima sessione: conferme HUD e GEV

### Sintomi riportati
1. `GEV: caricamento fallito da http://127.0.0.1:4173/?ui=panels` → `ERR_CONNECTION_REFUSED`.
2. "apri iris" / "apri terminale": JARVIS diceva "conferma sull'HUD", ma **nessun popup** compariva.
3. "apri mappe concettuali": confermare sull'HUD non faceva nulla.
4. Il radar "non mostra niente".

### Diagnosi (da `logs/jarvis.log` e `logs/gev.log`)
- Per "apri iris" e "apri terminale" **nessun tool veniva chiamato**: il modello Gemini *dichiarava* di aver chiesto conferma senza eseguire azioni (nessuna riga `🔧 app_launcher` / `terminal_open`). Non esisteva alcuna richiesta da mostrare.
- "apri mappe concettuali" finiva su `workspace_open` (workspace Chrome) invece che sulla lavagna di studio.
- In quella sessione GEV non era mai stato avviato → porta 4173 chiusa.
- Il percorso di conferma del registry (`core/confirm.py` → `ActionRegistry._request_hud_approval`) funziona **solo se il ContextEngine è avviato**; altrimenti l'azione è rifiutata con "Active window context is unavailable".

### Correzioni (già presenti nell'albero di lavoro, non committate)
| File | Modifica |
|---|---|
| `core/prompt.txt`, `core/tool_router.py` | "apri iris" → `hud_control(reveal)`; "apri mappe concettuali" → `study_whiteboard(generate, concept_map)`; gruppo `iris` nel router |
| `core/confirm.py`, `runtime/live_session.py` | `resolve_from_chat` + callback `on_result`: la conferma funziona anche scrivendo "confermo" in chat |
| `runtime/tool_dispatcher.py` | Le azioni distruttive del registry passano alla conferma HUD; restano i gate in chat per `terminal_run`, `fix_github_issue`, `shutdown_jarvis`, ecc. |
| `plugins/gev_plugin.py` | Avvio GEV riscritto (Vite su 4173 + bridge MCP) |
| `main.py`, `ui.py`, `ui_components/*`, `actions/app_launcher.py`, `actions/terminal_open.py` | Allineamenti collegati |

### Test manuali con l'app reale (`.\.venv\Scripts\python.exe main.py`, input via pyautogui)
| Prova | Esito |
|---|---|
| Avvio GEV | pronto in ~10 s, `http://127.0.0.1:4173/` risponde **200** |
| "apri iris" | `hud_control reveal` → `done`, Iris si apre senza conferma |
| "apri mappe concettuali" | banner **"Approve action: study_whiteboard"** visibile; clic su CONFIRM → `[CONFIRM] HUD authorize received` → lavagna "Mappa concettuale" aperta |
| "apri terminale" | banner di conferma; digitando "confermo" in chat → `[CONFIRM] Chat authorize received` → **Windows Terminal aperto** |

Suite pytest collegate (`test_confirm_keyed`, `test_app_launcher`, `test_gev_plugin`, `test_terminal*`, `test_hud_control`, `test_study_whiteboard`, `test_native_ui_and_whiteboard`, `test_local_chat_routing`, `test_live_action_wiring`): tutte verdi.

---

## 15. Cose ancora da validare / aperte

- **Radar:** nel test mostrava contatti (E-1…E-127); il "non mostra niente" non è stato riprodotto.
- **Barra strumenti HUD** a ~970 px: il testo "HOVER: ANTEPRIMA · CLICK SETTORE: ZOOM" si sovrappone ai controlli zoom/stato (solo estetico).
- **Tab GEV nell'HUD:** non verificato se carica prima che il server sia pronto (origine del "caricamento fallito" iniziale).
- **Microfono fisico assente** (Windows usa "Missaggio stereo"): solo warning.
- **Da validare live** (hardware/servizi reali): Gemini Live full-duplex, pipeline vocale locale, rendering WebGL/GEV su GPU, n8n/OAuth/Docker/sidecar .NET e Rust, efficacia dei marcatori `<<<UNTRUSTED>>>` verso un LLM reale.
- Le modifiche del capitolo 14 vanno ancora **committate**.

---

## 16. Comandi di verifica usati

```powershell
# Suite completa non-live
.\.venv\Scripts\python.exe -m pytest -q --tb=short -m "not live and not benchmark and not requires_sidecar_binary" --timeout=30

# Lint bug-risk
.\.venv\Scripts\python.exe -m ruff check --select F821,B023,B008,B904,SIM115,RUF006,S108,S602 --exclude my-prompt-library .

# Compilazione e check di avvio
.\.venv\Scripts\python.exe -m compileall -q core actions plugins ui_components ui.py
.\.venv\Scripts\python.exe main.py --check-startup
.\.venv\Scripts\python.exe diagnostics.py --non-destructive

# Avvio reale dell'app
.\.venv\Scripts\python.exe main.py
```


---

## Capitolo Agent OS e Cua Driver

### Cosa è stato aggiunto
- **Cua Driver** (trycua/cua, `cua-driver-rs` 0.73.1) installato con lo script ufficiale (`irm https://cua.ai/driver/install.ps1 | iex`), telemetria disabilitata.
- **`core/agent_os.py`**: kernel Agent OS minimale (non è il pacchetto esterno `agent-os-kernel`): mediazione di ogni tool call (policy + rate limit), memoria persistente dei task in SQLite (`data/agent_os.db`), permessi temporanei (grant) e audit. Policy opzionale in `data/agent_os_policy.json` (non modificabile dall'agente). Disattivabile con `JARVIS_AGENT_OS=0`.
- **`actions/agent_os.py`**: tool per status, policy, check, task_begin/status/list/resume/finish.
- **`actions/cua_driver.py`**: ponte verso la CLI `cua-driver` (launch_app, get_window_state, click, type_text, hotkey, ...). `kill_app`, clipboard e `install_extension` sono negati.
- Router (`core/tool_router.py`), prompt (`core/prompt.txt`) e whitelist subprocess (`core/guardrails.py`) aggiornati.

### Bug trovati e correzioni
| Bug | Correzione |
|---|---|
| Subprocess `cua-driver.exe` bloccato ("executable not whitelisted") | `trusted_internal_subprocess()` + voce in `_INTERNAL_EXECUTABLES` |
| `stale_element_token` tra chiamate CLI separate | sessione driver nominata `jarvis` aggiunta automaticamente |
| App single-instance (Notepad): pid del launcher morto | diff di `list_windows` prima/dopo il lancio (`new_windows`) |
| "notepad" apriva Notepad++ | alias app (Blocco note, Paint) con AUMID |
| Screenshot base64 saturavano il contesto | campi `*_b64` rimossi dalla risposta |
| Il modello non vede il risultato del lancio (va solo nel log HUD) e passa pid 0/inventato | pid attivo memorizzato; pid mancante/0 mappato sull'app appena lanciata e coperta dal grant |
| Conferma HUD richiesta per ogni click/type | grant 15 min sull'app lanciata dopo approvazione |
| Policy aggirabile via `action=call` + `tool=kill_app` | mediazione controlla sia `action` sia `tool` |

### Test
- `tests/test_agent_os.py` (policy, rate limit, task memory, mediazione, slimming, grant). Suite completa verde, ruff pulito sui file nuovi.
- Live (app reale, Gemini): "usa cua driver per aprire il blocco note" → conferma → "scrivi ... ciao da jarvis agent os" → testo verificato nell'albero UIA di Blocco note.

### Limiti noti
- Calcolatrice non installata su questa macchina.
- Dopo la conferma HUD il modello non continua da solo: serve un nuovo messaggio.

---

## Capitolo Giochi, Calcolatrice e agent-os-kernel

- **`actions/game_launcher.py`**: avvia giochi Steam/Epic per nome (`Crusader Kings III`) o tramite il percorso completo dell'exe (es. `...\steamapps\common\Crusader Kings III\binaries\ck3.exe`). I giochi Steam partono via `steam://rungameid/<appid>` (overlay/DRM funzionanti); l'exe deve stare dentro una libreria Steam/Epic, installer/uninstaller/shell sono bloccati. `action=list` elenca i giochi installati. Richiede conferma HUD (risk_class `write`). Verificato dal vivo: CK3 avviato tramite Steam (Paradox Launcher). Test: `tests/test_game_launcher.py`.
- **Calcolatrice** installata con winget (Microsoft Store) e alias `calcolatrice`/`calculator` in `cua_driver`. Verificato: 7 + 8 = 15 tramite click UIA. I tasti semplici non passano da `hotkey` (solo acceleratori): usare `click` sui pulsanti.
- **`agent-os-kernel` 3.7.0** (Microsoft) installato nel venv; il kernel di JARVIS (`core/agent_os.py`) resta indipendente e non lo richiede.

- **game_launcher, ricerca autonoma dell'exe**: ction=find restituisce il percorso esatto (scansione libreria Steam/Epic); launch con 
ame + direct=true avvia l'exe senza chiedere il percorso all'utente. Verificato dal vivo: 'apri victoria 3 da .exe' → conferma → ictoria3.exe avviato (PID reale). Prima il modello chiedeva il percorso dopo un timeout.

## Capitolo Auto-approvazione

- Le conferme HUD e quelle esplicite sono ora automatiche (default `JARVIS_AUTO_APPROVE=1`; `=0` ripristina il flusso manuale). Implementato in `core/confirm.py` (`request`/`request_keyed` eseguono subito l'azione, con audit `approved`) e in `runtime/tool_dispatcher.py` (`user_confirmed` automatico). Restano manuali: `restart`, `shutdown`, `toggle_wifi`, `shutdown_jarvis`, `fix_github_issue` (pubblica PR), `computer_input` e `agent_loop`. Le policy Agent OS e i blocchi di sicurezza (eseguibili vietati, percorsi sensibili) restano attivi. Verificato dal vivo: Blocco note aperto e scritto in un solo turno, senza conferme.

## Capitolo Creazione script Python

- Bug: 'crea programma .py sul desktop' → il modello chiedeva il nome e poi chiamava `create_python` senza `code` (errore). Correzioni: `directory='Desktop'/'Scrivania'/'Documenti'/'Downloads'` ora si risolve nella cartella reale (`_known_folder`, OneDrive-aware; prima finiva relativa alla cwd), nome file automatico se assente, errore con istruzione esplicita di scrivere il codice, descrizione del tool e regola in `core/prompt.txt` (codice completo in `code`, `run_after=true`, pathlib `Path.home()/'Desktop'`, mai chiedere nome/codice). Verificato dal vivo: script creato ed eseguito al primo tentativo (test in `tests/test_study_whiteboard.py`).

## Cartella unica per i progetti Python (Desktop\jarvis.py)

- Richiesta: ogni progetto .py creato da JARVIS deve stare in `C:\Users\PC\Desktop\jarvis.py`.
- Fix: `default_workspace_dir()` in `core/terminal_helper.py` ora punta a `<Desktop reale>\jarvis.py`; anche `directory=Desktop/Scrivania` viene reindirizzato lì. Aggiornati prompt, descrizione del tool e test.
- Verifica: suite pytest verde, creazione reale in `Desktop\jarvis.py\`.


## Script Python con pausa finale (premi INVIO per chiudere)

- `create_python` aggiunge in coda allo script una pausa `Premi INVIO per chiudere...` e, con `run_after`, apre il programma in una finestra console visibile che resta aperta finche l'utente non preme un tasto. L'esecuzione catturata (per riferire l'output) usa `JARVIS_HEADLESS=1` e non si blocca. Test aggiornati, suite verde.


## Watchdog e risposte vocali lunghe

- Problema: dopo 20 s il watchdog della coda ('comando bloccato') interrompeva le risposte parlate lunghe. Fix: `set_speaking(True)` aggiorna l'heartbeat del comando attivo (`QueueCommandState.touch`) e, a comando concluso con voce in corso, l'attesa passa a 120 s (`_SPEECH_WAIT_SECONDS` in `runtime/command_queue.py`).
- `run_python_file` fornisce input vuoto agli script per evitare EOFError su `input()`; test aggiunto.

