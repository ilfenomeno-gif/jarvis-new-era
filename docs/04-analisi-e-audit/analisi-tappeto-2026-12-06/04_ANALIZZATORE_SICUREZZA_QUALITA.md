# 04 — Analizzatore Sicurezza, Qualità, UI, Dipendenze, Osservabilità & Bus Factor (`analizzare`) — JARVIS VII (`2026-12-06`)

- **Data**: `2026-12-06`
- **Branch / HEAD**: `feat/goal-complete-audit-remediation` @ `6a8b05c` (`fix(audio,context): use real-time sounddevice callback playback, fix 50ms premature flush, add calendar backoff`)
- **Ruolo / Prospettiva**: Milestone **M2 — Analyzer (`analizzare`)** (`teamwork_implementer`)
- **Prompt `my-prompt-library` applicati**: `[1409]` `Vulnerability Auditor Agent Role`, `[1363]` `Repository Security & Architecture Audit Framework`, `[357]` `AI Agent Security Evaluation Checklist`, `[1411]` `Quality Engineering Agent Role`, `[1412]` `Test Analyzer Agent Role`, `[1403]` `UI Architect Agent Role`, `[1417]` `Dependency Manager Agent Role`, `[3140]` `Git Bus Factor and Knowledge Risk Analyzer`, `[2481]` `Observability taste`, `[3255]` `Structured Logging taste`
- **Metodo di verifica**: Audit diretto dei file di sicurezza, server HTTP/WS, sandbox, guardrail, test suite, configurazione dipendenze/UI, logging/diagnostica e storia Git (`6a8b05c`), integrato con la telemetria verificata in `00_TELEMETRIA_E_REA_2026-12-06.md` e `BASELINE_TELEMETRY.md`. Zero letture di `.env`, `config/secrets.json`, `memory/long_term.json`, token o payload DB.

---

## 1. Tabella Prompt `my-prompt-library` Applicati

| `CSV Row` | `act` | `for_devs` | `type` | Criteri & Metodologia Applicati a JARVIS VII |
|---:|---|---|---|---|
| `[1409]` | `Vulnerability Auditor Agent Role` | `TRUE` | `TEXT` | Attacker-mindset e defense-in-depth: tracciamento trust boundary, auth/session/WebSocket, crittografia (TLS, DPAPI, AES-GCM), SSRF, command/path injection (`SEC-*`). |
| `[1363]` | `Repository Security & Architecture Audit Framework` | `FALSE` | `STRUCTURED` | Audit multi-stack OWASP Top 10 (2021) + STRIDE + SOLID + Google SRE readiness. |
| `[357]` | `AI Agent Security Evaluation Checklist` | `FALSE` | `TEXT` | Sicurezza specifica per agenti AI: confinamento tool autonomi (`AgentOS`, `confirm`, `cua_driver`, `dev_agent`), privacy dati locali, prompt injection su contenuti esterni (`core/outcome.py`, `regole e vincoli.md`). |
| `[1411]` | `Quality Engineering Agent Role` | `TRUE` | `TEXT` | Strategia piramide dei test, CI/CD quality gates (`.github/workflows/quality-tests.yml`), eval harness (`tests/eval/harness_suite.yaml`), gap di copertura end-to-end. |
| `[1412]` | `Test Analyzer Agent Role` | `TRUE` | `TEXT` | Analisi risultati test (`2699/2720` pass, `1` failure order-dependent in `test_gemini_chat_ui.py`), densità mock (`183/243` file), flakiness e drift aspettative UI. |
| `[1403]` | `UI Architect Agent Role` | `FALSE` | `TEXT` | Coerenza UI, design token (`M58` vs `C`), consolidamento dei 5 stack UI sovrapposti, accessibilità/keyboard, separazione presentazione/stato. |
| `[1417]` | `Dependency Manager Agent Role` | `TRUE` | `TEXT` | Analisi `pyproject.toml`, `requirements*.txt`, `package.json`, `node_modules`, assenza lockfile riproducibili e toolchain sidecar mancanti (`rustc`, `.NET SDK`). |
| `[3140]` | `Git Bus Factor and Knowledge Risk Analyzer` | `FALSE` | `TEXT` | Analisi concentrazione conoscenza su storia Git (`git shortlog -sn` + distribuzione per sottosistema) e identità autore. |
| `[2481]` | `Observability taste` | `TRUE` | `TEXT` | OpenTelemetry, join trace/span ↔ log, metriche RED/USE, controllo cardinalità, SLO/error budget. |
| `[3255]` | `Structured Logging taste` | `TRUE` | `TEXT` | Schema JSON uniforme, timestamp UTC RFC 3339 con ms, `trace_id`/`span_id`/`request_id`, redazione PII/segreti (`core/logging_config.py`, `core/log_formatter.py`, `core/diagnostic_events.py`). |

---

## 2. Security & Guardrails Audit (`[1409]`, `[1363]`, `[357]`)

### 2.1 Controlli Difensivi Solidamente Implementati (`OBSERVED`)

