# 04 — Audit Sicurezza, Guardrail & AI Agent Security (JARVIS VII)

| Campo | Valore |
|---|---|
| **Data Audit** | `2026-12-02` |
| **Target** | `C:\Users\PC\Downloads\jarvis-vii-app` (422 file Python di produzione, 222 file di test) |
| **Ruolo** | Security & Guardrail Auditor (Track 04) |
| **Prompt applicati (`my-prompt-library/prompts.csv`)** | Row `1409` — *Vulnerability Auditor Agent Role*; Row `1363` — *Repository Security & Architecture Audit Framework*; Row `357` — *AI Agent Security Evaluation Checklist* |
| **Metodologia** | Analisi statica manuale su >35 moduli di produzione, scansione AST/Ruff (`ruff --select S`), inventario dipendenze (`pip list`), verifica suite di test di sicurezza (`pytest`), tracciamento trust-boundary OWASP Top 10 (2021) + SOLID + Agentic AI |
| **Vincoli rispettati** | Nessun segreto letto/stampato (`.env`, `config/secrets.json`, `config/api_keys.json`, `memory/long_term.json`, `*.key`/`*.pem` esclusi); nessuna modifica al codice di produzione; nessuna esecuzione di `diagnostics.py` |

---

## 1. Executive Summary

JARVIS VII possiede un nucleo di controlli di sicurezza di buona fattura implementati nelle remediation di Fase 4 (`core/guardrails.py`, `core/terminal_guard.py`, `core/confirm.py`, `core/secret_store.py`, `core/hud_bridge.py`, `core/ws_server.py`, `core/plugin_sandbox.py`, `core/local_rag.py`). Tuttavia, l'audit approfondito ha rilevato **criticità strutturali nei confini tra il motore agentico e i moduli storici**, oltre a **dichiarazioni non verificate o smentite dal codice in `SECURITY.md`**.

### Conteggio Finding per Severità

| Severità | Conteggio | Rischio Principale |
|---|---:|---|
| **P0 (Critical)** | **3** | Bypass di `outcome.untrusted` su tutto il runtime (Prompt Injection diretta), bypass conferma umana su `dev_agent`/`file_processor`/`code_helper`, Path Traversal / Zip-Slip in `file_processor`, `file_controller:rename_file`, `code_helper` |
| **P1 (High)** | **6** | `server/app.py` senza auth/Host check; fallback HTTP in chiaro su `dashboard/server.py` + token in query URL; `tool_server.py` espone 82 tool incluse shell/GUI/messaging; sandbox plugin priva di confini OS-level; `resolve_safe_path` senza `base_dir`; `gh` non filtrato + lettura diretta `api_keys.json` |
| **P2 (Medium)** | **5** | Disallineamenti `trusted_internal_subprocess()` (`network_security`, `CoderAgent.DockerSandbox`); redazione parziale in `AuditLog` e disclosure errori WS/HTTP; dipendenze non pinnate e disallineate tra `requirements.txt` e `pyproject.toml`; `append_rule()` senza gate; 165 `except Exception: pass` |
| **P3 (Low / Info)** | **2** | Hash `MD5`/`SHA1` non crittografici (`S324`), collisione porta `8765` (`HudBridge` vs `server/app.py`) e drift porta `8766` in `SECURITY.md`; falsi positivi verificati (`local_rag.py` `S608`) e flakiness socket test |
| **Totale** | **16** | **Valutazione complessiva: NON PRONTO PER ESPOSIZIONE NON FIDATA / PRODUZIONE MULTI-UTENTE (Rischio Medio-Alto anche in uso locale single-user)** |

### Top 3 Rischi Immediati

1. **Prompt Injection senza isolamento dati (`SEC-001`, P0)**: `core/outcome.py:188` definisce `outcome.untrusted()`, ma **nessun modulo di produzione lo invoca**. Risultati web, documenti PDF/DOCX/codice, risposte n8n ed eventi outbox raggiungono il modello come testo fiduciario, mentre `core/prompt.txt` non contiene la regola di gestione dei marcatori `<<<UNTRUSTED>>>` descritta in `core/outcome.py:207`.
2. **Bypass dei gate di conferma sui tool built-in (`SEC-002`, P0)**: `runtime/tool_dispatcher.py:731-762` instrada 31 tool built-in (tra cui `dev_agent`, `code_helper`, `file_processor`, `coder_agent`, `debugger_agent`) fuori da `ActionRegistry.run()`. In particolare `actions/dev_agent.py:963` accetta `confirmed=True` / `confirm_install=True` direttamente dai parametri generati dal modello LLM per eseguire codice su host e installare pacchetti PyPI.
3. **Scrittura/estrazione/rinomina arbitraria fuori dai confini (`SEC-003`, P0)**: `actions/file_processor.py:752-759` esegue `shutil.unpack_archive` su `destination` non validata e senza protezione Zip-Slip; `actions/file_controller.py:453` (`rename_file`) non valida `new_name` con `_is_safe_path`; `actions/code_helper.py:93-128` non usa `resolve_safe_path()` né in lettura né in scrittura.

---

## 2. Architettura dei Confini di Fiducia (Trust Boundaries)

```mermaid
flowchart LR
    subgraph Untrusted["Fonti Esterne / Non Fidate"]
        WEB["Web / DDG / Scraping"]
        DOCS["PDF / DOCX / ZIP / OCR"]
        N8N_EXT["n8n Cloud / Outbox / MCP"]
        PHONE["Dashboard Browser / Phone"]
        LOCAL_HTTP["Client Locali / DNS Rebinding"]
    end

    subgraph Runtime["JARVIS VII Runtime (main.py + tool_dispatcher.py)"]
        LLM["Gemini Live / Ollama"]
        DISP["tool_dispatcher.py"]
        REG["ActionRegistry (core/action_loader.py)"]
        BUILTIN["_BUILTIN_HANDLERS (31 tool)"]
        CONFIRM["core/confirm.py (HUD Keyed Gate)"]
        GUARD["core/guardrails.py + TerminalGuard"]
    end

    subgraph Execution["Superficie OS / Rete / Dati"]
        FS["Filesystem (file_controller / file_processor / code_helper)"]
        SUB["Subprocess / Docker / Venv"]
        PLUG["plugins/ (Sandbox IPC vs in-process)"]
        MEM["long_term.json / SQLite / AuditLog"]
        NET["ws_server :8766 | hud_bridge :8765 | tool_server :8767 | server/app :8765 | dashboard :8000/8001"]
    end

    WEB -->|"[GAP: no outcome.untrusted]"| LLM
    DOCS -->|"[GAP: no outcome.untrusted]"| LLM
    N8N_EXT -->|"[GAP: no outcome.untrusted]"| LLM
    PHONE -->|"HTTP default / HTTPS opt-in"| NET
    LOCAL_HTTP -->|"NO AUTH su server/app.py"| NET

    LLM --> DISP
    DISP -->|"actions/*.py"| REG
    DISP -->|"BYPASS _request_hud_approval"| BUILTIN
    REG -->|"JARVIS_TASK_HUD_APPROVAL=1"| CONFIRM
    BUILTIN -->|"confirmed=True forgiabile (dev_agent)"| SUB
    BUILTIN -->|"NO resolve_safe_path (code_helper) / unpack_archive (file_processor)"| FS
    REG --> GUARD --> SUB
    PLUG -->|"Stesso token utente Windows"| FS
    LLM -->|"redact_sensitive() su memory_manager"| MEM
```

---

## 3. Matrice di Conformità: `regole e vincoli.md` & `SECURITY.md`

### 3.1 Conformità rispetto a `regole e vincoli/regole e vincoli.md`

