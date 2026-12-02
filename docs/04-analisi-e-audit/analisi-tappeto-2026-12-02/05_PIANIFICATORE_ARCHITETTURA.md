# 05 — Analisi Architettura, Pianificazione Strategica & Production Readiness

- **Progetto:** JARVIS VII (`C:\Users\PC\Downloads\jarvis-vii-app`)
- **Data analisi:** `2026-12-02`
- **Ruolo specialista:** System Architect & Planner (`track_05`)
- **Prompt di riferimento (`my-prompt-library/prompts.csv`):**
  - Riga `1387` — `System Architect Agent Role` (`for_devs=TRUE`)
  - Riga `1420` — `Product Planner Agent Role` (`for_devs=TRUE`)
  - Riga `524` — `Project Evaluation for Production Decision` (`for_devs=FALSE`)
- **Perimetro verificato:** analisi statica read-only su `main.py`, `ui.py`, `ui_components/`, `kernel/`, `orchestrator/`, `runtime/`, `providers/`, `agents/`, `capabilities/`, `adapters/`, `core/`, `actions/`, `plugins/`, `server/`, `dashboard/`, `memory/`, `sidecars/`, `docs/` e telemetria `00_TELEMETRIA_GROUND_TRUTH.md`.

---

## 1. Executive Summary

JARVIS VII mostra una forte maturità difensiva sui singoli componenti di sicurezza e resilienza introdotti nelle Fasi 3–5 (sandbox plugin opt-in con Windows Job Object, secret store DPAPI, dashboard HTTPS+AES-GCM, bridge n8n outbound-only, discovery AST lazy delle azioni), ma presenta una **frattura strutturale** tra il runtime desktop effettivo e la nuova piattaforma modulare headless.

Il codice desktop operativo resta ancorato a due monoliti ad alta complessità (`main.py` da `5.529` LOC / `974` branch e `ui.py` da `5.028` LOC / `551` branch) accoppiati bidirezionalmente a `runtime/`, `core/` e `actions/`, mentre i nuovi package puliti (`kernel/`, `orchestrator/`, `capabilities/`, `adapters/`, `server/`) costituiscono un **secondo nucleo parallelo non ancora collegato** al loop di produzione (`docs/MODULE_TRIAGE.md:7`, `docs/impl/IMPL-ARCH-001-piattaforma-modulare.md:6`).

### Riepilogo Finding per Severità

| Severità | Conteggio | Sintesi dei Rischi Principali |
|---|---:|---|
| **P0 (Bloccanti)** | **3** | Split-brain runtime/orchestratore; suite `pytest` non verde (`WinError 10053` su `HudBridge`); assenza di convalida live end-to-end (`IMPL-000` aperta). |
| **P1 (Alta)** | **6** | Monoliti `main.py`/`ui.py`; collisione porta `8765` (`HudBridge` vs `server/app.py`); inversioni/cicli di dipendenza (`capabilities->providers`, `core<->memory`, `runtime->main`); 6 orchestratori/router sovrapposti; 165 `except: pass` + rischio blocco sincrono 690s GEV; `outcome` non uniforme e sandbox plugin con privilegi utente host. |
| **P2 (Media)** | **5** | Drift documentale multi-roadmap; `mypy` assente in `.venv` + 824 errori Ruff; 106 import locali non risolti + 10 orfani; accesso diretto `ui.py` a `config/api_keys.json` e `memory/`; asimmetria Python `3.11` CI vs `3.13.7` locale. |
| **P3 (Bassa)** | **2** | Wiring incompleto avatar `viseme`/`glance` + refuso in `PIANO_TECNICO_JARVIS.md:197`; mancanza flag CLI/documentazione unificata per `server/` e `sidecars/`. |
| **Totale** | **16** | **Verdetto Production Readiness: `NO-GO` per produzione generale · `CONDITIONAL-GO` per beta desktop locale single-user solo dopo chiusura dei 3 P0.** |

---

## 2. Architettura Reale "As-Is" vs Architettura Target

### 2.1 Fotografia "As-Is": Sistema Bicefalo e Dipendenze Misurate

Dalla scansione AST delle importazioni tra i 17 package/entry-point applicativi (esclusi `.venv`, `tests`, `benchmarks`, `gods-eye-view-main`, `node_modules`) emergono **due ecosistemi distinti**:

1. **Runtime Desktop Attivo (Accoppiato):** `main.py` (`JarvisLive`) istanzia `JarvisUI` (`ui.py:164` → `main.py:5434`), collega i moduli estratti in `runtime/` che però risalgono dinamicamente a `main.py` tramite `runtime.get_main_module()` (`runtime/__init__.py:9-17`), e orchestra direttamente `core/`, `actions/` (`144` import verso `core`), `plugins/`, `dashboard/` e `providers/`.
2. **Nucleo Esagonale Headless (Isolato):** `kernel/` (`config.py`, `events.py`, `lifecycle.py`), `capabilities/` (`contracts.py`, `terminal.py`, `computer.py`), `orchestrator/` (`conversation.py`, `plugins.py`), `adapters/terminal.py`, `agents/terminal_plugin.py`, `agents/computer_plugin.py` e `server/app.py` (FastAPI standalone). Questo nucleo ha dipendenze pulite verso il basso, ma **nessun caller di produzione** lo usa durante l'esecuzione desktop (`docs/impl/IMPL-ARCH-001-piattaforma-modulare.md:6,193`).