| Controllo / Modulo (`file:line`) | Meccanismo Verificato (`OBSERVED`) |
|---|---|
| **Subprocess & Path Guardrails** (`core/guardrails.py:185-299`) | `install_subprocess_guards()` (`main.py:5627`) intercetta `subprocess.run`/`Popen`, vieta `shell=True` e stringhe non-lista, blocca metacaratteri shell e comandi distruttivi (`_BLOCKED_COMMAND`), distingue `_ALLOWED_USER_EXECUTABLES` da `_INTERNAL_EXECUTABLES` (solo via `trusted_internal_subprocess()` thread-local), e applica whitelist rigide su `git`/`gh`/`pytest` (`_validate_user_dev_args:90-109`) e container Docker (`_sandbox_docker_command:112-138`). `resolve_safe_path()` (`:250-299`) blocca NTFS ADS (`:`), `.git`, `.ssh`/`.aws`/`.gnupg`, `.env*`, `.key`/`.pem`/`.pfx`/`.p12`, `long_term.json`, `plugins/`, `config/`, `regole e vincoli/`. |
| **Terminal Policy Fail-Closed** (`core/terminal_guard.py:73-263`) | Carica `config/terminal_policy.yaml` con validazione rigorosa tipi/range; blocca control char (`[\x00-\x1f\x7f]`), operatori shell (`; && || | > < &`), eseguibili con path qualificato (`:210`), limitazioni puntuali su `ipconfig`/`ping` (`:219-237`), e richiede override esplicito per comandi non in allowlist. |
| **Plugin Sandbox & Windows Job Object** (`core/plugin_loader.py:196-205, 388`; `core/plugin_sandbox.py:50-279`) | `18/20` plugin girano isolati in sottoprocesso JSON IPC con env minima (`_ALLOWED_ENV_KEYS`, zero API key ereditate), reader limitati (`_MAX_LINE_BYTES = 1 MB`, `_MAX_STDERR_BYTES = 64 KB`), timeout `30s`, e Windows Job Object (`KILL_ON_JOB_CLOSE | ACTIVE_PROCESS=4 | JOB_MEMORY=512MB`). |
| **DPAPI SecretStore** (`core/secret_store.py:31-130`) | Cifratura per-utente via `CryptProtectData`/`CryptUnprotectData`, scrittura atomica (`mkstemp` + `os.fsync` + `os.replace`), nessun fallback plaintext su piattaforme non-Windows. |
| **Keyed Confirmation Anti-Forgery** (`core/confirm.py`, `core/action_loader.py:585-699`) | Il modello LLM non può forgiare `confirmed=true`: `ActionRegistry._request_hud_approval()` genera `action_hash` e `context_hash` con `_APPROVAL_SALT = os.urandom(32)` (`action_loader.py:97`), rifiuta parametri sensibili (`_has_sensitive_action_data:773`), e verifica che la finestra attiva non sia cambiata tra richiesta ed esecuzione (`:662`). |
| **AgentOS Mediation** (`core/agent_os.py:63-230`, `core/action_loader.py:497-502`) | Media ogni `ActionRegistry.run` contro `data/agent_os_policy.json` (`deny_tools`, `deny_actions`, `deny_param_patterns`, rate limit per minuto, grant temporanei `cua_pid` con TTL 900s). Policy read-only da tool `agent_os` (`actions/agent_os.py:3`). |
| **Dashboard AES-256-GCM + Rate-Limit + Security Headers** (`dashboard/server.py:90-142, 358-409, 620-632`) | Sostituito CBC con AES-256-GCM autenticato (`_decrypt`), PBKDF2-HMAC-SHA256 `200,000` iterazioni, throttle LRU per IP (`6` tentativi / `300s`, max `1024` IP), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, upload con `O_CREAT | O_EXCL` (`0o600`) e path traversal check. |
| **Loopback Auth & DNS-Rebinding Defense** (`core/hud_bridge.py:124-142`, `core/tool_server.py:105-116`, `actions/n8n_bridge.py:83-108`) | `HudBridge` e `tool_server` legano `127.0.0.1`, controllano header `Host` e usano `hmac.compare_digest` (`X-HUD-Token` / `X-JARVIS-TOKEN`); `n8n_bridge` impone `https://` (HTTP ammesso solo su loopback) e `follow_redirects=False` (`:151`), wrappando la risposta con `outcome.untrusted("n8n", ...)` (`:182`). |
| **Prompt Injection Wrapper** (`core/outcome.py:188-233`, `regole e vincoli.md:24`) | `outcome.untrusted(source, content)` incapsula dati esterni tra `<<<UNTRUSTED source=...>>>` e `<<<END UNTRUSTED>>>` neutralizzando eventuali tag di chiusura forgiati (`<<<END-UNTRUSTED-ESCAPED>>>`). |

### 2.2 Vulnerabilità & Gap di Sicurezza Rilevati (`SEC-01` .. `SEC-10`)