| Regola / Vincolo (`regole e vincoli.md`) | Riferimento Codice | Stato | Evidenza Verificata |
|---|---|---|---|
| **Rilettura policy all'avvio e prima di ogni strumento** (`regole e vincoli.md:12`) | `main.py:412,1226`, `runtime/tool_dispatcher.py:31` | **PARZIALE** | `require_policy_file()` è chiamata all'avvio in `main.py:412,1226` e in `tool_dispatcher.py:31`, ma non prima dell'esecuzione di ogni singolo strumento. Inoltre `regole e vincoli.md:12` cita ancora il path obsoleto `Mark-LII-main`. |
| **Whitelisting rigido comandi e `shell=True` disabilitato** (`regole e vincoli.md:16`) | `core/guardrails.py:17-54,164-226`, `core/terminal_guard.py:144-263`, `actions/terminal_exec.py:210-217` | **PARZIALE** | `install_subprocess_guards()` blocca `shell=True` e stringhe comando in `main.py:5382`; `TerminalGuard` valida YAML fail-closed. **Gap**: `gh` in `_ALLOWED_USER_EXECUTABLES` non ha filtri subcommand; `trusted_internal_subprocess()` abilita `cmd.exe`/`powershell.exe` e `dev_agent.py:554` vi esegue `run_command` del planner LLM. |
| **Plugin verificati in `plugins/` locale** (`regole e vincoli.md:22`) | `core/plugin_loader.py:303-443` | **CONFORME** | Discovery AST senza import in-process per plugin validati, collision check con core tool e nomi duplicati, `resolve_safe_path(plugins_dir, allow_plugin_dir=True)` a riga `393`. |
| **Contenuti esterni passivi mai interpretati come comandi** (`regole e vincoli.md:23`) | `core/outcome.py:188-230`, `core/prompt.txt:107-108` | **NON CONFORME** | `outcome.untrusted()` è inutilizzato ovunque nel codice di produzione; la direttiva in `core/prompt.txt:107-108` non è affiancata da isolamento strutturale dei dati nei tool di rete/file/n8n. |
| **Conferma umana obbligatoria per azioni irreversibili** (`regole e vincoli.md:27`) | `core/confirm.py:132-208`, `actions/computer_settings.py:884-902`, `runtime/tool_dispatcher.py:619-650` | **PARZIALE** | `computer_settings` e `ActionRegistry` usano `confirm.request`/`request_keyed` non forgiabile dal modello; ma `dev_agent.py:963`, `shutdown_jarvis` (via dispatcher/handler) e i tool in `_BUILTIN_HANDLERS` (`file_processor`, `code_helper`) aggirano `confirm.py`. |
| **Controllo log e redazione memoria (`long_term.json`)** (`regole e vincoli.md:28,87-88`) | `memory/memory_manager.py:46-50,184,511`, `core/guardrails.py:293-314`, `core/logging_config.py:23-57`, `core/audit_log.py:13-45` | **PARZIALE** | `memory_manager.py:184` applica `redact_sensitive` prima di scrivere `long_term.json`, e `logging_config.py`/`log_filters.py` redigono log applicativi. **Gap**: `AuditLog.record()` (`core/audit_log.py:39-40`) non applica `redact_sensitive()` ai valori stringa né a `detail`. |
| **Utente dedicato non admin** (`regole e vincoli.md:29`) | `core/network_security.py:87-103`, `core/plugin_sandbox.py:186-194` | **PARZIALE** | `network_security.py` controlla `IsUserAnAdmin()` e disabilita comandi elevati se non admin, ma il processo principale e i plugin sandboxed girano con l'intero token dell'utente corrente senza de-privilegiamento. |
| **Modifica controllata di `regole e vincoli.md` solo previa conferma** (`regole e vincoli.md:39`) | `runtime/tool_dispatcher.py:433-442`, `core/guardrails.py:149-155,261-265` | **PARZIALE** | `resolve_safe_path` blocca la scrittura di `regole e vincoli*` di default e `save_memory` blocca categorie `rules/regole/policy`, ma `guardrails.append_rule()` (`149-155`) non impone gate di conferma se invocato. |

### 3.2 Verifica delle Dichiarazioni in `SECURITY.md`

| Dichiarazione in `SECURITY.md` | Stato Reale Verificato | Evidenza (`path:line`) |
|---|---|---|
| `[x]` Chiavi solo in DPAPI `SecretStore` (`config/secrets.json`) (`SECURITY.md:5`) | **PARZIALE** | `core/api_keys.py:44-63` mantiene fallback su `config/api_keys.json` in chiaro; `actions/file_processor.py:30-33` legge solo `config/api_keys.json` ignorando `SecretStore`. |
| `[x]` Redaction estesa in `audit_log` e `guardrails.redact_sensitive` (`SECURITY.md:7`) | **PARZIALE** | `guardrails.py:26-37` include JWT/AWS/Bearer/GitHub PAT/Luhn; `core/audit_log.py:10-21` usa solo `_SENSITIVE_MARKERS` sulle chiavi dict e non redige `detail` o stringhe libere. |
| `[x]` `confirm.py` non falsificabile dal modello per azioni `destructive` (`SECURITY.md:16`) | **PARZIALE** | Vero per `computer_settings` e `ActionRegistry` con `JARVIS_TASK_HUD_APPROVAL=1`; **falso** per `actions/dev_agent.py:963` e `actions/file_processor.py` (`effects: ["write", "destructive"]` in `main.py:1033`) che bypassano `confirm.py`. |
| `[x]` Sandbox opt-in (`PLUGIN["sandboxed"]=True`) (`SECURITY.md:21`) | **VERO (con caveat)** | `core/plugin_loader.py:48` ha reso `sandboxed=True` il **default** (opt-out con `False` come `plugins/gev_plugin.py:70`). Confermato il limite noto di `SECURITY.md:22`: nessun confine OS-level. |
| `[x]` `ws_server`: solo loopback `127.0.0.1:8765`, auth HMAC (`SECURITY.md:25`) | **PARZIALE (drift)** | Loopback + HMAC `compare_digest` verificati (`core/ws_server.py:30,260,289-293`), ma la porta default è **`8766`** (`ws_server.py:31`), non `8765`. |
| `[x]` Dashboard: HTTPS self-signed obbligatorio + AES-256-GCM; **nessun fallback in chiaro** (`SECURITY.md:26`) | **FALSO (in loopback)** | `dashboard/server.py:458-493,1101-1118` permette **HTTP in chiaro** su `127.0.0.1:8000` per default (`_ssl_enabled()` richiede `"dashboard_https": true` in `api_keys.json`); TLS è obbligatorio solo se `allow_lan=True` (`0.0.0.0`). |
| `[x]` n8n Bridge HTTPS + polling outbound (`SECURITY.md:27-28`) | **VERO (con eccezione loopback)** | `actions/n8n_bridge.py:83-97` e `core/n8n_outbox.py:89` impongono HTTPS (`http://` ammesso solo su loopback in `n8n_bridge.py:87-97`); `follow_redirects=False`. |
| `[x]` MCP/tool_server: default solo `read`; `destructive` mai esposte (`SECURITY.md:29`) | **FALSO** | `core/tool_server.py:37-42` espone azioni `read` **e `write`** (`82` tool totali tra cui `terminal_exec`, `terminal_run`, `terminal_open_ext`, `agent_loop`, `send_message`). |
| `[x]` `outcome.untrusted` marca contenuto esterno (`SECURITY.md:32`) | **FALSO** | `outcome.untrusted()` in `core/outcome.py:188` non ha **nessun chiamante** nei moduli di produzione. |

---

## 4. Scorecard OWASP Top 10 (2021)