```mermaid
flowchart TD
    subgraph Desktop_Runtime["Runtime Desktop Attivo (Monolite Accoppiato)"]
        MAIN["main.py (5529 LOC) - JarvisLive & Composition"]
        UI["ui.py (5028 LOC) - JarvisUI / PyQt6"]
        UIC["ui_components/ (3381 LOC)"]
        RT["runtime/ (2417 LOC) - live_session, tool_dispatcher, command_queue"]
        CORE["core/ (45052 LOC, 180 file) - guardrails, hud_bridge, harness, action_loader"]
        ACT["actions/ (20631 LOC, 142 file)"]
        PLG["plugins/ (4345 LOC, 24 file)"]
        MEM["memory/ (1286 LOC)"]
        PRV["providers/ (4788 LOC)"]
        DASH["dashboard/server.py (1166 LOC, porte 8000/8001)"]
    end

    subgraph Hex_Core["Nucleo Headless & Microservizi (Isolati / Non Collegati a main.py)"]
        KRN["kernel/ (255 LOC) - EventBus, Kernel, RuntimeConfig"]
        ORC["orchestrator/ (298 LOC) - ConversationOrchestrator, AgentRegistry"]
        CAP["capabilities/ (141 LOC) - ToolCall, ToolReply, Porte"]
        ADP["adapters/terminal.py (34 LOC)"]
        AGP["agents/*_plugin.py & agents/ (1091 LOC)"]
        SRV["server/app.py (525 LOC, FastAPI porta 8765)"]
        SDC["sidecars/ (Rust / .NET JSON-RPC)"]
    end

    MAIN -->|"1 top"| UI
    UI -->|"29 import"| UIC
    UI -->|"26 import"| CORE
    UI -->|"7 lazy"| MEM
    MAIN -->|"88 import"| CORE
    MAIN -->|"22 lazy"| ACT
    MAIN -->|"10 import"| RT
    RT -.->|"get_main_module() dinamico"| MAIN
    RT -->|"18 import"| CORE
    RT -->|"2 lazy"| PRV
    RT -->|"1 lazy"| DASH
    ACT -->|"144 import"| CORE
    ACT -->|"8 import"| MEM
    CORE -.->|"9 lazy (inversione)"| ACT
    CORE -.->|"2 lazy (inversione)"| PLG
    CORE <-->|"Ciclo: 9 lazy vs 3 import"| MEM
    PLG -->|"7 top"| CORE
    PLG -->|"3 import"| ACT
    PRV -->|"11 import"| CORE

    ORC --> CAP
    ORC --> KRN
    ORC --> AGP
    AGP --> CAP
    CAP -->|"1 top (inversione)"| PRV
    ADP --> CAP
    ADP --> CORE
    SRV --> CORE
    SDC --> CORE
    CORE -->|"1 top (agent_bus)"| KRN
```

### 2.2 Matrice Quantitativa delle Dipendenze Cross-Layer e Inversioni Rilevate

| Sorgente → Target | Totale Import | Top-Level | Evidenze Principali (`path:line`) | Valutazione Architetturale |
|---|---:|---:|---|---|
| `actions` → `core` | 144 | 107 | `actions/agent_loop.py:8`, `actions/n8n_bridge.py:41-42` | Accettabile se `core` fornisce servizi condivisi, ma `core` funge da "God package" (`180` file). |
| `main` → `core` | 88 | 22 | `main.py:109-149`, `main.py:1313-1520` | `main.py` agisce sia da composition root che da business/runtime controller. |
| `ui` → `ui_components` | 29 | 5 | `ui.py:63-71`, `ui.py:126-135` | Estrazione Phase 3 positiva, ma incompleta (`ui.py` resta `5.028` LOC). |
| `ui` → `core` | 26 | 10 | `ui.py:51-62`, `ui.py:1768` | UI importa logica di browser, panel state, OAuth, viewer3d e metriche HW. |
| `main` → `actions` | 22 | 0 | `main.py:15-35`, `main.py:5484-5503` | Lazy via `__getattr__`/`_lazy()`, ma mantiene coupling nominale con singole azioni. |
| `runtime` → `main` | dinamico | 0 | `runtime/__init__.py:9-17`, `runtime/live_session.py:14`, `runtime/tool_dispatcher.py:12` | **Inversione critica (Service Locator nascosto):** `runtime/` accede a `main.JarvisLive`, `main._lazy`, `main.confirm_gate`. |
| `core` → `actions` | 9 | 0 | `core/accessibility.py:205`, `core/computer_loop.py:750`, `core/plugin_terminal_computer.py:26,39` | **Inversione di dipendenza:** il layer `core` dipende dal layer applicativo `actions`. |
| `core` ↔ `memory` | 9 / 3 | 0 / 1 | `core/plugin_loader.py:27`, `core/intent_router.py:15` vs `memory/memory_manager.py:11`, `memory/config_manager.py:61,172` | **Ciclo bidirezionale:** `memory` importa `core.guardrails` / `core.secret_store` / `core.api_keys` mentre `core` importa `memory`. |
| `core` → `plugins` | 2 | 0 | `core/public_apis_catalog.py:17,36` | **Inversione di dipendenza:** `core` importa `McpStdioClient` da `plugins._gev_mcp_client`. |
| `capabilities` → `providers` | 1 | 1 | `capabilities/providers.py:8` | **Inversione di dipendenza:** il package dei contratti (`capabilities`) importa `providers.base` invece del contrario. |
| `ui` → `memory` | 7 | 0 | `ui.py:167`, `ui.py:4025` | La View legge direttamente config/stato persistente (oltre a leggere `config/api_keys.json` in `ui.py:106-114`). |
| `orchestrator` → `kernel,capabilities,agents` | 6 | 6 | `orchestrator/conversation.py:10-14`, `orchestrator/plugins.py:7-8` | **Boundary pulito:** zero dipendenze verso `main`, `ui`, `core`, `actions`, `runtime`. |

### 2.3 Accoppiamenti Critici e Duplicazioni Funzionali