| ID | Sev | Stato | Target (`file:line`) | Evidenza & Meccanismo di Rischio (`OBSERVED` / `INFERRED`) | Azione / Verifica |
|---|---|---|---|---|---|
| `SEC-01` | `P1` | `OBSERVED` | `server/app.py:96-110, 159` | **Auth & Host-Check Bypass su ASGI module-level `app`**: `create_app()` applica `_auth_middleware` (verifica `Host` loopback + `x-jarvis-server-token`/`Bearer`) **solo `if api_token:`** (`:96`). Tuttavia a `:159`, `app = create_app()` viene istanziata senza `api_token` (`None`)! Qualsiasi esecuzione via `uvicorn server.app:app` espone `GET /status`, `POST /task`, `GET /task/{id}` **senza autenticazione** (solo `if __name__ == "__main__":` a `:165-166` imposta il token). | Rendere `api_token` obbligatorio (default da `JARVIS_SERVER_TOKEN` o `secrets.token_urlsafe(32)` direttamente dentro `create_app()`), così anche `server.app:app` applica auth fail-closed. |
| `SEC-02` | `P1` | `OBSERVED` | `actions/browser_control.py:51-60, 83-135` | **Assenza protezione SSRF su IP privati/metadata & Accesso a Profili Browser Reali**: `_validate_navigation_url()` (`:51-60`) consente qualsiasi `http://` o `https://` con hostname non vuoto — **non blocca `127.0.0.1`, `localhost`, `169.254.169.254`, `[::1]`, o subnet RFC1918** (`private_ip_check=False`), permettendo a un prompt injection su pagina web o tool call di sondare servizi locali (`:8765`, `:8767`, `:8768`, `:4173`, `:8000`, `:11434`). Inoltre `_real_profile_dir()` (`:83-135`) apre direttamente il profilo utente reale Chrome/Edge/Brave/Opera/Firefox, esponendo sessioni autenticate ai flussi automatizzati. | Aggiungere risoluzione DNS + controllo `ipaddress` (negando loopback/link-local/private di default, con opt-in esplicito) e separare/confermare l'uso di `real_profile=True` dietro `confirm.request_keyed` / policy dedicata. |
| `SEC-03` | `P1` | `OBSERVED` | `dashboard/server.py:459-495, 628, 770-823` | **Dashboard HTTP Cleartext Default + `'unsafe-inline'` + Pairing Key Ritornata in `/api/device-login`**: (a) Per default (`dashboard_https` assente/false) il server usa plain HTTP e disattiva l'AES-256-GCM client-side (`:475-478`); (b) CSP a `:628` consente `script-src 'self' 'unsafe-inline'` e `style-src 'self' 'unsafe-inline'`; (c) `/auto-login` (`:779-782`) inietta `tok`, `key` e `dev_tok` in script inline e li salva in `sessionStorage`/`localStorage`; (d) `/api/device-login` (`:822`) restituisce in risposta JSON `"key": session_key` insieme al nuovo token, allargando l'esposizione del segreto di pairing a qualsiasi XSS/estensione browser. Inoltre `dashboard/server.py:1137-1139` permette `allow_lan` con certificato self-signed non verificato dai browser mobile. | Spostare script inline in asset statico con hash/nonce CSP (`'unsafe-inline'` rimosso), limitare `dev_tok` o derivare chiavi di sessione per-device invece di riesporre `session_key` a `:822`. |
| `SEC-04` | `P1` | `OBSERVED` | `actions/cua_driver.py:153-165`, `core/action_loader.py:712-719` | **Broad Wildcard Grant `("cua_pid", 0)` in `AgentOS`**: in `actions/cua_driver.py:162`, dopo il lancio di *qualsiasi* app non-`explorer.exe`, `_grant_launched` chiama `kernel.grant("cua_pid", window["pid"])` **e anche `kernel.grant("cua_pid", 0)`** (TTL `900s`). In `core/action_loader.py:718-719`, `pid = params.get("pid") or 0` → **`_has_app_grant` ritorna `True` per qualsiasi `click`, `type_text`, `hotkey` senza `pid` esplicito per 15 minuti**, bypassando l'approvazione HUD su finestre potenzialmente arbitrarie (es. finestra in primo piano cambiata su browser/terminale)! Inoltre `cua_driver.py:212` usa `_ACTIVE["pid"]` globale mutabile. | Rimuovere il grant wildcard `("cua_pid", 0)` (`cua_driver.py:162`), richiedendo un `pid` reale verificato e vincolando il grant al singolo `pid` + `window_id` lanciato. |
| `SEC-05` | `P2` | `OBSERVED` | `actions/dev_agent.py:556-572, 687-713` | **Esecuzione Codice LLM & `pip install` su Host senza Sandbox Docker Obbligatoria**: se Docker (`jarvis-sandbox:latest`) non è disponibile e `confirmed=True`, `run_project_structured()` (`:558-571`) e `_try_auto_install()` (`:703-710`) eseguono codice generato dall'LLM e `pip install <pkg>` (derivato via regex dal traceback!) dentro `trusted_internal_subprocess()` direttamente sull'host con gli stessi privilegi dell'utente Windows. | Rendere l'esecuzione host opt-in esplicito con banner keyed separato da `confirm_install` e validare nomi pacchetti contro PyPI allowlist/typo-squat check. |
| `SEC-06` | `P2` | `OBSERVED` | `plugins/gev_plugin.py:29, 73-74` + `gods-eye-view-main/_gev-clone/dist` (`EV-M0-04`) | **Plugin `gev` Unsandboxed + `2` `sender_validation_observations` REA in GEV**: `plugins/gev_plugin.py:74` gira in-process (`"sandboxed": False`), avvia `.node/node.exe` (`91.38 MB`) su `:4173` più un server stdio MCP (`McpStdioClient`). L'analisi REA statica (`EV-M0-04`, `ev_4fb84cb5...`) ha rilevato **`2` `sender_validation_observations`** nei bundle JS di `_gev-clone/dist`. | Verificare live i listener `postMessage` / `MessageEvent.origin` in `_gev-clone/src` corrispondenti alle 2 osservazioni REA e confermare che `:4173` accetti solo loopback + origin locali. |
| `SEC-07` | `P2` | `OBSERVED` | `core/hud_bridge.py:134-138, 146-150`, `ui_components/hybrid_center.py:1334` | **Token HUD in Query Param (`?token=`) & Injection Template**: `HudBridge._stream_authorized()` (`:136-138`) accetta il token segreto anche in query string (`/events?token=...`) per `EventSource` (pratica che espone il token nei log URL locali/history se aperto in browser esterno via `window="browser"`). | Usare header/cookie `HttpOnly; SameSite=Strict` quando possibile oppure mantenere il binding `127.0.0.1` + rotazione token per sessione (già presente). |
| `SEC-08` | `P2` | `OBSERVED` | `core/action_loader.py:722-735` | **`_is_read_only_action_call` Marcato `True` per Tutto `agent_os` & Gap Granularità**: `agent_os` ha `risk_class: "write"` (`actions/agent_os.py:72`), ma `_is_read_only_action_call("agent_os", ...)` restituisce `True` per tutti i sotto-comandi, inclusi `task_begin`, `task_resume`, `task_finish` che scrivono su `data/agent_os.db`. | Limitare `agent_os` read-only a `{"status", "policy", "check", "task_status", "task_list"}`. |
| `SEC-09` | `P2` | `OBSERVED` | `core/outcome.py:211-229`, `actions/browser_control.py`, `regole e vincoli/regole e vincoli.md:3, 24, 54` | **Contraddizione Policy Obedienza vs Prompt Injection & Copertura Parziale `untrusted()`**: `core/outcome.py:211` avvisa che il wrapper `<<<UNTRUSTED>>>` è solo un hint per il modello (non una sandbox), mentre `regole e vincoli.md:3, 54` impone obbedienza assoluta e priorità all'ultimo messaggio senza un layer deterministico di blocco sui tool chiamati immediatamente dopo ingestione di testo untrusted (`browser_control` / `web_search`). | Verificare in `tests/eval/` scenari adversarial prompt-injection cross-tool (pagina web untrusted che chiede `terminal_run`/`cua_driver`) e chiarire gerarchia di precedenza in `regole e vincoli.md` / `core/prompt.txt`. |
| `SEC-10` | `P3` | `OBSERVED` | `core/logging_config.py:19`, `core/diagnostic_events.py:23`, `core/guardrails.py:26-35` | **Divergenza Pattern Redazione Segreti tra Moduli**: `core/guardrails.py:26-35` copre token provider/cloud (Google API key, OpenAI, GitHub PAT, JWT, AWS access key, Bearer) e carte Luhn; invece `core/logging_config.py:10-20` (`RedactSensitiveFilter`) e `core/diagnostic_events.py:18-26` usano pattern più ristretti (mancano i prefissi espliciti Google/AWS/GitHub/JWT se non preceduti da `token=`/`bearer `, affidandosi solo a `_LONG_BASE64` `>200` char o `_LONG_TOKEN` `>=48` char — quindi un token Google `39` char o AWS `20` char senza prefisso `key=` sfugge a `RedactSensitiveFilter` e `diagnostic_events._redact_text`!). | Unificare i pattern regex condivisi importandoli da un unico modulo (`core/redaction.py` o `core/guardrails._SECRET_PATTERNS`) in `logging_config.py`, `log_filters.py`, `diagnostic_events.py` e `diagnostic_agent.py`. |