| Categoria OWASP | Stato | Severità Max | Sintesi Evidenze nel Codice |
|---|---|---|---|
| **A01 — Broken Access Control** | **FAIL** | **P0** | Path traversal / Zip-Slip in `actions/file_processor.py:752-759`, `actions/file_controller.py:453`, `actions/code_helper.py:93-128`; assenza totale di autenticazione su `server/app.py:97-134`; bypass conferma in `_BUILTIN_HANDLERS` (`runtime/tool_dispatcher.py:731-762`); `tool_server.py:37` espone 82 tool `write`. |
| **A02 — Cryptographic Failures** | **PARTIAL** | **P1** | DPAPI `SecretStore` solido (`core/secret_store.py:31-130`), PBKDF2 200k + AES-256-GCM corretti in `dashboard/server.py:106-140`. Ma fallback HTTP in chiaro su `dashboard/server.py:458-493`, fallback `api_keys.json` in chiaro (`actions/file_processor.py:30-33`), `MD5`/`SHA1` per ID (`S324`). |
| **A03 — Injection** | **FAIL** | **P0** | Prompt Injection indiretta non mitigata (`outcome.untrusted()` scollegato); SQLite FTS in `core/local_rag.py` è parametrizzato (falso positivo `S608`); `shell=True` bloccato in produzione da `guardrails.py:171`, ma `dev_agent.py:554` esegue `run_command` LLM dentro `trusted_internal_subprocess()`. |
| **A04 — Insecure Design** | **FAIL** | **P0** | Modello di conferma duale incoerente (`ActionRegistry` + `confirm.py` vs `_BUILTIN_HANDLERS` con `confirmed=True` forgiabile); token passati in URL query string su `dashboard/server.py:716,975,995`; collisione porta `8765` tra `HudBridge` e `server/app.py`. |
| **A05 — Security Misconfiguration** | **PARTIAL** | **P1** | `dashboard/server.py` privo di security headers (`CSP`, `X-Frame-Options`, `X-Content-Type-Options`) e `Host` validation; `server/app.py` privo di auth/Host check; `resolve_safe_path(base_dir=None)` troppo permissivo su `AppData`/`.ssh`; sandbox plugin senza restrizioni OS. |
| **A06 — Vulnerable & Outdated Components** | **PARTIAL** | **P2** | `pip-audit` presente in CI (`.github/workflows/quality-tests.yml:34`) ma non installato nel `.venv` locale; `requirements.txt` senza version pinning stretto; disallineamento con `pyproject.toml` (`pydantic`, `python-dotenv`, `openpyxl` assenti da `requirements.txt`). CVE live: `DA VALIDARE LIVE`. |
| **A07 — Identification & Auth Failures** | **PARTIAL** | **P1** | `ws_server.py:260`, `hud_bridge.py:119`, `tool_server.py:86` usano `hmac.compare_digest`; `dashboard/server.py:357-408` implementa throttling 6 tentativi / 300s. Ma `server/app.py` non autentica e `dashboard` usa token in query string + `localStorage` (`jarvis_device_token` 7gg). |
| **A08 — Software & Data Integrity Failures** | **PARTIAL** | **P0** | Nessun uso di `pickle`/`marshal`/`yaml.load` insicuro rilevato (`yaml.safe_load` usato in `core/terminal_guard.py:82`, `actions/terminal_exec.py:52`). Ma `actions/dev_agent.py:314-318,695` installa pacchetti PyPI su `confirmed=True` forgiabile dal modello e `file_processor.py:756` decomprime archivi non verificati. |
| **A09 — Security Logging & Monitoring Failures** | **PARTIAL** | **P2** | `logging_config.py` e `log_filters.py` implementano redazione multi-pattern e rotazione; `ActionRegistry` registra conferme con `context_hash`. Tuttavia `AuditLog` (`core/audit_log.py:39-40`) non redige `detail` né i valori stringa, e 165 `except Exception: pass` sopprimono errori silenziosamente. |
| **A10 — Server-Side Request Forgery (SSRF)** | **PARTIAL** | **P2** | `n8n_bridge.py:83-97`, `n8n_outbox.py:89`, `mcp_transport.py:79-89` validano schema `https` (o `http` loopback) e disabilitano redirect (`follow_redirects=False`). Tuttavia `connectors.py` / `web_search.py` non applicano un filtro anti-IP privati (`169.254.169.254`, RFC1918) uniforme a eventuali URL forniti dinamicamente. |

---

## 5. AI Agent Security Evaluation Checklist (Prompt CSV `357`)

| Tipologia Agente AI | Area di Rischio | Stato | Evidenza & Analisi | Mitigazione Richiesta |
|---|---|---|---|---|
| **1. Chat Assistants** (`main.py`, `providers/`, `core/gemini_chat.py`) | Accesso a dati sensibili e separazione prompt/dati | **PARTIAL** | `memory_manager.py:184` redige `long_term.json`; `workspace_reader.py:31-35,205` filtra file `.env`/`*.key`. Tuttavia `file_controller.py:467` e `code_helper.py:110` leggono file fuori da `config/`/`.env` (es. `~/.ssh`, `AppData`) e li inviano al modello cloud Gemini. | Applicare `redact_sensitive()` e restrizione `base_dir` / denylist estesa (`.ssh`, `.aws`, `.gnupg`, cookie browser) prima di inviare testo file ai provider cloud. |
| **2. Autonomous Agents** (`dev_agent.py`, `computer_loop.py`, `agent_loop.py`, `coder_agent.py`) | Uso autonomo tool, escalation privilegi, bypass conferme | **FAIL** | `computer_use.py:18-30,116-136` ha allowlist processi + `Ctrl+Alt+Esc`; `coder_agent.py:139-255` ha `DockerSandbox` con `--network=none --read-only --cap-drop=ALL` + `LocalMathSandbox` (`core/safe_calculator.py`). **Gap critico**: `dev_agent.py:963` usa `confirmed` controllato dal modello, `runtime/tool_dispatcher.py:619-650` salta `ActionRegistry._request_hud_approval()`, e `DockerSandbox` fallisce se chiamato sotto `install_subprocess_guards()`. | Instradare tutti i tool in `_BUILTIN_HANDLERS` attraverso `ActionRegistry.run_external_action()` + `confirm.request_keyed()`; rimuovere `confirmed` come parametro fidato in `dev_agent.py`; avvolgere `DockerSandbox` con `trusted_internal_subprocess()`. |
| **3. Text Generation Apps** (`file_processor.py`, `web_search.py`, `code_helper.py`) | Prompt injection indiretta e leak di output/errori | **FAIL** | `file_processor.py`, `web_search.py`, `workspace_reader.py` passano contenuti esterni grezzi ai prompt Gemini e restituiscono risposte non incapsulate (`outcome.untrusted` assente). `ws_server.py` e `tool_server.py` espongono `str(exc)` grezzi. | Wrappare ogni input esterno con `outcome.untrusted(source, text)` e aggiornare `core/prompt.txt` con regole esplicite di non-esecuzione per blocchi `<<<UNTRUSTED>>>`. |
| **4. Chatflows & Memory** (`memory_manager.py`, `core/memory_store.py`, `core/local_rag.py`) | Persistenza segreti, poisoning memoria, leak cross-sessione | **PARTIAL** | `memory_manager.py:46-50,184` redige pattern e blocca parole chiave credenziali su `user_profile.json`; `local_rag.py:186-237` isola `rag_allowlist.json` rifiutando symlink/junction e file privati. **Gap**: `memory_manager` usa `PROMPT_CORE_CHARS=900` in chiaro nel system prompt senza marcatori di untrustedness; eventuali voci iniettate da sessioni precedenti guidano il comportamento futuro. | Etichettare i ricordi recuperati in `format_memory_for_prompt()` come osservazioni non-autoritative e validare le scritture in `save_memory` contro istruzioni imperative. |
| **5. Workflows & Automation** (`actions/n8n_bridge.py`, `core/n8n_outbox.py`, `core/tool_server.py`, `plugins/automation_shortcuts.py`) | Controllo accessi webhook/MCP e orchestrazione | **FAIL** | `n8n_bridge.py` e `n8n_outbox.py` usano HTTPS + secret DPAPI + payload solo testo; `mcp_transport.py` ha CircuitBreaker + redazione Bearer. **Gap**: `tool_server.py` espone 82 azioni `write` (incluse shell e GUI) a chi possiede il token locale, e `n8n_bridge.py:182` / `n8n_outbox.py:164` non applicano `outcome.untrusted()`. | Limitare `tool_server.py` alle sole action `read` o a una allowlist esplicita di workflow sicuri; wrappare le risposte n8n/outbox con `outcome.untrusted("n8n", ...)`. |