1. **Frammentazione dei Router e degli Orchestratori (6 implementazioni concorrenti):**
   - `runtime/tool_dispatcher.py` (`926` LOC): dispatch live effettivo di `JarvisLive`, legato a `main.py` e `types.FunctionResponse`.
   - `orchestrator/conversation.py` (`238` LOC): loop conversazionale headless asincrono (`ConversationOrchestrator` + `AgentRegistry`), non collegato a `main.py`.
   - `core/chat_orchestrator.py`: orchestratore chat multi-bot collegato a `JarvisLive` (`main.py:1386`) per `MockChatbot`.
   - `core/agent_bus.py` (`125` LOC): `AgentBus` + `OrchestratorAgent` su `kernel.events.EventBus` (`core/agent_bus.py:11`), abilitato solo dietro `JARVIS_MULTI_AGENT=1` (`docs/ARCHITETTURA.md:106`).
   - `core/task_orchestrator.py` (`311` LOC): `TaskOrchestrator` per task asincroni in background (`writer`, `browser`), istanziato in `main.py:1511`.
   - `core/harness/runtime.py` (`279` LOC): `HarnessRuntime` con `ApprovalPolicy`, checkpoint e tracer, dietro feature flag `JARVIS_HARNESS=0` (`main.py:1427`).
   - Analoga dualità sul routing LLM: `core/brain_router.py` (`134` LOC, Ollama HTTP diretto per chat testuale) vs `providers/engine_pipeline.py` (`1.287` LOC, pipeline STT+LLM+TTS) vs path Gemini Live in `runtime/live_session.py:72-80`.

2. **Superficie HTTP/WebSocket Locale Frammentata e Collisione Porta `8765`:**
   - `core/hud_bridge.py:52` serve l'HUD web + SSE su `127.0.0.1:8765` (`JARVIS_HUD_PORT`).
   - `server/app.py:144` avvia FastAPI headless di default su `127.0.0.1:8765` (`uvicorn.run(app, host="127.0.0.1", port=8765)`): **collisione certa** se avviato insieme all'HUD desktop senza configurazione esterna.
   - `core/ws_server.py:31` ascolta su `127.0.0.1:8766` (`JARVIS_WS_PORT`), mentre `SECURITY.md:25` riporta erroneamente `127.0.0.1:8765`.
   - `core/tool_server.py:25` espone l'endpoint locale per n8n su `127.0.0.1:8767` (`JARVIS_TOOL_SERVER_PORT`).
   - `dashboard/server.py:57-58` ascolta su `8000` (HTTP redirect) e `8001` (HTTPS + AES-256-GCM).
   - `plugins/gev_plugin.py` / `ui.py:73` usa `4173` (`JARVIS_GEV_PORT`).

3. **Degradazione della Sicurezza Architetturale sui Confini Operativi:**
   - `core/plugin_sandbox.py` isola correttamente import, `PYTHONPATH`, variabili d'ambiente (`_ALLOWED_ENV_KEYS`, `core/plugin_sandbox.py:31-43`), chunk I/O e albero processi tramite Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `core/plugin_sandbox.py:107`), ma **gira comunque con i privilegi dell'utente Windows corrente** (`LIMITI.md:12-14`, `SECURITY.md:22`) e gestisce solo `PLUGIN["sandboxed"]=True` per `run()`, non per `extra_tool_declarations` / `run_extra_tool` (`core/plugin_loader.py:182-198`).
   - `core/outcome.py` definisce il contratto anti-allucinazione (`done`/`unverified`/`failed`/`ask`/`started`) e `untrusted`, ma i ~40 tool preesistenti non sono ancora migrati (`LIMITI.md:26-27`).
   - `core/action_loader.py` + `core/plugin_loader.py`: in `TEST_REPORT.md:54` è documentato un rischio di attesa sincrona fino a `690s` (`600 + 60 + 30`) quando il plugin GEV è abilitato e `_build_config()` invoca `get_extra_tool_declarations()`.

### 2.4 Architettura Target Pulita (Allineata a `IMPL-ARCH-001` + Phase 6–8)

L'architettura target non richiede una riscrittura big-bang (esplicitamente vietata in `docs/impl/IMPL-ARCH-001-piattaforma-modulare.md:7`), ma il completamento della convergenza verso uno schema esagonale a dipendenze unidirezionali:

```mermaid
flowchart TD
    subgraph Clients["Adapters Client (Senza Logica di Dominio)"]
        C_QT["ui.py + ui_components/ (PyQt6 Desktop View)"]
        C_HUD["HudBridge (SSE/HTTP 8765)"]
        C_API["server/app.py (FastAPI Headless, porta dedicata es. 8770)"]
        C_DASH["dashboard/server.py (Mobile LAN HTTPS 8001)"]
        C_MCP["core/mcp_server.py + core/tool_server.py (8767)"]
    end

    subgraph Composition["Composition Root Sottile"]
        BOOT["main.py / kernel/bootstrap.py (< 300 LOC)"]
    end

    subgraph AppCore["Application Core & Orchestrazione Headless"]
        KRN_T["kernel/ (Lifecycle, EventBus, RuntimeConfig, Policy Gate)"]
        ORC_T["orchestrator/ (ConversationEngine, ToolPipeline, Task/Agent Routing)"]
        PRV_T["providers/ + GeminiLiveAdapter (implementano capabilities)"]
    end

    subgraph DomainContracts["Contratti Puri (Zero Dipendenze Verso L'Esterno)"]
        CAP_T["capabilities/ (LLM, STT, TTS, Engine, ToolCall, Outcome, PersistencePort, WorkflowPort)"]
    end

    subgraph Infra["Adapters & Plugins"]
        MEM_T["memory/ + core/memory_store.py (PersistenceAdapter)"]
        N8N_T["actions/n8n_bridge.py + core/n8n_outbox.py (WorkflowAdapter)"]
        ACT_T["actions/ + agents/ (Capability-injected, Outcome uniforme)"]
        PLG_T["plugins/ (Sandbox Worker IPC)"]
        SDC_T["sidecars/ (Rust / .NET opzionali)"]
    end

    BOOT --> KRN_T
    BOOT --> ORC_T
    BOOT --> Clients
    Clients --> ORC_T
    ORC_T --> CAP_T
    ORC_T --> KRN_T
    PRV_T --> CAP_T
    MEM_T --> CAP_T
    N8N_T --> CAP_T
    ACT_T --> CAP_T
    PLG_T --> CAP_T
    SDC_T --> KRN_T
```