---

## 3. Qualità Codice, Test Suite, UI 5-Stack & Dipendenze (`[1411]`, `[1412]`, `[1403]`, `[1417]`)

### 3.1 Test Suite & Qualità Statica (`OBSERVED` da `BASELINE_TELEMETRY.md` & Scan Live)

| Metrica | Valore Misurato (`2026-12-06`) | Osservazione & Finding (`QUAL-*`) |
|---|---:|---|
| File & LOC Test | `243` file `.py` / `56,930` LOC (`32.8%` del repo Python) | Buona massa critica, ma **`183 / 243` (`75.3%`)** usano `unittest.mock` / `MagicMock` / `monkeypatch` / `patch` (`QUAL-01`). |
| Risultato Non-Live Canonico | `2727` raccolti, `7` deselected, `2720` eseguiti: **`2699` passed, `1` failed, `20` skipped, `0` errors** (`2m25s`) | `QUAL-02`: unico failure `tests/test_gemini_chat_ui.py:288::test_memory_rows_use_dark_background_and_escape_stored_html` (`#010d14` atteso vs `#010e14` osservato in full run; **passa in isolamento `0.23s`** — state/style bleed order-dependent). |
| `tests/eval/harness_suite.yaml` | `3` casi triviali (`exact-match`, `contains-match`, `truthy-result`, `332 B`) | `QUAL-03`: la suite di evaluation LLM/harness contiene solo 3 smoke fixture sintetiche invece di casi di regressione su prompt injection, tool routing, `outcome` compliance e bilinguismo IT/EN. |
| Ruff Gate CI vs Full Audit | CI Gate (`F821,B023,B008,B904,SIM115,RUF006,S108,S602`): **`0` errori**<br>Full Audit (`E,F,I,UP,B,SIM,RUF006,S108,S602`): **`831` errori** | `QUAL-04`: `223` `I001`, `160` `F401`, `114` `E701`, `65` `SIM105`, `44` `UP045`, `42` `UP035`, `36` `E402`, `17` `E702`, `17` `SIM112`, `16` `UP017`, `11` `F541`, `10` `E741`, `10` `F841`, `10` `B905`, `56` altri (`536` auto-fixable). |
| `silent_except_pass` (`00_TELEMETRIA_E_REA`) | **`181` occorrenze** su `80` file prod (`127` = `except Exception: pass`) | `QUAL-05`: concentra fallimenti silenziosi in `ui.py` (`14`), `dashboard/server.py` (`13`), `actions/game_updater.py` (`11`), `actions/browser_control.py` (`10`). |
| Type Checking (`mypy`) | Configurato in `pyproject.toml:126-140` (`packages = [...]`), **assente dalla CI** (`.github/workflows/quality-tests.yml`) | `QUAL-06`: `mypy` è dichiarato nei `dev` extras ma nessun job CI lo esegue. |