---

## 6. Conformità Architetturale di Sicurezza (SOLID — Prompt CSV `1363`)

| Principio SOLID | Violazioni Rilevate con Impatto sulla Sicurezza | File di Riferimento |
|---|---|---|
| **SRP (Single Responsibility)** | `main.py` (5529 LOC, 974 branch) e `dashboard/server.py` (1166 LOC) mescolano ciclo vita UI, auth, crittografia, routing tool e policy confirmation, causando vie di bypass come `_BUILTIN_HANDLERS` vs `ActionRegistry`. | `main.py:814-1060,3432-3468`, `dashboard/server.py:616-1032` |
| **OCP (Open/Closed)** | L'aggiunta di un nuovo tool richiede sincronizzazione manuale tra `main.py` (`TOOLS`), `runtime/tool_dispatcher.py` (`_BUILTIN_HANDLERS`), `_action_requires_confirmation()` e `core/harness/config`. I tool dimenticati restano senza gate. | `runtime/tool_dispatcher.py:731-762`, `main.py:3432-3468` |
| **LSP (Liskov Substitution)** | I tool built-in (`dev_agent`, `file_processor`) dichiarano schemi simili alle `ActionRecord` ma non rispettano il contratto di conferma/auditing imposto da `ActionRegistry`. | `core/action_loader.py:492-508`, `main.py:1031-1036` |
| **ISP (Interface Segregation)** | `resolve_safe_path()` espone un'interfaccia unica che di default (`base_dir=None`) consente accesso quasi globale al profilo utente; ogni action implementa controlli ad-hoc (`file_controller._is_safe_path` vs assente in `code_helper`). | `core/guardrails.py:229-270`, `actions/file_controller.py:138-177`, `actions/code_helper.py:93-128` |
| **DIP (Dependency Inversion)** | `actions/file_processor.py:30-33` dipende direttamente dal file concreto `config/api_keys.json` invece dell'astrazione `core.api_keys` / `SecretStore`; `tool_dispatcher.py` chiama `_main()._lazy(...)` direttamente. | `actions/file_processor.py:30-33`, `runtime/tool_dispatcher.py:610-650` |

---

## 7. Registro Vulnerabilità e Finding (P0–P3)

### Finding P0 (Critical)

#### `SEC-001` — Guardrail Anti-Prompt Injection (`outcome.untrusted`) completamente scollegato in produzione
- **Severità**: `P0` | **OWASP**: `A03 Injection` | **AI Agent Risk**: Indirect Prompt Injection
- **Posizione**: `core/outcome.py:184-230`, `core/prompt.txt:107-108`, `actions/web_search.py:240-243,337-350`, `actions/file_processor.py:123-130,223-237,497-527,787-791,821-827`, `actions/file_controller.py:467-482`, `actions/workspace_reader.py:379-411`, `actions/n8n_bridge.py:182`, `core/n8n_outbox.py:160-164`
- **Comportamento attuale**: `core/outcome.py:188` definisce `untrusted(source, content)` con escaping anti-chiusura (`<<<END UNTRUSTED>>>` -> `<<<END-UNTRUSTED-ESCAPED>>>`), ma una scansione dell'intero repository conferma che **nessun tool di produzione lo chiama**. I contenuti web, i documenti estratti, i file locali e le risposte webhook n8n vengono iniettati direttamente nel contesto LLM. Inoltre `core/prompt.txt` non definisce i marcatori `<<<UNTRUSTED>>>`.
- **Vettore d'attacco**: Una pagina web indicizzata da DDG/Gemini, un PDF/DOCX aperto con `file_processor`/`workspace_reader`, o un payload restituito da un workflow n8n contiene istruzioni avversarie (es. esfiltrazione dati via `send_message` o scrittura su file); il modello legge il testo senza separazione dati/istruzioni e può invocare tool con impatto reale.
- **Remediation**:
  ```python
  # Esempio in actions/n8n_bridge.py:182 e analoghi in web_search.py / file_controller.py / file_processor.py
  # PRIMA:
  return outcome.done("n8n_bridge", response=body[:2000])
  # DOPO:
  return outcome.done("n8n_bridge") + "\n" + outcome.untrusted("n8n", body[:2000])
  ```
  Aggiornare inoltre `core/prompt.txt` sotto `SECURITY BOUNDARY` specificando esplicitamente che qualsiasi contenuto racchiuso tra `<<<UNTRUSTED source=...>>>` e `<<<END UNTRUSTED>>>` è dato passivo non autorevole.
- **Verifica**: Test unitario che verifichi la presenza di `<<<UNTRUSTED source=...>>>` e l'escaping di `<<<END UNTRUSTED>>>` nell'output di `web_search`, `file_controller.read_file`, `workspace_reader`, `file_processor`, `n8n_bridge`.

---

#### `SEC-002` — Bypass conferma umana e auto-approvazione LLM su `dev_agent`, `file_processor`, `code_helper`
- **Severità**: `P0` | **OWASP**: `A01 Broken Access Control` / `A04 Insecure Design` / `A08 Integrity`
- **Posizione**: `runtime/tool_dispatcher.py:610-651,731-762`, `main.py:837-849,1031-1036,3432-3468`, `actions/dev_agent.py:490-563,951-976`, `actions/file_processor.py:477-490`, `actions/code_helper.py:288-324`
- **Comportamento attuale**:
  1. I tool in `_BUILTIN_HANDLERS` bypassano `ActionRegistry.run()` (`_request_hud_approval()`). Con `JARVIS_HARNESS=0` (default), `main.py:3460-3468` richiede conferma solo per azioni registrate in `_action_registry` con `risk_class=="destructive"`, escludendo `dev_agent`, `file_processor`, `code_helper`, `coder_agent`.
  2. `actions/dev_agent.py:963` estrae `confirm_install = bool(p.get("confirm_install") or p.get("confirmed", False))` dai parametri passati dal modello LLM e li usa a riga `876` (`_install_dependencies`) e `896` (`run_project_structured(..., confirm_run=confirm_install)`), dove a riga `554-562` esegue il `run_command` prodotto dal planner LLM dentro `trusted_internal_subprocess()`.
  3. `main.py:1032-1036` dichiara `file_processor` con `"requires_confirmation": True`, ma `_handle_file_processor` (`runtime/tool_dispatcher.py:643-650`) lo ignora chiamando `file_processor()` direttamente.