**Principi di inversione delle dipendenze target:**
- Eliminare `runtime.get_main_module()`: passare a `runtime/` interfacce/contesti espliciti o spostare le funzioni verso `orchestrator/` e `kernel/bootstrap.py`.
- Spostare i Protocol (`LLM`, `STT`, `TTS`, `Engine`, `FunctionCall`) in `capabilities/providers.py` lasciando solo alias di compatibilità in `providers/base.py` (invertendo l'attuale `capabilities/providers.py:8`).
- Spezzare il ciclo `core <-> memory` estraendo `core/guardrails.py` / `core/secret_store.py` / `core/outcome.py` in un modulo base privo di import da `memory/` o `actions/`.
- Unificare il percorso `core/brain_router.py` dentro il sistema `providers/` + `orchestrator/conversation.py`, mantenendo un solo punto di decisione per fallback e budget dei tool.

---

## 3. Valutazione Production Readiness (Decisione GO / NO-GO)

Applicando la rubrica del prompt `Project Evaluation for Production Decision` (CSV Row `524`) sui tre fronti **Tecnico**, **Formale** e **Pratico**:

### 3.1 Scorecard Dimensionale

| Dimensione | Punteggio | Stato | Evidenze Verificate |
|---|---:|:---:|---|
| **1. Stabilità Suite & Gate Automatici** | **5.5 / 10** | ⚠️ | `pytest` esce con codice `1`: 1 failure su `tests/test_audit_remediation.py:205` (`WinError 10053` su `HudBridge` POST `403` in `core/hud_bridge.py:238-239`). `ruff` segnala `824` errori (`00_TELEMETRIA_GROUND_TRUTH.md:430-466`), mentre la CI (`.github/workflows/quality-tests.yml:36`) controlla solo 5 regole. `mypy` non è installato in `.venv` (`00_TELEMETRIA_GROUND_TRUTH.md:555`). |
| **2. Modularità & Manutenibilità** | **4.5 / 10** | ❌ | `main.py` (`5.529` LOC, `974` branch) e `ui.py` (`5.028` LOC, `551` branch) restano accoppiati. `106` import locali non risolti, `10` candidati orfani (`00_TELEMETRIA_GROUND_TRUTH.md:250-296`). `orchestrator/` e `server/` non collegati al runtime principale. |
| **3. Sicurezza, Segreti & Guardrail** | **8.0 / 10** | ✅/⚠️ | Ottima base: DPAPI `SecretStore`, `guardrails.py`, `confirm.py` keyed UI, `plugin_sandbox.py` con Job Object, dashboard HTTPS+AES-GCM (`dashboard/server.py:116-140`), `tool_server.py` loopback+HMAC, redaction estesa. Limite aperto: sandbox gira come utente host (`SECURITY.md:22`), `n8n` e dashboard TLS non provati live (`LIMITI.md:5-18`). |
| **4. Affidabilità & Resilienza Runtime** | **5.5 / 10** | ⚠️ | Presenti `providers/retry.py`, circuit breaker MCP (`1de9761`/`7501a4c`), watchdog FIFO (`runtime/command_queue.py:68-125`), pooling SQLite (`core/memory_store.py:55-85`). Ma presenti `165` `except: pass` in produzione (`00_TELEMETRIA_GROUND_TRUTH.md:221`), collisione porta `8765`, potenziale attesa sincrona GEV `690s` (`TEST_REPORT.md:54`). |
| **5. Governance Documentale & Requisiti** | **4.0 / 10** | ❌ | Coesistono almeno 4 roadmap/specifiche parzialmente sovrapposte (`PIANO_TECNICO_JARVIS.md`, `IMPLEMENTATION.md`, `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, `docs/impl/ROADMAP.md`, `IMPL-ARCH-001`). Drift verificati: `LIMITI.md:23` cita bug `save_screenshot` già risolto (`core/viewer3d.py:49`); `SECURITY.md:25` indica porta `8765` per `ws_server` (`8766`); `readme.md:53` linka `docs/PLUGIN_WEB.md` inesistente. |
| **6. Usabilità & Praticità Operativa** | **5.0 / 10** | ⚠️ | Startup offscreen testato in CI (`test_startup.py`), chat testuale locale/Live verificata in `TEST_REPORT.md:85-95`. Tuttavia `IMPL-000` (`validazione live base`) è aperta con `0` prove live `OK` formalizzate per voce end-to-end, browser M1-M3, audio TTS/STT, GPU reale e n8n reale (`docs/impl/IMPL-000-validazione-live-base.md:136`). |

### 3.2 Valutazione sui Tre Assi (`Project Evaluation for Production Decision`)

1. **Valutazione Tecnica:** La base algoritmica e di sicurezza è solida per un assistente locale, ma il debito architetturale (runtime/orchestratore sdoppiati, `165` blocchi `except: pass`, `1` test di sicurezza rosso su Windows, assenza di type-checking `mypy` eseguito, `368.694` LOC di bundle/dipendenze JS dentro `gods-eye-view-main/`) espone a regressioni silenziose e rende costosa ogni nuova feature.
2. **Valutazione Formale:** Nonostante la presenza del rigoroso protocollo F1–F8 in `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, l'esecuzione reale mostra documenti non sincronizzati tra loro, assenza di chiusura del ciclo `IMPL-000` prima di introdurre nuove meccaniche e disparità tra requisiti (`nvidia-smi` vs NVML in `IMPL-000:28`, Python `3.11` in CI vs `3.13.7` locale).
3. **Valutazione Pratica:** Il progetto è utilizzabile da uno sviluppatore esperto su postazione Windows controllata in modalità testo/HUD, ma **non è pronto per il rilascio in produzione** né per utenti finali non tecnici, finché voce full-duplex, automazione browser/desktop, pipeline locale offline e workflow n8n non supereranno una validazione live tracciata e riproducibile.

### 3.3 Verdetto Finale di Production Readiness

- **Verdetto per Produzione Generale / Distribuzione:** **`NO-GO`**
- **Verdetto per Beta Desktop Locale Single-User (Windows 11):** **`CONDITIONAL-GO`** — subordinato al soddisfacimento obbligatorio dei 3 gate P0 nella **Phase 6** (fix `test_a01_hud_bridge_enforces_ephemeral_token` su Windows, risoluzione collisione porta `8765` + separazione bootstrap, e chiusura formale di `IMPL-000` su hardware reale).

---

## 4. Piano di Sviluppo Strategico (Phase 6, Phase 7, Phase 8)

La Phase 5 è stata completata nel commit `1de9761` (*screen, chrome, python/terminal, web sources, MCP/API health*). Il piano strategico seguente struttura **Phase 6, Phase 7 e Phase 8** in continuità con:
- il ciclo obbligatorio **F1 → F8** di `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:35-133`;
- il registro backlog `000`–`015` (`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:217-257`);
- i milestone architetturali **A4–A6** di `docs/impl/IMPL-ARCH-001-piattaforma-modulare.md:106-116`.

```mermaid
flowchart LR
    P5["Phase 5 DONE (1de9761)"] --> P6A["Phase 6.1: Fix P0 & Gate CI/Porte"]
    P6A --> P6B["Phase 6.2: Disaccoppiamento runtime->main & Cicli"]
    P6B --> P6C["Phase 6.3: Consolidamento Docs & Outcome Uniforme"]
    P6C --> P7A["Phase 7.1: IMPL-000 Live Gate (F7/F8)"]
    P7A --> P7B["Phase 7.2: Wiring Orchestrator + Server Headless (A5)"]
    P7B --> P7C["Phase 7.3: Sprint 1-2 (001-006) & n8n E2E"]
    P7C --> P8A["Phase 8.1: Sprint 3-4 (007-015)"]
    P8A --> P8B["Phase 8.2: Rimozione Adapter Legacy (A6) & Sandbox OS"]
    P8B --> P8C["Phase 8.3: Release Packaging & Production Go/No-Go"]
```

---

### Phase 6 — Stabilizzazione Hardening, Disaccoppiamento Core & Governance (Pre-Beta Gate)

**Obiettivo:** Eliminare i blocchi P0/P1 su stabilità della suite, collisioni di rete, inversioni di dipendenza e drift documentale prima di aprire nuove feature di Sprint 1–4.

| ID Task | Milestone | Dipendenze | File / Sottosistemi Coinvolti | Criterio di Accettazione Osservabile |
|---|---|---|---|---|
| `TASK-6.1` | Fix `WinError 10053` su `HudBridge` POST non autenticato | — | `core/hud_bridge.py:236-265`, `tests/test_audit_remediation.py:177-221` | `pytest tests/test_audit_remediation.py` passa `100%` su Windows 11 (`0` `ConnectionAbortedError`); il client HTTP riceve sempre status `403` leggibile prima della chiusura socket. |
| `TASK-6.2` | Risoluzione collisione porta `8765` e registro porte unico | — | `server/app.py:144`, `core/hud_bridge.py:52`, `core/ws_server.py:31`, `core/tool_server.py:25`, `SECURITY.md:25` | `server/app.py` spostato su porta dedicata (es. `8770`, configurabile via `JARVIS_SERVER_PORT`); tabella porte univoca documentata e testata in avvio parallelo senza `Address already in use`. |
| `TASK-6.3` | Eliminazione ciclo `core <-> memory` e inversione `capabilities -> providers` | `TASK-6.1` | `capabilities/providers.py:8`, `providers/base.py`, `memory/memory_manager.py:11`, `memory/config_manager.py:61`, `core/plugin_loader.py:27` | Check AST import graph automatico in test: `0` archi `capabilities -> providers`, `0` cicli `core <-> memory`, `0` nuovi archi `core -> actions/plugins`. |
| `TASK-6.4` | Rimozione del Service Locator `runtime.get_main_module()` | `TASK-6.3` | `runtime/__init__.py`, `runtime/live_session.py`, `runtime/tool_dispatcher.py`, `main.py` | `runtime/` riceve un protocollo di contesto tipizzato (`SessionContext` / dipendenze esplicite); nessuna chiamata a `sys.modules.get("main")`. |
| `TASK-6.5` | Mitigazione attesa sincrona GEV (`690s`) e triage `except: pass` critici | `TASK-6.4` | `plugins/gev_plugin.py`, `core/plugin_loader.py:209`, `main.py`, `actions/` | La costruzione della config Live non resta bloccata in modo sincrono oltre `2s` se GEV sta ancora installando `node_modules`; almeno i top-30 `except Exception: pass` su I/O, rete e subprocess sostituiti da logging strutturato o eccezioni tipizzate. |
| `TASK-6.6` | Allineamento CI/Tooling (`mypy`, `ruff`, matrice Python `3.11`/`3.13`) e bonifica Docs | `TASK-6.1` | `.github/workflows/quality-tests.yml`, `pyproject.toml`, `LIMITI.md`, `PROGRESS.md`, `readme.md` | `mypy` presente nelle dev deps ed eseguito in CI almeno su `kernel/`, `orchestrator/`, `capabilities/`, `adapters/`, `providers/`; errori Ruff ridotti sotto soglia concordata (es. fix automatico dei `504` fixable); documento indice unico che sostituisce o archivia i duplicati obsoleti e rimuove il link rotto `docs/PLUGIN_WEB.md`. |

**Checklist Esecutiva Phase 6 (System Architect):**
- [ ] `TASK-6.1`: Drenare/chiudere in sicurezza la richiesta non autorizzata in `core/hud_bridge.py` (`F1→F8`) e verificare con `pytest -q` verde su Windows.
- [ ] `TASK-6.2`: Disambiguare la porta di default di `server/app.py` rispetto a `HudBridge` (`8765`) e aggiornare `SECURITY.md`.
- [ ] `TASK-6.3`: Aggiungere test automatico di architettura (`tests/test_architecture_boundaries.py`) che blocchi in CI cicli e inversioni di layer.
- [ ] `TASK-6.4`: Introdurre `SessionRuntimeDeps` (Protocol) tra `main.py` e `runtime/*` eliminando `get_main_module()`.
- [ ] `TASK-6.5`: Rendere asincrono/non-bloccante l'aggiornamento extra-tool di GEV e censire/bonificare i `silent_except_pass` ad alto rischio.
- [ ] `TASK-6.6`: Abilitare `mypy` in `.venv` e CI, eseguire `ruff check --fix` controllato per i `504` fixable, riconciliare `LIMITI.md` (`save_screenshot`), `SECURITY.md`, `readme.md` e designare una sola fonte di verità per il backlog.

---

### Phase 7 — Unificazione Orchestrazione, Client & Convalida Live End-to-End (F1–F8)

**Obiettivo:** Dare esecuzione reale al ciclo F1–F8 di `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`, chiudendo `IMPL-000` (Sprint 0), collegando `orchestrator/` al runtime reale (Milestone A5 di `IMPL-ARCH-001`) e completando gli Sprint 1–2 (`001`–`006`) + integrazione `n8n` reale.

| ID Task | Milestone | Dipendenze | Ciclo F1–F8 & Rif. | Criterio di Accettazione Osservabile |
|---|---|---|---|---|
| `TASK-7.1` | Chiusura **IMPL-000** (Sprint 0: Voce, Browser M1-M3, GPU NVML) | `TASK-6.1`, `TASK-6.5` | `F6 → F7 → F8` (`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:240-241`) | Tutte le 8 prove in `IMPL-000` registrate con evidenza reale (`OK` o anomalia aperta con RCA); recap firmato in `docs/impl/IMPL-000-validazione-live-base.md`. |
| `TASK-7.2` | Collegamento `orchestrator/conversation.py` come motore testuale unificato (con `ActionAuthorizer` reale su `core/confirm.py`) | `TASK-6.3`, `TASK-6.4` | Milestone A5 (`IMPL-ARCH-001:163-168`) | Chat testuale `ui.py`, `HudBridge`, `ws_server.py` e `server/app.py` invocano lo stesso `ConversationOrchestrator` con `AgentRegistry` e policy unificata; `core/brain_router.py` assorbito in `providers/`/`orchestrator/`. |
| `TASK-7.3` | Migrazione uniforme a `core/outcome.py` dei 40 tool preesistenti + `ToolRouter` | `TASK-7.2` | `LIMITI.md:26-27`, `A3/A5` | 100% dei tool in `actions/` restituisce o è adattato al confine a `done`/`unverified`/`failed`/`ask`/`started`; zero falsi successi da `Popen`/`os.startfile`. |
| `TASK-7.4` | **Sprint 1 (`001` Memoria persistente, `002` Screenshot + avvio app)** | `TASK-7.1` | `F1 → F8` per `001`, `002` | CRUD `remember`/`recall`/`forget` con test su dati reali isolati + `take_screenshot`/`launch_app` validati live e recap firmati. |
| `TASK-7.5` | **Sprint 2 (`003` Promemoria/timer/note, `004` Meteo/RSS, `005` Auto-riassunto, `006` YouTube)** | `TASK-7.4` | `F1 → F8` per `003`–`006` | Ogni meccanica ha il proprio `IMPL-003..006.md`, gate F4 `GO`, test F6 verdi e convalida live F7 registrata. |
| `TASK-7.6` | Validazione E2E `n8n` Cloud + `OutboxPoller` + `Dashboard` HTTPS su LAN | `TASK-7.1` | `LIMITI.md:5-18` | Export workflow `echo` + workflow reali da `jarvis9090.app.n8n.cloud`; test E2E autenticato con `call_workflow` e ricezione outbox sull'HUD; apertura Dashboard su `https://<lan-ip>:8001` da dispositivo reale. |

**Percorso Critico (Critical Path) Phase 6 → Phase 7:**
`TASK-6.1 (Fix pytest HUD)` → `TASK-6.3 / TASK-6.4 (Rottura cicli & runtime->main)` → `TASK-7.1 (Validazione Live IMPL-000)` → `TASK-7.2 (Unificazione Orchestrator)` → `TASK-7.4 / TASK-7.5 (Sprint 1–2)`.

---

### Phase 8 — Productionization, Hardening OS, Backlog Avanzato & Release

**Obiettivo:** Completare Sprint 3–4 (`007`–`015`), dismettere gli adapter legacy (`A6` di `IMPL-ARCH-001`), elevare l'isolamento della sandbox e preparare il packaging ripetibile per utenti finali.

| ID Task | Milestone | Dipendenze | Rif. | Criterio di Accettazione Osservabile |
|---|---|---|---|---|
| `TASK-8.1` | **Sprint 3 (`007` System/Processi, `008` Visione, `009` OCR+Traduzione, `010` Cerca file)** | `TASK-7.5` | `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:249-250` | Tutte e 4 le meccaniche chiuse con ciclo F1–F8; `kill_process` verificato dietro conferma keyed + blacklist; ricerca file rispettosa di `config/rag_allowlist.json`. |
| `TASK-8.2` | **Sprint 4 (`011` Wake word, `012` Routine, `013` Secondo cervello opt-in, `014` Snake)** | `TASK-8.1` | `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:252-253` | Wake word locale senza auto-trigger sul TTS di Jarvis; routine sequenziali con stop-on-error e guardrail; diario opt-in escludente domini sensibili; benchmark latenza Snake registrato. |
| `TASK-8.3` | **Trasversale (`015` Fallback LLM locale Ollama + Voice Pipeline STT/TTS end-to-end)** | `TASK-7.2` | `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:255-256`, `LIMITI.md:10-11` | Conversazione vocale completa offline (`Whisper` + `Ollama` + `Piper`) validata con microfono reale; benchmark TTFT e handoff automatico senza perdita di stato. |
| `TASK-8.4` | **Hardening OS Sandbox & Confini di Sicurezza** | `TASK-7.3` | `LIMITI.md:12-14`, `SECURITY.md:22` | Esecuzione plugin sandboxed con token/integrity level ristretto su Windows (Low Integrity / AppContainer opzionale o job object con limitazioni rete/FS); copertura estesa anche a `extra_tool_declarations`/`run_extra_tool`. |
| `TASK-8.5` | **Decommissioning Adapter Legacy (Milestone A6) & Scorporo `ui.py` / `main.py`** | `TASK-7.2`, `TASK-8.3` | `IMPL-ARCH-001:170-175` | `main.py` ridotto a `< 500` LOC (solo CLI, composition root e signal handling); `ui.py` ridotto sotto `1.500` LOC con tutti i pannelli delegati a `ui_components/`; rimozione moduli orfani confermati (`core/safe_calculator.py`, `core/installer.py`, ecc. o integrazione esplicita). |
| `TASK-8.6` | **Release Engineering, Osservabilità & Go/No-Go Finale** | `TASK-8.1`–`TASK-8.5` | `pyproject.toml`, `.github/workflows/` | Installer/launcher riproducibile su Windows 10/11 (Python `3.11`/`3.13` certificato); telemetry OpenTelemetry/JSONL verificata; suite CI verde al 100% inclusi smoke test offscreen e audit dipendenze; riesame formale `Project Evaluation for Production Decision` → `GO`. |

---

## 5. Gestione Rischi (Tecnici, Operativi e Organizzativi)

| ID Rischio | Categoria | Descrizione | Probabilità / Impatto | Mitigazione Pianificata |
|---|---|---|---|---|
| **RSK-01** | Tecnico | Introdurre `ConversationOrchestrator` nel path Live audio/voce rompe barge-in, lip-sync, self-echo guard o session resumption (`providers/base.py:30-43`, `main.py:1270-1285`). | Alta / Critico | **Strangler Fig Pattern:** migrare prima i canali testuali (`ui.py` chat, `HudBridge`, `ws_server`, `server/app.py`) in `TASK-7.2`; lasciare il socket Gemini Live / `PipelineEngine` invariato dietro adapter fino a `TASK-8.3` con characterization test obbligatori. |
| **RSK-02** | Tecnico | Abilitare `mypy` e `ruff` strict di colpo blocca la CI con centinaia di falsi positivi legacy (`824` errori Ruff attuali). | Alta / Medio | Adozione progressiva per directory (`kernel/`, `orchestrator/`, `capabilities/`, `adapters/`, `providers/` in strict mode subito; `core/`, `actions/`, `ui.py` con baseline ratchet). |
| **RSK-03** | Operativo | Dipendenza da risorse esterne non controllabili (API Gemini quota/503 come in `TEST_REPORT.md:75`, istanza `jarvis9090.app.n8n.cloud`, driver audio MME/PortAudio, Tesseract binario). | Media / Alto | Mantenere degradazione esplicita via `outcome.unverified`/`failed`, fallback ladder testuale/locale (`015`) e checklist manuale separata dalla suite CI automatica. |
| **RSK-04** | Sicurezza | Plugin di terze parti o `extra_tool` eseguiti in-process (`PLUGIN["sandboxed"]=False` o `run_extra_tool` in `core/plugin_loader.py:182`) accedono a memoria processo ed env del runtime. | Media / Critico | Default deny per `sandboxed=False` sui plugin non firmati/non core; estendere l'IPC JSON di `core/plugin_sandbox.py` anche a `extra_tool_declarations` e applicare Low Integrity Token Windows in `TASK-8.4`. |
| **RSK-05** | Organizzativo | Drift continuo tra i 5 documenti di piano (`ROADMAP.md`, `MASTER.md`, `IMPLEMENTATION.md`, `PIANO_TECNICO_JARVIS.md`, `IMPL-ARCH-001.md`) che porta agenti o sviluppatori a duplicare moduli o testare meccaniche obsolete. | Alta / Medio | Consolidare in `TASK-6.6` un unico registro di avanzamento canonico e marcare i documenti storici come `ARCHIVED / HISTORICAL SNAPSHOT`. |

---

## 6. Sezione `DA VALIDARE LIVE`

Le seguenti verifiche **non possono essere certificate** tramite analisi statica o suite di test mockati e richiedono esecuzione presidiata su postazione target Windows 11 con hardware, GUI e credenziali reali:

| Area | Elemento `DA VALIDARE LIVE` | Prerequisiti Necessari | Riferimento |
|---|---|---|---|
| **Voce & Audio Full-Duplex** | Connessione reale Gemini Live (`models/gemini-2.5-flash-native-audio-preview-12-2025`), cattura microfono, output MME/PortAudio, self-echo guard, barge-in e arbitraggio screen-reader (`_page_reader_audio_sig`). | Microfono/casse funzionanti, API key Gemini valida, sessione desktop avviata. | `docs/impl/IMPL-000-validazione-live-base.md:37,108-111`, `OPEN_QUESTIONS.md:20-48` |
| **Pipeline Vocale Locale Offline** | Conversazione end-to-end `Whisper STT` + `Ollama (qwen2.5:7b)` + `Piper TTS` con latenza TTFT misurata e tool dispatch. | Modelli scaricati, daemon Ollama attivo, microfono reale. | `LIMITI.md:10-11`, `.github/workflows/quality-tests.yml:65-95` |
| **GUI PyQt6 / WebEngine / GEV / 3D** | Rendering HUD WebEngine (`core/jarvis_hud.html`), navigazione M1 (`back/forward/reload`), interazione M2 (`Snake` / `isTrusted=false`), rendering 3D + `save_screenshot`, cold-start GEV con `npm ci` e assenza di freeze nel `_build_config()`. | Display desktop attivo (non `offscreen`), GPU/OpenGL, Node.js, rete. | `docs/impl/IMPL-000-validazione-live-base.md:107-109`, `TEST_REPORT.md:54-69` |
| **Screen Reader & OCR Reale** | Lettura fluida `pyttsx3` senza blocco GUI, hotkey globali `Ctrl+Alt+R` / `Ctrl+Alt+S` (`JARVIS_ACCESSIBILITY_HOTKEYS=1`), OCR locale con binario nativo Tesseract. | Eseguibile Windows Tesseract installato, driver audio attivo. | `PIANO_TECNICO_JARVIS.md:59,72,244`, `OPEN_QUESTIONS.md:99-115` |
| **GPU & Telemetria Hardware Reale** | Rilevamento carico GPU via `pynvml`/NVML (`actions/system_monitor.py`) e `nvidia-smi` (`core/hud_bridge.py`) sotto carico applicativo reale. | GPU NVIDIA fisica e driver installati. | `docs/impl/IMPL-000-validazione-live-base.md:28,41,112` |
| **n8n Cloud Bridge & Outbox** | Esecuzione `call_workflow` e polling `OutboxPoller` contro l'istanza reale `jarvis9090.app.n8n.cloud` (export JSON dei workflow reali non presente nel repo). | `config/n8n.json`, token DPAPI `n8n:webhook`, istanza n8n Cloud attiva. | `LIMITI.md:5-9`, `actions/n8n_bridge.py:12-27` |
| **Dashboard HTTPS + AES-GCM** | Handshake TLS con certificato self-signed, pairing QR/PIN da smartphone su LAN e invio comando cifrato end-to-end. | Rete locale LAN, browser reale / smartphone, permessi firewall Windows. | `LIMITI.md:17-18`, `dashboard/server.py:146-150` |
| **Sidecar Nativi Rust / .NET** | Compilazione e avvio effettivo di `sidecars/rust` e `sidecars/dotnet` con scambio JSON-RPC v1 su Windows. | Toolchain `cargo`/`rustc` e `.NET SDK` installati. | `sidecars/smoke.py:24-79`, `pyproject.toml:151` |

---

## 7. Raccomandazioni Prioritarie per il Master Report

1. **[P0 — Immediato] Ripristinare il 100% di pass rate in `pytest` su Windows:** correggere la gestione del socket/body sul rifiuto `403` in `core/hud_bridge.py:238-239` che causa `WinError 10053` in `tests/test_audit_remediation.py:205`.
2. **[P0 — Immediato] Chiudere il gate `IMPL-000` prima di nuove feature:** eseguire e verbalizzare in `docs/impl/IMPL-000-validazione-live-base.md` la sessione di convalida live (voce, browser M1-M3, audio, GPU) per trasformare il verdetto da `NO-GO` a `CONDITIONAL-GO` beta.
3. **[P0/P1 — Phase 6] Disaccoppiare il runtime dall'entry-point e risolvere la collisione porta `8765`:** spostare `server/app.py` su porta dedicata, eliminare `runtime.get_main_module()` (`runtime/__init__.py:9-17`), rompere i cicli `core <-> memory` e `capabilities -> providers`, e introdurre un architecture test automatico in CI.
4. **[P1 — Phase 6/7] Unificare il Piano di Lavoro e i Router:** eleggere un solo registro di stato canonico (archiviando i file duplicati obsoleti), integrare `core/brain_router.py` nel layer `providers/` + `orchestrator/conversation.py` e completare la migrazione di tutti i tool a `core/outcome.py`.
5. **[P1/P2 — Phase 6/8] Rafforzare Quality Gates e Confine OS:** aggiungere `mypy` in `.venv` e CI, eseguire il cleanup dei `504` warning Ruff auto-fixable, bonificare i `165` `except: pass` su percorsi critici I/O/rete, eliminare l'attesa sincrona GEV durante `_build_config()`, ed estendere la sandbox plugin con restrizione di integrità OS in Phase 8.