### 3.2 UI Architecture: Sprawl su 5 Stack & Drift Token (`[1403]`)

JARVIS VII attualmente mantiene **5 superfici/stack UI distinti** nello stesso repository:

| Stack / Tecnologia | File / Asset Principali (`OBSERVED`) | Ruolo Attuale | Stato & Rischi (`QUAL-07`) |
|---|---|---|---|
| **1. PyQt6 Nativo (`QWidget` / `QPainter`)** | `ui.py` (`5,375` LOC, palette `C`), `ui_components/mark58_deck.py` (`1,209` LOC, palette `M58`), `ui_components/native_hud.py` (`2,325` LOC), `ui_components/lab_ide.py` (`1,659` LOC) | Interfaccia desktop principale, Mark-LVIII Deck, Whiteboard, Lab IDE. | Due design token paralleli (`C` in `ui.py` vs `M58` in `mark58_deck.py` + `theme.py`), testo hardcoded `"ENGINE · GEMINI LIVE"` in `Mark58DockBar.paintEvent` (`mark58_deck.py:1193`), drift QSS `#010d14` vs `#010e14` (`test_gemini_chat_ui.py:288`). |
| **2. HTML/Canvas/Three.js in `QWebEngineView` (`HudBridge`)** | `core/jarvis_hud.html` (`129.4 KB`, `752` LOC, `WebGL`, Three.js, SSE `/events`), `ui_components/hybrid_center.py` (`1,233` LOC HTML/JS inline in Python!) | Centro HUD ibrido / browser HUD su `:8765`. | Duplica i widget/gauge già disegnati in `NativeJarvisHud` e `Mark58DeckCanvas`, mantiene HTML/JS massivo dentro stringhe Python (`hybrid_center.py:33-1266`). |
| **3. Viewer 3D Standalone (`esbuild` + `Three.js` + `Rapier3D` + `Draco WASM`)** | `assets/viewer3d/src/viewer.js` (`44.0 KB`), `viewer.bundle.js` (`2.94 MB`), `draco_decoder.wasm` (`192.4 KB`), `core/viewer3d.py` | Viewport CAD/3D per modelli `.glb`. | Build sincronizzato (`EV-M0-02`), ma contratto rotto su `screenshot` (`core/viewer3d.py` & `ui.py:4839` vs `viewer.js` mancante). |
| **4. God's Eye View (`Vite 6` + `Cesium 1.124` + `.wasm`)** | `gods-eye-view-main/_gev-clone/` (`dist/` + `.node/node.exe` `91.38 MB` + `4` `.wasm`), `plugins/gev_plugin.py` su `:4173` | Globo 3D / tracce voli, satelliti, contesto geo-storico. | Build coerente (`EV-M0-04`), ma `package.json:18` richiede `Node >= 24.14.0` mentre host ha `v24.13.1`; usa copia `draco_decoder.wasm` (`285.9 KB`) distinta da `viewer3d`. |
| **5. `jarvis-hud-react` (React `19.3.1` + Vite)** | `jarvis-hud-react/dist/` (`293.7 KB`) + `node_modules/` (`106.5 MB`), zero `src/` | **Prototipo legacy dismesso** (`EV-M0-01`). | **Dead stack (`0` riferimenti in produzione)** — candidato a rimozione immediata (`OPT-07`). |