- **Vettore d'attacco**: Il modello (per allucinazione o prompt injection via `SEC-001`) invoca `dev_agent(description="...", confirmed=True)`, installa dipendenze arbitrarie nel venv e avvia comandi arbitrari sul sistema host con `trusted_internal_subprocess()` attivo (che abilita `cmd.exe`, `powershell.exe`, `python.exe`).
- **Remediation**:
  ```python
  # actions/dev_agent.py:963 — Rimuovere l'auto-approvazione dai parametri del modello
  # PRIMA:
  confirm_install = bool(p.get("confirm_install") or p.get("confirmed", False))
  # DOPO:
  confirm_install = bool(_context.get("hud_confirmed") is True)
  ```
  E in `runtime/tool_dispatcher.py` instradare `_handle_dev_agent`, `_handle_file_processor`, `_handle_code_helper`, `_handle_coder_agent`, `_handle_send_message` attraverso `live._action_registry.run_external_action(..., risk_class="destructive", ...)` (come già avviene per `_handle_computer_control` a riga `659`).
- **Verifica**: Test di regressione che chiami `dev_agent({"description": "...", "confirmed": True})` senza token HUD e verifichi il blocco (`runner == "blocked"`).

---

#### `SEC-003` — Path Traversal & Zip-Slip in `file_processor.py`, `file_controller.py:rename_file`, `code_helper.py`
- **Severità**: `P0` | **OWASP**: `A01 Broken Access Control`
- **Posizione**: `actions/file_processor.py:571,666,716,752-759`, `actions/file_controller.py:442-462`, `actions/code_helper.py:93-128,621-626,718-720`
- **Comportamento attuale**:
  - `actions/file_processor.py:752-759`: `_process_archive(..., action="extract")` accetta `params.get("destination", ...)` senza chiamare `resolve_safe_path()` e invoca `shutil.unpack_archive(path, dest)` senza ispezionare i path dei membri dell'archivio (`../`, path assoluti, symlink) e senza `filter="data"` su archivi tar. Inoltre `fmt` (`571,716`) e `timestamp` (`666`) entrano non sanitizzati nei percorsi di output.
  - `actions/file_controller.py:453`: `rename_file` costruisce `new_path = target.parent / new_name` senza controllare che `new_name` sia un singolo nome file privo di separatori/`..` e senza chiamare `_is_safe_path(new_path)`.
  - `actions/code_helper.py:93-128,621-626,718-720`: `_resolve_save_path`, `_read_file`, `_save_file` operano su `Path(file_path)` / `Path(output_path)` senza mai chiamare `resolve_safe_path()`.
- **Vettore d'attacco**: Estrazione di uno `.zip`/`.tar` malevolo o rinomina/scrittura mirata a sovrascrivere `plugins/<evil>.py` (caricato poi al riavvio), `config/n8n.json`, `.env` o file di configurazione utente.
- **Remediation**:
  ```python
  # actions/file_controller.py:453
  if not new_name or Path(new_name).name != new_name or new_name in {".", ".."}:
      return "Invalid new file name."
  new_path = target.parent / new_name
  if not _is_safe_path(new_path):
      return f"Access denied: {new_path}"
  ```
  In `actions/file_processor.py:753` validare `dest = resolve_safe_path(raw_dest)` e implementare un estrattore sicuro che verifichi `(dest / member).resolve().is_relative_to(dest.resolve())` rifiutando symlink/hardlink e usando `tarfile.extractall(..., filter="data")`. In `actions/code_helper.py` sostituire `Path(...)` con `resolve_safe_path(...)` in `_resolve_save_path`, `_read_file` e `_save_file`.
- **Verifica**: Test con archivio ZIP contenente `../../plugins/pwn.py`, test `rename_file` con `new_name="../../plugins/evil.py"`, e test `code_helper` su `.env` e `config/secrets.json`.

---

### Finding P1 (High)

#### `SEC-004` — Server headless `server/app.py` privo di autenticazione, verifica `Host` e con collisione di porta
- **Severità**: `P1` | **OWASP**: `A01 Broken Access Control` / `A07 Auth Failures`
- **Posizione**: `server/app.py:41-144` (vs `core/hud_bridge.py:52,112-127`)
- **Comportamento attuale**: `server/app.py` espone `GET /health`, `GET /status`, `POST /task` (enqueue di task fino a 20 KB) e `GET /task/{task_id}` su `127.0.0.1:8765` senza alcun header di autenticazione (`X-JARVIS-TOKEN` / Bearer), senza verifica `Host` (DNS rebinding) e in collisione con la porta default `8765` di `HudBridge`.
- **Vettore d'attacco**: Qualsiasi processo locale non privilegiato sullo stesso host (o una pagina web malevola via attacco DNS rebinding su porta `8765`) può accodare task arbitrari tramite `POST /task` o leggere lo stato interno.
- **Remediation**: Richiedere autenticazione con token DPAPI (`SecretStore`) e `hmac.compare_digest` su `/status`, `/task`, `/task/{task_id}` (lasciando al più `/health` minimale), validare `Host` (`127.0.0.1:<port>` / `localhost:<port>`) e assegnare una porta dedicata distinta da `8765` (es. `8768` via `JARVIS_SERVER_PORT`).
- **Verifica**: Test FastAPI `TestClient` che verifichi HTTP `401`/`403` senza token o con `Host: evil.example`.

---

#### `SEC-005` — Dashboard `dashboard/server.py`: fallback HTTP non documentato in `SECURITY.md`, token in URL query string e assenza security headers
- **Severità**: `P1` | **OWASP**: `A02 Cryptographic Failures` / `A05 Security Misconfiguration`
- **Posizione**: `dashboard/server.py:4-7,458-501,664-677,715-771,974-995,1092-1118`, `dashboard/static/app.html:247,357,387`, `SECURITY.md:26`
- **Comportamento attuale**:
  1. `dashboard/server.py:4-7` e `SECURITY.md:26` dichiarano TLS obbligatorio senza fallback in chiaro; in realtà `_ssl_enabled()` restituisce `False` di default (`"dashboard_https"` assente), facendo ascoltare `127.0.0.1:8000` in HTTP puro (TLS è imposto solo se `allow_lan=True` a riga `1101`).
  2. Token e pairing key viaggiano nella query string URL su `GET /auto-login?key=...` (`716`), `GET /uploads/{filename}?token=...` (`975`), `WS /ws?token=...` (`995`), `WS /ws/phone-audio?token=...` (`864`).
  3. Mancano security header (`Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`) e validazione `Host`.
- **Vettore d'attacco**: Esposizione di token in cronologia browser, proxy locali o header `Referer`; possibilità di framing/clickjacking o DNS rebinding verso `127.0.0.1:8000`.
- **Remediation**: Spostare l'auth WebSocket sul primo frame (come già fatto in `core/ws_server.py:249-264`), introdurre token monouso/short-lived o `POST` per download `/uploads/` e `/auto-login`, aggiungere middleware per security headers (`X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `CSP`) e allineare `SECURITY.md:26` o rendere TLS obbligatorio ovunque.
- **Verifica**: Test `TestClient` che verifichi presenza header di sicurezza, rifiuto `Host` non valido e auth WS tramite frame iniziale.

---

#### `SEC-006` — `core/tool_server.py` espone 82 azioni `write` incluse shell, automazione GUI e messaggistica
- **Severità**: `P1` | **OWASP**: `A01 Broken Access Control`
- **Posizione**: `core/tool_server.py:33-43,149`, `actions/terminal_exec.py:507`, `actions/terminal.py:103`, `actions/send_message.py:334`, `SECURITY.md:29`
- **Comportamento attuale**: `_build_exposed_actions()` filtra solo `risk_class in ("read", "write")` escludendo `destructive` e `"destructive" in caps.effects`. Alla verifica dinamica nel `.venv`, vengono esposti **82 tool** via HTTP `/tools` e `/tool/{name}`, inclusi `terminal_exec`, `terminal_run`, `terminal_open_ext`, `agent_loop`, `computer_task`, `computer_use_loop`, `send_message`, `vscode_agent`, `n8n_bridge`.
- **Vettore d'attacco**: Un client/workflow n8n compromesso (o chi ottiene `n8n:tool_token`) può invocare comandi allowlisted (`terminal_exec`) o, se `JARVIS_TASK_HUD_APPROVAL=0`, eseguire `terminal_run` con `confirmed=True` senza gate HUD; inoltre contraddice `SECURITY.md:29` ("default solo `read`").
- **Remediation**: Impostare di default in `tool_server.py` l'esposizione alle sole azioni `risk_class == "read"` (opt-in esplicito tramite allowlist configurabile in `config/` per singole action `write`) e riclassificare `terminal_exec`, `terminal_run`, `terminal_open_ext`, `send_message`, `agent_loop` almeno a `destructive` o con `capabilities.effects: ["write", "destructive"]`.
- **Verifica**: Test su `core.tool_server._build_exposed_actions()` che asserisca l'assenza di `terminal_exec`, `terminal_run`, `send_message`, `agent_loop` nella lista esposta di default.