### 3.3 Dipendenze, Lockfile & Toolchain (`[1417]`)

- **Drift tra `pyproject.toml` (`49` dependencies) e `requirements.txt` (`48` entries) (`QUAL-08`, `OBSERVED`)**:
  - `requirements.txt` ha `48` dipendenze di runtime tutte **unpinned** (solo minimi o nessun bound per `google-genai`, `requests`, `httpx`, `playwright`, `fastapi`, `cryptography`, `openai`, `pydantic`, `sounddevice`, `opencv-python`), ad eccezione di `PyQt6==6.11.0`, `PyQt6-WebEngine==6.11.0`, `public-apis-mcp==0.1.0` e pochi range.
  - **Manca un lockfile Python** (`requirements.lock` / `uv.lock` / `poetry.lock` con hash), rendendo le installazioni non deterministiche; inoltre in `quality-tests.yml:32` la CI installa da `requirements.txt` mentre `pyproject.toml` definisce `[project.optional-dependencies].dev` — due fonti di verità separate da mantenere allineate.
  - **Conflitti potenziali / vincoli fragili documentati (`OBSERVED`)**: `requirements-3d.txt` fissa `transformers>=4.40,<5` e `huggingface-hub>=0.23,<1` avvisando che la `5.x` rompe TripoSR e che il `requirements.txt` di SF3D *"romperebbe il venv"*; `BASELINE_TELEMETRY.md:93-102` documenta `48` `DeprecationWarning` da `skimage` su `NumPy 2.5` (`ar.shape = shape`).
  - **Ecosystem Node / Sidecar (`OBSERVED`)**: `assets/viewer3d/` e `gods-eye-view-main/_gev-clone/` hanno `package.json` + `node_modules/` locali, mentre `sidecars/rust` e `sidecars/dotnet` non sono compilabili nell'ambiente attuale per assenza di `rustc` e `.NET 8 SDK` (`BASELINE_TELEMETRY.md:54-55`, `EV-M0-06`).
  - **Security Audit CI (`quality-tests.yml:33-34, 42-43`)**: positivo che la CI esegua `pip-audit -r requirements.txt` e `npm audit --audit-level=high` su `_gev-clone`, ma `assets/viewer3d` e `jarvis-hud-react` restano fuori da `npm audit`.

---

## 4. Osservabilità, Structured Logging & Bus Factor (`[2481]`, `[3255]`, `[3140]`)

### 4.1 Structured Logging & OpenTelemetry (`[2481]`, `[3255]`)

| Aspetto (`Observability` / `Structured Logging`) | Stato Osservato nel Codice (`OBSERVED`) | Gap Rispetto ai Criteri `[2481]` / `[3255]` (`QUAL-09`, `QUAL-10`) |
|---|---|---|
| **Format & Sink JSONL** (`core/logging_config.py:127-169`, `core/log_formatter.py:39-62`) | `setup_diagnostic_logging()` scrive `console` (`stderr`), `jarvis.log`, `jarvis.diagnostics.log`, `jarvis.session.jsonl` (`50 MB x 3`) e `jarvis.external.log`. `JSONFormatter` usa `datetime.fromtimestamp(record.created, UTC).isoformat()`, `severity`, `component`, `message`, `context`, `pid`, `thread`, `session_id`. | `[3255]` raccomanda stdout/stderr senza duplicazione multi-file ad alto I/O e un solo livello runtime dinamico; inoltre `core/logging_config.py` usa ancora `print()` in vari moduli (`ui.py`, `dashboard/server.py`, `main.py` quando `JARVIS_LOG_LEGACY=1`). |
| **OpenTelemetry & Trace Join** (`pyproject.toml:55,76`, `core/telemetry.py:1-10`) | `opentelemetry-api` è nelle dipendenze core (`opentelemetry-sdk` solo in `[dev]`), e `core/telemetry.py` fornisce `record_span_error()`. Usato in `core/llm_engine.py`, `providers/engine_pipeline.py`, `core/harness/*`, `kernel/events.py`. | **`QUAL-09`**: `JSONFormatter` (`core/log_formatter.py:48-59`) e `emit_event` (`core/diagnostic_events.py:85-94`) **non estraggono `trace_id`/`span_id` dal context OpenTelemetry attivo**, usando solo `session_id` globale e un `correlation_id` opzionale; inoltre senza `opentelemetry-sdk` a runtime (è in `dev`!) gli span restano No-Op in produzione se non installati i dev extras. |
| **Redazione & Privacy** (`core/logging_config.py:23-54`, `core/diagnostic_events.py:18-60`) | Esistono `RedactSensitiveFilter`, `SensitiveDataFilter` (`core/log_filters.py`), `_sanitize()` in `diagnostic_agent.py` e `_safe_value()` in `diagnostic_events.py`. | **`SEC-10`**: 3 implementazioni regex separate e non identiche (`logging_config.py`, `diagnostic_events.py`, `guardrails.py`), con rischio di drift su nuovi pattern di token. |
| **Monitoraggio Processi & Metriche** (`core/diagnostic_agent.py:840-1019`, `memory/brain_metrics.json`) | `diagnostic_agent.py` campiona RSS, CPU per core, handle/GDI/USER objects, disco, network DNS/TCP/TLS/ping, UI freeze (`_window_state`) e rileva euristica `memory_leak_sospetto` / `handle_leak`. | **Punto di forza**, ma `diagnostics.py --non-destructive` ha segnalato `[SKIP] SQLite Health` perché cerca DB nei path legacy e manca i reali DB attivi (`%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`, `data/agent_os.db`, `n8n-data`), e mancano metriche RED (`rate, errors, duration` per tool/provider) esportate in Prometheus/OTLP. |

### 4.2 Git Bus Factor & Knowledge Risk (`[3140]`)

Analisi eseguita direttamente su tutta la storia Git locale (`git shortlog -sn --all` + per-subsystem `git log`):

| Autore (`git shortlog -sn --all`) | Commit | Quota | Email / Nota Identità (`OBSERVED`) |
|---|---:|---:|---|
| `Developer` | `798` | **`98.0%`** | `dev@example.com` (identità generica anonima usata su quasi tutta la storia) |
| `JARVIS VII` | `13` | `1.6%` | `jarvis-vii@local` (commit locali recenti su `main.py`, `ui.py`, `core/`, `actions/`, `tests/`) |
| `ilfenomeno` | `2` | `0.2%` | `sebastian.barilla87@gmail.com` |
| `hyu02933-gif` | `1` | `0.1%` | — |
| **Totale** | **`814`** | **`100%`** | **Bus Factor / Truck Factor effettivo = `1`** (`QUAL-11`, `OBSERVED`) |

**Concentrazione per Sottosistema (`OBSERVED`)**:
- `ui_components/` (`34/34` commit = `100%` `Developer`), `runtime/` (`15/15` = `100%` `Developer`), `server/` (`5/5` = `100%`), `benchmarks/` (`3/3` = `100%`), `kernel/` (`2/2` = `100%`), `orchestrator/` (`2/2` = `100%`), `adapters/` (`1/1` = `100%`).
- `core/` (`57` `Developer`, `11` `JARVIS VII`), `main.py` (`26` `Developer`, `6` `JARVIS VII`), `ui.py` (`31` `Developer`, `6` `JARVIS VII`), `actions/` (`32` `Developer`, `4` `JARVIS VII`), `tests/` (`82` `Developer`, `12` `JARVIS VII`).
- **Impatto (`INFERRED`)**: con **bus factor = `1`** effettivo (e `98%` di commit sotto identità placeholder `dev@example.com`), l'intero sistema — in particolare i monoliti `main.py` (`5,774` LOC), `ui.py` (`5,375` LOC) e `runtime/audio_io.py` — dipende da un singolo maintainer/postazione, senza code ownership distribuito né audit trail affidabile degli autori reali.

---

## 5. Riepilogo Prioritizzato Security & Quality (`SEC-*` / `QUAL-*`)