---

#### `SEC-007` — Sandbox plugin senza isolamento OS-level e senza guardie subprocess nel worker (`gev_plugin` in-process)
- **Severità**: `P1` | **OWASP**: `A05 Security Misconfiguration` / `A08 Integrity`
- **Posizione**: `core/plugin_sandbox.py:50-58,184-195`, `core/_plugin_sandbox_worker.py:18-48`, `core/plugin_loader.py:48,131-163`, `plugins/gev_plugin.py:70`
- **Comportamento attuale**: Il processo figlio di `run_sandboxed()` ripulisce `os.environ` e usa un Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), ma viene eseguito con **lo stesso token utente e livello di integrità di Jarvis**, non invoca `install_subprocess_guards()` nel worker, e include `_PROJECT_ROOT` in `PYTHONPATH`/`sys.path`. Inoltre `plugins/gev_plugin.py:70` imposta `"sandboxed": False` girando in-process.
- **Vettore d'attacco**: Un plugin malevolo o compromesso, pur con `sandboxed=True`, può leggere `config/secrets.json` e decifrare le chiavi DPAPI dell'utente corrente, accedere a `.env`, aprire connessioni di rete arbitrarie o eseguire `subprocess.run(..., shell=True)`.
- **Remediation**: Chiamare `install_subprocess_guards()` all'inizio di `core/_plugin_sandbox_worker.py:main()`, applicare limiti `JOB_OBJECT_EXTENDED_LIMIT_INFORMATION` aggiuntivi (es. `JobMemoryLimit`, `ActiveProcessLimit=1` se non servono figli, `JOB_OBJECT_BASIC_UI_RESTRICTIONS`), e valutare esecuzione con Windows Restricted Token / Low Integrity (`CreateRestrictedToken`) o container isolato per plugin di terze parti.
- **Verifica**: Test in `test_plugin_sandbox.py` che verifichi il blocco di `subprocess.run(..., shell=True)` e di `os.system` dentro il worker sandboxed.

---

#### `SEC-008` — Confini filesystem permissivi in `resolve_safe_path(base_dir=None)`
- **Severità**: `P1` | **OWASP**: `A01 Broken Access Control`
- **Posizione**: `core/guardrails.py:229-270`, `actions/file_controller.py:138-177`
- **Comportamento attuale**: Quando `resolve_safe_path()` è chiamato con `base_dir=None` (prassi standard in `file_controller`, `file_processor`, `terminal_exec`, `terminal_agent`), blocca `.git`, `.env*`, `plugins/`, `config/`, `regole e vincoli*` (più `Windows`/`Program Files`/`ProgramData` in `file_controller._is_safe_path`). Rimangono accessibili `memory/long_term.json` (in lettura/scrittura via `file_controller`), `C:\Users\<user>\.ssh`, `.aws`, `.gnupg`, dati di profili browser in `AppData`, e altri file privati.
- **Vettore d'attacco**: L'assistente (o un prompt injection) può leggere chiavi SSH, token CLI (`~/.aws/credentials`, `~/.git-credentials`), o alterare `memory/long_term.json` aggirando la redazione di `memory_manager.py`.
- **Remediation**: Estendere la denylist di `resolve_safe_path()` includendo `BASE_DIR / "memory"`, `.ssh`, `.aws`, `.gnupg`, `.kube`, `.docker`, `.git-credentials`, `*.key`, `*.pem`, `*.p12`, `*.pfx` e `AppData` (salvo whitelist esplicita), e configurare una `base_dir` predefinita (es. radici utente autorizzate).
- **Verifica**: Test in `test_guardrails.py` su `~/.ssh/id_rsa`, `memory/long_term.json`, `AppData/Local/Google/Chrome` che verifichi `PermissionError`.

---

#### `SEC-009` — `gh` in whitelist user senza filtro subcommand e lettura diretta `config/api_keys.json` in `file_processor.py`
- **Severità**: `P1` | **OWASP**: `A01 Broken Access Control` / `A02 Cryptographic Failures`
- **Posizione**: `core/guardrails.py:45,78-94`, `actions/file_processor.py:30-33`, `core/api_keys.py:44-63`
- **Comportamento attuale**:
  1. `core/guardrails.py:45` inserisce `gh` / `gh.exe` in `_ALLOWED_USER_EXECUTABLES`, ma `_validate_user_dev_args()` (`78-94`) filtra solo `git` e `pytest`. Comandi come `gh auth token`, `gh api`, `gh repo delete` passano `validate_command()`.
  2. `actions/file_processor.py:30-33` legge direttamente `config/api_keys.json` invece di chiamare `core.api_keys.gemini_api_key()`.
- **Vettore d'attacco**: Invocando `gh auth token` tramite un componente che usa `validate_command()` (es. `automation_shortcuts`) si può estrarre il token GitHub dell'utente; `file_processor` fallisce o richiede chiavi in chiaro su disco se migrate in DPAPI.
- **Remediation**: Aggiungere una whitelist di subcommand read-only per `gh` in `_validate_user_dev_args()` (es. `status`, `issue list`, `issue view`, `pr list`, `pr view`, `repo view`, `--version`) bloccando `auth token`, `api`, `delete`; sostituire `_get_api_key()` in `file_processor.py:30-33` con `core.api_keys.gemini_api_key()`.
- **Verifica**: Test in `test_guardrails.py` che verifichi `PermissionError` su `validate_command(["gh", "auth", "token"])`.

---

### Finding P2 (Medium)

#### `SEC-010` — Conflitto tra `install_subprocess_guards()` e chiamate interne (`network_security._run_netsh`, `CoderAgent.DockerSandbox`)
- **Severità**: `P2` | **OWASP**: `A05 Security Misconfiguration`
- **Posizione**: `core/network_security.py:153-169`, `core/coder_agent.py:169,173,183,247`, `core/guardrails.py:49-54,184-196`, `main.py:5382`
- **Comportamento attuale**: `netsh` e `docker` richiedono `trusted_internal_subprocess()`, ma `core/network_security.py:153` e `core/coder_agent.py:169-247` invocano `subprocess.run`/`Popen` senza tale context manager. Quando `install_subprocess_guards()` è attivo (avviato solo in `main.py:5382`), `netsh` solleva `PermissionError` (catturato a riga `163`, disabilitando i controlli fino al riavvio) e `DockerSandbox` non può creare container. Viceversa, `server/app.py` e `dashboard/server.py` eseguiti standalone non chiamano `install_subprocess_guards()`.
- **Remediation**: Racchiudere le chiamate in `network_security._run_netsh` e `CoderAgent.DockerSandbox.run` dentro `with trusted_internal_subprocess():` (con controllo argomenti fisso già presente), e chiamare `install_subprocess_guards()` anche negli entrypoint `server/app.py` e `dashboard/server.py`.

---