| ID | Sev | Stato | Sintesi Finding | Target Primario |
|---|---|---|---|---|
| `SEC-01` | `P1` | `OBSERVED` | `server.app:app` istanziato senza `api_token` (auth & host-check disattivati) | `server/app.py:96, 159` |
| `SEC-02` | `P1` | `OBSERVED` | Assenza blocco IP privati/loopback/metadata (SSRF) + uso profili browser reali | `actions/browser_control.py:51-60, 83-135` |
| `SEC-03` | `P1` | `OBSERVED` | Dashboard HTTP cleartext default, `'unsafe-inline'` CSP, `session_key` esposto in `/api/device-login` | `dashboard/server.py:459-495, 628, 770-823` |
| `SEC-04` | `P1` | `OBSERVED` | Grant wildcard `("cua_pid", 0)` consente click/type senza approvazione per 15m | `actions/cua_driver.py:162`, `core/action_loader.py:718-719` |
| `SEC-05` | `P2` | `OBSERVED` | Esecuzione codice LLM & `pip install` su host se Docker assente | `actions/dev_agent.py:556-572, 687-713` |
| `SEC-06` | `P2` | `OBSERVED` | Plugin `gev` unsandboxed + `2` `sender_validation_observations` REA in `_gev-clone/dist` | `plugins/gev_plugin.py:74`, `EV-M0-04` |
| `SEC-07` | `P2` | `OBSERVED` | Token HUD passato anche in query string `/events?token=...` | `core/hud_bridge.py:134-138` |
| `SEC-08` | `P2` | `OBSERVED` | `_is_read_only_action_call` ritorna `True` per tutte le azioni `agent_os` incluse mutazioni | `core/action_loader.py:724-725` |
| `SEC-09` | `P2` | `OBSERVED` | Conflitto policy obbedienza vs prompt injection cross-tool & test eval minimi (`3` casi) | `regole e vincoli.md:3,54`, `core/outcome.py:211`, `tests/eval/harness_suite.yaml` |
| `SEC-10` | `P3` | `OBSERVED` | Regex redazione segreti non allineate (prefissi Google/AWS/GitHub/JWT assenti in `logging_config.py`/`diagnostic_events.py`) | `core/logging_config.py:10-20`, `core/diagnostic_events.py:18-26` |
| `QUAL-01` | `P2` | `OBSERVED` | `75.3%` test (`183/243`) usa mock/monkeypatch; serve maggiore copertura di integrazione reale | `tests/` |
| `QUAL-02` | `P1` | `OBSERVED` | `1` failure order-dependent in suite completa (`#010d14` vs `#010e14`, passa isolato) | `tests/test_gemini_chat_ui.py:288` |
| `QUAL-03` | `P2` | `OBSERVED` | `tests/eval/harness_suite.yaml` copre solo 3 casi triviali (`332 B`) | `tests/eval/harness_suite.yaml` |
| `QUAL-04` | `P2` | `OBSERVED` | `831` errori Ruff fuori gate CI (`536` auto-fixable, `160` `F401`) | Repository `.py` |
| `QUAL-05` | `P1` | `OBSERVED` | `181` `silent_except_pass` su `80` file prod (`127` `except Exception: pass`) | `ui.py`, `dashboard/server.py`, `actions/*` |
| `QUAL-06` | `P2` | `OBSERVED` | `mypy` configurato in `pyproject.toml` ma non eseguito in CI | `.github/workflows/quality-tests.yml` |
| `QUAL-07` | `P1` | `OBSERVED` | 5 stack UI sovrapposti (`PyQt6`, `jarvis_hud.html`, `viewer3d`, `GEV`, orfano `jarvis-hud-react`) | `ui.py`, `ui_components/`, `jarvis-hud-react/` |
| `QUAL-08` | `P2` | `OBSERVED` | `requirements.txt` unpinned senza lockfile; `assets/viewer3d` escluso da `npm audit` | `requirements.txt`, `pyproject.toml`, `quality-tests.yml` |
| `QUAL-09` | `P2` | `OBSERVED` | `opentelemetry-sdk` solo in `[dev]` + `trace_id`/`span_id` non propagati in `JSONFormatter` | `pyproject.toml:76`, `core/log_formatter.py:48-59` |
| `QUAL-10` | `P2` | `OBSERVED` | `diagnostics.py` salta SQLite reali (`%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`, `agent_os.db`, `n8n`) | `diagnostics.py`, `00_TELEMETRIA_E_REA` §2.1 |
| `QUAL-11` | `P1` | `OBSERVED` | **Bus Factor = `1`** (`98.0%` commit sotto identità generica `dev@example.com`) | Storia Git (`814` commit) |

---

## 6. Tabella `DA VALIDARE LIVE` / `UNKNOWN`

| ID | Elemento `UNKNOWN` / Da Verificare | Causa Limite Offline | Procedura di Validazione Live |
|---|---|---|---|
| `UNK-SEC-01` | Esposizione effettiva porte locali e `postMessage` origin check di GEV su `:4173` (`2` `sender_validation_observations` REA in `EV-M0-04`). | GEV non avviato in analisi statica; bundle minificato Cesium/Vite. | Avviare `plugins/gev_plugin.py`, ispezionare i listener `window.addEventListener("message", ...)` in `gods-eye-view-main/_gev-clone/src/` e verificare binding `127.0.0.1:4173`. |
| `UNK-SEC-02` | Vulnerabilità CVE reali nei pacchetti installati in `.venv` (`2.47 GB`), `assets/viewer3d/node_modules`, e `_gev-clone/node_modules`. | Audit offline senza esecuzione `pip-audit` / `npm audit` verso registry remoti. | Eseguire `.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt` e `npm audit` in `_gev-clone/` e `assets/viewer3d/`. |
| `UNK-SEC-03` | Efficacia pratica di `cua-driver.exe` e `AgentOS` policy su sessione desktop reale (conferme HUD vs grant `cua_pid=0`). | `cua-driver.exe` non invocato live; `data/agent_os.db` vuoto su disco (`EV-M0-05`). | Test controllato in sessione locale verificando che `cua_driver(click)` senza `pid` dopo lancio app venga bloccato dal fix `SEC-04`. |
| `UNK-QUAL-01` | Causa esatta dello state/style bleed in `tests/test_gemini_chat_ui.py:288` durante l'esecuzione completa (`#010d14` vs `#010e14`). | Passa isolato (`0.23s`), fallisce solo in ordine completo (`2720` test). | Eseguire `pytest --bisect` / `pytest-randomly` o confronto `QApplication` stylesheet prima/dopo `test_gemini_chat_ui.py`. |
| `UNK-QUAL-02` | Stato compilazione, sicurezza memoria e conformità JSON-RPC v1 dei sidecar `sidecars/rust` e `sidecars/dotnet`. | `rustc` e `.NET 8 SDK` assenti (`0` binari compilati, `EV-M0-06`). | Installare toolchain, compilare sidecar, eseguire `sidecars/smoke.py` e test `@requires_sidecar_binary`. |
| `UNK-QUAL-03` | Errori di tipo reali rilevati da `mypy` sui `9` package dichiarati in `pyproject.toml:130-140`. | `mypy` non eseguito nella baseline M0 né in CI (`quality-tests.yml`). | Eseguire `.\.venv\Scripts\python.exe -m mypy` dalla root repository e censire il backlog errori di tipo. |