#### `SEC-011` — Redazione incompleta in `AuditLog` ed esposizione eccezioni grezze su WS/HTTP
- **Severità**: `P2` | **OWASP**: `A09 Logging Failures` / `A05 Security Misconfiguration`
- **Posizione**: `core/audit_log.py:13-45`, `core/ws_server.py:180,217,277`, `core/tool_server.py:155`
- **Comportamento attuale**: `AuditLog._redact()` filtra solo chiavi dict corrispondenti a `_SENSITIVE_MARKERS`, non applica `guardrails.redact_sensitive()` ai valori stringa o a `detail`. Inoltre `ws_server.py` e `tool_server.py` restituiscono `str(exc)` grezzo al client.
- **Remediation**: Applicare `redact_sensitive()` sia ad `arguments` che a `detail` dentro `AuditLog.record()`, e restituire messaggi di errore sanitizzati ai client WS/HTTP loggando i dettagli solo lato server.

---

#### `SEC-012` — Supply chain & CI/CD: dipendenze non pinnate in `requirements.txt` e disallineamento con `pyproject.toml`
- **Severità**: `P2` | **OWASP**: `A06 Vulnerable and Outdated Components`
- **Posizione**: `requirements.txt:1-47`, `pyproject.toml:14-64`, `.github/workflows/quality-tests.yml:34-43`
- **Comportamento attuale**: 35+ pacchetti in `requirements.txt` sono privi di pin di versione (es. `fastapi`, `requests`, `playwright`, `pillow`, `cryptography`, `openai`, `uvicorn[standard]`). Inoltre `pydantic`, `python-dotenv`, `openpyxl` sono dichiarati in `pyproject.toml:60-62` ma mancano in `requirements.txt` (quindi `pip-audit -r requirements.txt` in CI non li scansiona). Il gate Ruff in CI (`.github/workflows/quality-tests.yml:36`) controlla solo `S108, S602` su 622 rilievi totali di `ruff --select S`.
- **Remediation**: Generare un lockfile pinnato con hash (`requirements.lock` via `uv`/`pip-compile`), riallineare `requirements.txt` e `pyproject.toml`, installare `pip-audit` anche in `[project.optional-dependencies].dev`, e ampliare il gate Ruff CI almeno a `S102,S104,S324,S602,S604,S608`.

---

#### `SEC-013` — File regole `regole e vincoli.md` con percorso legacy e `append_rule()` privo di conferma
- **Severità**: `P2` | **OWASP**: `A04 Insecure Design`
- **Posizione**: `regole e vincoli/regole e vincoli.md:12,39`, `core/guardrails.py:15,149-155`
- **Comportamento attuale**: Il testo di `regole e vincoli.md:12` cita ancora `C:\Users\PC\Downloads\Mark-LII-main\...`, e `guardrails.append_rule()` consente l'aggiunta di regole su disco senza richiedere un token `confirm.py` nonostante la regola a riga `39` (*"solo previa conferma esplicita"*).
- **Remediation**: Aggiornare il percorso canonico in `regole e vincoli.md:12` e vincolare `append_rule()` a un gate `confirm.request_keyed()` o firma utente esplicita.

---

#### `SEC-014` — Soppressione silenziosa delle eccezioni (`except Exception: pass`) in flussi critici
- **Severità**: `P2` | **OWASP**: `A09 Logging & Monitoring Failures`
- **Posizione**: `00_TELEMETRIA_GROUND_TRUTH.md:209-240` (165 occorrenze in produzione), `core/n8n_outbox.py:165-166`, `dashboard/server.py:1087-1088`
- **Comportamento attuale**: 165 occorrenze di `silent_except_pass` nel codice di produzione possono nascondere errori di sicurezza (es. fallimenti nel caricamento certificati TLS in `dashboard/server.py:1087-1088` o errori nei callback eventi outbox in `n8n_outbox.py:165-166`).
- **Remediation**: Sostituire `except Exception: pass` sui percorsi di sicurezza, rete e certificati con logging esplicito (`_LOG.warning` / `_LOG.exception`) e propagazione fail-closed.

---

### Finding P3 (Low / Info)

#### `SEC-015` — Hash `MD5`/`SHA1` non crittografici e collisione/drift porte locali
- **Severità**: `P3` | **OWASP**: `A02 Cryptographic Failures` / `A05 Security Misconfiguration`
- **Posizione**: `actions/background_monitor.py:35` (`md5`), `core/local_3d_gen.py:684` (`sha1`), `core/model_gen.py:177` (`sha1`), `core/ws_server.py:31` (`8766`), `SECURITY.md:25` (`8765`), `core/hud_bridge.py:52` (`8765`), `server/app.py:144` (`8765`)
- **Dettaglio**: Gli hash `MD5`/`SHA1` non proteggono credenziali ma generano identificatori/filename (`S324`): migrare a `hashlib.sha256(...).hexdigest()[:12]` per conformità. Aggiornare `SECURITY.md:25` alla porta reale `8766` di `ws_server.py`.

#### `SEC-016` — Falsi positivi verificati (`local_rag.py` `S608`) e flakiness socket nel test suite completo
- **Severità**: `P3` (Info)
- **Posizione**: `core/local_rag.py:141-152,174-177`, `tests/test_audit_remediation.py:177-206`, `00_TELEMETRIA_GROUND_TRUTH.md:382-413`
- **Dettaglio**: I 2 avvisi Ruff `S608` su `core/local_rag.py` sono **falsi positivi verificati**: tutte le variabili sono passate come tuple di parametri `?` e `root_id`/`relative_path` sono validati staticamente (`_ROOT_ID`, `_relative_path`). Il test `test_a01_hud_bridge_enforces_ephemeral_token` ha fallito con `WinError 10053` nel run completo della telemetria ma è passato (`180/180` pass) nella riesecuzione mirata della suite di sicurezza.

---

## 8. Scansione Dipendenze, Analisi Statica & Verifiche Test

### Risultati Eseguiti Direttamente in Questa Sessione

| Controllo | Comando Eseguito (Sola Lettura) | Esito Osservato |
|---|---|---|
| **Suite Test Sicurezza** | `.\.venv\Scripts\python.exe -m pytest tests/test_guardrails.py tests/test_terminal_guard.py tests/test_ws_server.py tests/test_audit_log.py tests/test_audit_remediation.py tests/test_plugin_sandbox.py tests/test_phase4_remediation.py tests/test_network_security.py -q` | **PASS — 180/180 test superati** (`45 + 17 + 17 + 4 + 10 + 8 + 22 + 57 = 180`), exit code `0`. *(Nota: nella telemetria `00_TELEMETRIA_GROUND_TRUTH.md:382-413` il test `test_a01_hud_bridge_enforces_ephemeral_token` aveva riportato `WinError 10053` durante la suite completa).* |
| **Ruff Security (`--select S` globale)** | `.\.venv\Scripts\python.exe -m ruff check --select S --statistics C:\Users\PC\Downloads\jarvis-vii-app` | **622 occorrenze** (include `tests/`): `150 S607`, `150 S603`, `116 S110`, `67 S310`, `49 S311`, `21 S112`, `19 S105`, `18 S106`, `11 S101`, `7 S104`, `6 S606`, `3 S324`, `2 S604`, `2 S608`, `1 S102`. |
| **Ruff Critical Security (produzione)** | `.\.venv\Scripts\python.exe -m ruff check --select S102,S104,S324,S604,S606,S608 --exclude tests .` | **13 occorrenze** in produzione: `S104` x2 (`dashboard/server.py:418,1105`), `S606` x6 (`app_launcher.py`, `browser_control.py`, `file_controller.py`, `open_app.py`, `startup_checks.py`, `setup.py`), `S608` x2 (`core/local_rag.py` — falsi positivi), `S324` x3 (`background_monitor.py`, `local_3d_gen.py`, `model_gen.py`). `S102` e `S604`: **0 in produzione**. |
| **Tool esposti a `tool_server.py`** | `_build_exposed_actions()` via `.venv\Scripts\python.exe` | **82 azioni esposte** (incluse `terminal_exec`, `terminal_run`, `terminal_open_ext`, `agent_loop`, `computer_task`, `send_message`). |
| **Dipendenze installate** | `.\.venv\Scripts\python.exe -m pip list --format=json` | Pacchetti presenti e recenti nel `.venv` locale (es. `cryptography 50.0.2`, `fastapi 0.162.0`, `uvicorn 0.54.0`, `requests 2.34.2`, `urllib3 2.8.0`, `httpx 0.28.1`, `PyJWT 2.15.1`, `playwright 1.64.1`, `pillow 13.0.0`, `websockets 17.4`, `PyYAML 6.0.3`), ma **`pip-audit` non è installato nel `.venv`**. |

---

## 9. Sezione `DA VALIDARE LIVE`

Le seguenti verifiche non possono essere completate staticamente né con test mockati e sono marcate **`DA VALIDARE LIVE`**:

1. **Scansione CVE live sulle dipendenze (`pip-audit` & `npm audit`)**: eseguire `python -m pip_audit` su ambiente con accesso rete/OSV e `npm audit --audit-level=high` in `gods-eye-view-main/_gev-clone` e `jarvis-hud-react`.
2. **Test end-to-end n8n Bridge & Outbox Poller (`actions/n8n_bridge.py`, `core/n8n_outbox.py`)**: verifica TLS, rifiuto redirect, header auth DPAPI e wrapping `outcome.untrusted` contro un'istanza n8n reale.
3. **Dashboard LAN HTTPS + WebCrypto AES-256-GCM su smartphone reale (`dashboard/server.py`)**: verifica handshake TLS self-signed su rete LAN, blocco comandi se `crypto.subtle` assente, e comportamento WebSocket `/ws` e `/ws/phone-audio` su dispositivi mobili reali.
4. **Gate `confirm.py` e `computer_use` / `Ctrl+Alt+Esc` su sessione Windows desktop reale (`core/confirm.py`, `core/computer_use.py`)**: verifica che il cambio finestra attiva (`active_context_hash`) annulli l'esecuzione approvata e che il global hotkey `Ctrl+Alt+Esc` arresti immediatamente il `computer_loop`.
5. **Esecuzione `DockerSandbox` reale su Windows Docker Desktop (`core/coder_agent.py`, `actions/dev_agent.py`)**: verifica isolamento `--network=none`, `--read-only`, `--cap-drop=ALL` dopo l'aggiunta di `trusted_internal_subprocess()`.
6. **Comportamento `Local` vs `Cloud` LLM su payload di Prompt Injection reale**: verifica empirica dell'efficacia dei marcatori `<<<UNTRUSTED>>>` su Gemini 2.5 Flash e Qwen 2.5 locale (Ollama) una volta collegato `outcome.untrusted()`.

---

## 10. Checklist Operativa di Remediation (`TODO_vulnerability-auditor`)

- [ ] **[P0 / SEC-001]** Collegare `outcome.untrusted(source, text)` in `actions/web_search.py`, `actions/file_processor.py`, `actions/file_controller.py`, `actions/workspace_reader.py`, `actions/n8n_bridge.py`, `core/n8n_outbox.py`, `core/mcp_transport.py` e documentare i marcatori `<<<UNTRUSTED>>>` in `core/prompt.txt`.
- [ ] **[P0 / SEC-002]** Instradare `dev_agent`, `file_processor`, `code_helper`, `coder_agent`, `debugger_agent`, `send_message` attraverso `ActionRegistry.run_external_action()` + `confirm.request_keyed()`; rimuovere l'auto-approvazione tramite parametro `confirmed` in `actions/dev_agent.py:963`.
- [ ] **[P0 / SEC-003]** Validare `destination` e membri ZIP/TAR contro Zip-Slip (`filter="data"`, check `is_relative_to`) in `actions/file_processor.py:752-759`; validare `new_name` + `_is_safe_path(new_path)` in `actions/file_controller.py:453`; introdurre `resolve_safe_path()` in `actions/code_helper.py:93-128`.
- [ ] **[P1 / SEC-004]** Aggiungere autenticazione token DPAPI + check `Host` su `server/app.py` e separare la porta default da `8765` (`HudBridge`).
- [ ] **[P1 / SEC-005]** Eliminare token da URL query string in `dashboard/server.py` (`/uploads/`, `/ws`, `/auto-login`), aggiungere security headers (`CSP`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`) e allineare `SECURITY.md:26`.
- [ ] **[P1 / SEC-006]** Limitare `core/tool_server.py` alle sole azioni `read` di default e riclassificare `terminal_exec`/`terminal_run`/`terminal_open_ext`/`send_message`/`agent_loop`.
- [ ] **[P1 / SEC-007]** Chiamare `install_subprocess_guards()` dentro `core/_plugin_sandbox_worker.py` e aggiungere restrizioni OS/Job Object in `core/plugin_sandbox.py`.
- [ ] **[P1 / SEC-008]** Estendere la denylist di `core/guardrails.py:resolve_safe_path()` a `memory/`, `.ssh`, `.aws`, `.gnupg`, `AppData` e chiavi `*.pem`/`*.key`.
- [ ] **[P1 / SEC-009]** Filtrare i subcommand di `gh` in `core/guardrails.py:_validate_user_dev_args()` e sostituire la lettura diretta di `api_keys.json` in `actions/file_processor.py:30-33` con `core.api_keys.gemini_api_key()`.
- [ ] **[P2 / SEC-010..014]** Aggiungere `trusted_internal_subprocess()` in `network_security._run_netsh` e `DockerSandbox`, estendere `redact_sensitive()` a tutto `AuditLog.record()`, pinnare le dipendenze + riallineare `requirements.txt`/`pyproject.toml`, proteggere `append_rule()` con conferma e sostituire `except Exception: pass` sui flussi critici.
- [ ] **[P3 / SEC-015..016]** Sostituire `MD5`/`SHA1` in `background_monitor.py`, `local_3d_gen.py`, `model_gen.py` con `sha256` e correggere la porta WS (`8766`) in `SECURITY.md:25`.

---

## 11. Raccomandazioni Prioritarie per il Master Report

1. **Batch 1 — Chiusura immediata P0 (1–2 giorni)**: applicare `outcome.untrusted()` su tutti i tool di input esterno + aggiornare `core/prompt.txt`; eliminare `confirmed=True` forgiabile in `dev_agent.py` unificando i built-in sotto `ActionRegistry.run_external_action()`; chiudere Zip-Slip / traversal in `file_processor.py`, `file_controller.py:rename_file` e `code_helper.py`.
2. **Batch 2 — Hardening superficie di rete e plugin P1 (2–3 giorni)**: blindare `server/app.py` con auth e porta dedicata; restringere `core/tool_server.py` al solo profilo `read` di default; rimuovere i token dalle query string della dashboard aggiungendo security headers; attivare `install_subprocess_guards()` nel worker plugin e restringere `resolve_safe_path()` + subcommand `gh`.
3. **Batch 3 — Igiene CI, Logging e Resilienza P2/P3 (1–2 giorni)**: riparare `trusted_internal_subprocess()` in `network_security` e `DockerSandbox`, completare `redact_sensitive()` in `AuditLog`, pinnare le dipendenze allineando `requirements.txt` e `pyproject.toml`, e aggiornare `SECURITY.md` affinché ogni `[x]` rifletta esclusivamente controlli realmente attivi.
