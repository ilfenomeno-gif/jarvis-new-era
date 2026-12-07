# 06 — Visionario, Critico Costruttivo, `/goal` & Brainstorming R3 — JARVIS VII (`2026-12-06`)

- **Data**: `2026-12-06`
- **Branch / HEAD**: `feat/goal-complete-audit-remediation` @ `6a8b05c` (`fix(audio,context): use real-time sounddevice callback playback, fix 50ms premature flush, add calendar backoff`)
- **Working tree osservata**: `M memory/learned_patterns.json`, `m my-prompt-library/prompts.chat` (preesistenti, intatte)
- **Ruolo / Prospettiva**: Milestone **M4 — Visionary (`visionario`), Constructive Critic (`criticare in modo costruttivo`), `/goal` & Brainstorming `R3`** (`teamwork_implementer`)
- **Metodo di verifica**: Ispezione diretta read-only dei sorgenti live (`6a8b05c`), file di configurazione/policy (`core/prompt.txt`, `regole e vincoli/regole e vincoli.md`, `soul.md`, `prompts/copilot_prompt.md`, `config/*.yaml`), telemetria ground-truth di `BASELINE_TELEMETRY.md` e `00_TELEMETRIA_E_REA_2026-12-06.md` (`EV-M0-01..07`, `UNK-M0-01..07`), più estrazione diretta dei `12` prompt target da `my-prompt-library/prompts.csv` e dei template `quality-check.prompt.yml`, `improve-prompt.prompt.yml` e `skill-lookup/SKILL.md`. Zero modifiche a codice di produzione, test, policy o segreti.

---

## 1. Tabella Mappatura Prompt `my-prompt-library` Applicati

| `CSV Row` / Fonte | `act` / Nome | `for_devs` | `type` | Prospettiva | Criteri Estratti & Applicati |
|---:|---|---|---|---|---|
| `[1921]` | `AI Agent Architect — Design Production-Ready Agents in 15 Steps` | `FALSE` | `STRUCTURED` | Visionary | Separazione deterministico vs LLM (`Step 2`), state/memory (`Step 5`), loop con verifiche (`Steps 6-7`), retry/fallback (`Step 8`), stop/rate limit (`Step 9`), HITL (`Step 10`), telemetria (`Step 11`), error-driven self-improvement (`Step 12`), readiness MVP/STABLE/PRO. |
| `[1428]` | `Deep Research Agent Role` | `FALSE` | `TEXT` | Visionary | Investigazione multi-hop con task ID tracciabili, distinzione esplicita fatto/interpretazione/gap, catene di evidenza citate (`path:line`), valutazione credibilità delle fonti e confidence esplicita. |
| `[2594]` | `Event-Driven Architecture taste` | `TRUE` | `TEXT` | Visionary | Eventi al passato con schema versionato (`event_id`, `type`, `version`, `correlation_id`, `causation_id`), consumer idempotenti (`at-least-once`), transactional outbox su SQLite, DLQ + alert su lag, separazione comandi/eventi e saga compensative. |
| `[1434]` | `Apple-Level UI System Designer (2026 Standard)` | `FALSE` | `TEXT` | Visionary | Chiarezza sopra decorazione, gerarchia tipografica rigorosa, palette neutral-first con accenti puramente funzionali, spaziatura coerente, unificazione dei componenti e stati interattivi discreti. |
| `[2637]` | `LLM Application taste` | `TRUE` | `TEXT` | Visionary | Prompt versionati come codice (non monoliti inline), eval set derivato da input reali, output strutturati con schema validation, thin provider gateway, budget/step/timeout rigidi, dati esterni `untrusted`, logging redacted con token/latenza/costo. |
| `[1838]` | `Parallel Agents With Goal` | `FALSE` | `TEXT` | `/goal` | Decomposizione in obiettivo North Star e sub-goal paralleli indipendenti con exit criteria misurabili, KPI numerici (baseline → target), dipendenze e sintesi verso il prossimo goal a massima leva. |
| `[1284]` | `Critical Thinking (DeepThink)` | `FALSE` | `TEXT` | Constructive Critic | First principles, Red Team / Blue Team (`The Incinerator` vs `The Architect`), ricerca attiva di contro-evidenze, second-order thinking ("and then what?"), abbandono della compiacenza a favore della verità tecnica. |
| `[1868]` | `devil adv` | `FALSE` | `TEXT` | Constructive Critic | Steelman obbligatorio della tesi originale ("What this gets right") seguito da contro-argomentazioni fattuali, anticipazione delle obiezioni e isolamento del disaccordo assiomatico di fondo. |
| `[2247]` | `PRD Critic for Early-Stage Startups` | `FALSE` | `TEXT` | Constructive Critic | Stress-test su scope honesty (dove si nasconde lo scope creep), metriche reali vs vanity metrics, dipendenze bloccanti e *decision readiness* applicati a `prompts/copilot_prompt.md` Fasi 1–10. |
| `[1415]` | `Code Review Agent Role` | `TRUE` | `TEXT` | Constructive Critic | Audit strutturale su complessità, separazione dei ruoli, race/async trap, bug di contratto e pattern di gestione errori (`silent_except_pass`). |
| `[2593]` | `Code Review taste` | `TRUE` | `TEXT` | Constructive Critic | Verifica dei path di errore/timeout/retry (non solo happy path), valutazione costo/manutenzione delle dipendenze (`3.53 GB` library + orphan bundles), automazione lint in CI invece di debito nascosto. |
| `[3252]` | `Quant Tools Repository & Gap Audit` | `TRUE` | `TEXT` | Constructive Critic | Disciplina gap audit: mappa reale branch/commit, tracciamento dal trigger entry-point al confine di persistenza/esecuzione, confronto README/docs/policy contro il codice vivo, verifica rigorosa dell'evidenza attribuita ai gate. |
| `quality-check.prompt.yml` | `Quality Check` (`prompts.chat`) | — | `YAML` | Meta-Critic | Valutazione conservativa su `NOT_ENGLISH`, `LOW_QUALITY`, `NOT_LLM_INSTRUCTION` con soglia `confidence >= 0.85` e regressione basata su `testData`. |
| `improve-prompt.prompt.yml` | `improve-prompt` (`prompts.chat`) | — | `YAML` | Meta-Critic | Audit dei 7 pilastri di prompt engineering: Role, Context, Task Clarity, Constraints, Output Format, Examples, `${variable}` modularity senza tradire l'intento originale. |
| `SKILL.md` (`skill-lookup`) | `skill-lookup` (`prompts.chat`) | — | Skill | Visionary / R3 | Discovery e riuso dinamico di skill strutturate (`search_skills` / `get_skill`) invece di duplicare prompt ad-hoc o asset statici monolitici. |

---

## 2. Prospettiva 5: Visionary (`visionario`) — Blueprint JARVIS VIII / Mark-LIX+

Applicando `[1921]`, `[1428]`, `[2594]`, `[1434]`, `[2637]` e `skill-lookup/SKILL.md` allo stato live `6a8b05c`, la traiettoria naturale da JARVIS VII ("monolite desktop ricco di moduli incrementali") a **JARVIS VIII / Mark-LIX+** richiede di smettere di aggiungere feature laterali e convertire i componenti migliori già costruiti in una **piattaforma unificata a 5 pilastri**.

### 2.1 Event-Driven Core Reale (`[2594]`)
Oggi coesistono almeno tre meccanismi di eventi scollegati: `kernel/events.py` (`EventBus`), `core/hud_bridge.py:219-254` (SSE HTTP push su `:8765`), segnali PyQt (`ui.py:1104-1154`, oltre 45 `pyqtSignal`), più `core/diagnostic_events.py:62-100` (JSONL locale).
- **Visione JARVIS VIII**: Un solo `EventEnvelope` versionato (`event_id`, `type` al passato es. `VoiceTurnFinalized.v1`, `version`, `ts_utc`, `correlation_id`, `causation_id`, `source`) che attraversa tre trasporti senza traduzioni ad-hoc:
  1. **In-process bus** (`kernel/events.py`) con *transactional outbox* su `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` (`MemoryStore`, `core/memory_store.py:74`) per i comandi/task durevoli.
  2. **UI projection stream**: un adattatore unico verso Qt (`MainWindow`) e verso `server/app.py` (SSE/WS), eliminando il ponte parallelo ridondante tra `HudBridge` (`:8765`), `ws_server` (`:8766`) e `dashboard/server.py` (`:8000/8001`).
  3. **Idempotenza & DLQ**: ogni handler di azione o workflow espone una `idempotency_key` (`correlation_id + step_id`) e instrada i messaggi avvelenati in una tabella SQLite `dead_letter_events` con metriche di lag.

### 2.2 LLM Application Engineering & Governance (`[2637]`)
Oggi `core/prompt.txt` (`323` righe, `32.4 KB`) è un prompt monolitico statico e `config/llm_policy.yaml:26-28` disabilita i tetti di spesa (`max_tokens_session: 0`, `max_cost_day: 0`), mentre `tests/eval/harness_suite.yaml` contiene solo 3 casi giocattolo (`exact-match`, `contains-match`, `truthy-result`).
- **Visione JARVIS VIII**:
  1. **Prompts-as-Code modulari**: spezzare `core/prompt.txt` in prompt YAML versionati per modalità (`voice_fast.prompt.yml`, `intellectual_research.prompt.yml`, `fables_world.prompt.yml`, `cua_desktop.prompt.yml`), con `modelParameters`, schema JSON di risposta e `testData` integrati sul modello di `my-prompt-library/src/lib/ai/*.prompt.yml`.
  2. **Thin Provider Gateway**: instradare tutte le chiamate Gemini / Ollama / OpenAI-compat / DeepSeek attraverso `capabilities/providers.py` + `providers/engine_pipeline.py` con budget token/costo reali non nulli, cache dei prompt di sistema stabili e routing *small-first* (Qwen locale per classificazione/estrazione a `temperature <= 0.2`, Gemini/Smart tier solo su task complessi).
  3. **Eval Flywheel continuo**: alimentare `tests/eval/harness_suite.yaml` con casi reali anonimizzati derivati dai fallimenti in sessione (es. false tool calls, violazioni `untrusted`, stime sbagliate di `outcome.py`) e bloccare ogni cambio di prompt/modello se la suite eval regredisce.

### 2.3 Apple-Level UI System: Mark-LIX Deck Unificato (`[1434]`)
L'analisi live conta **5 stack UI concorrenti** più un bundle React orfano (`jarvis-hud-react/dist` senza `src/`): `ui.py` (`HudCanvas` `639` LOC + `MainWindow` `3,669` LOC), `ui_components/native_hud.py` (`2,325` LOC), `ui_components/mark58_deck.py` (`1,209` LOC), `ui_components/hybrid_center.py` (`1,446` LOC HTML5 canvas), `core/jarvis_hud.html` + `dashboard/server.py` (`1,198` LOC).
- **Visione Mark-LIX (`[1434]`)**:
  1. **Un solo linguaggio visivo funzionale**: consolidare `M58` (`ui_components/mark58_deck.py:39-55`) come unico design system (`surface`, `panel`, `accent_primary`, `status_listening/speaking/error`), riducendo il rumore cromatico simultaneo (oggi si sovrappongono ciano `#00d4ff`, ambra `#ffb547`, oro rame PCB `#f59e11`, verde `#00ff88` e rosso `#ff3366` su più canvas animati in parallelo).
  2. **Gerarchia a 3 livelli (Top-to-Bottom)**: (a) *Command & Voice Focus Bar* (stato live, transcript, micro-conferma HITL inline); (b) *Single Primary Stage* (o Telemetry Deck, o Lab IDE, o 3D/GEV Viewport — mai due canvas 60fps sovrapposti); (c) *Collapsible Diagnostic Rail* silenziosa in *Quiet/Focus Mode* (`regole e vincoli.md:56`).
  3. **Zero HTML inline in Python**: sostituire `build_hybrid_center_html` (`ui_components/hybrid_center.py:33`, `1,233` LOC di f-string HTML/JS dentro Python) con un asset web statico versionato (o widget QPainter nativo unificato) e rimuovere `jarvis-hud-react/` (`106.86 MB` morti).

### 2.4 Architettura Agenti Production-Ready in 15 Step (`[1921]`)
Applicando la griglia a 3 livelli di `[1921]` all'ecosistema agentico di JARVIS (`core/multi_agent_brain.py`, `core/agent_bus.py`, `core/intellectual_core.py`, `core/agent_os.py`):
- **MVP (attuale + consolidamento H1)**: flusso vocale/testuale single-brain con `core/outcome.py`, `ToolRouter` deterministico (`core/tool_router.py`), `AgentOS` policy gate (`core/agent_os.py`) e fallback locale Ollama.
- **STABLE (target JARVIS VII.5 / H2-H3)**: `MultifunctionalBrain` (`core/multi_agent_brain.py:243`) diventa l'*unico* orchestratore DAG multi-agente (assorbendo `OrchestratorAgent` e `kernel/dag.py`), collegato al `MemoryStore` SQLite (`workflows.sqlite3`) con checkpoint per step, budget massimo per run (`max_steps`, `max_tokens_run > 0`), validazione schema post-step e approvazione HITL unificata via `AgentOS` + `confirm.py`.
- **PRO (target JARVIS VIII / H4)**: loop autonomo di *safe self-improvement* (`Step 12` di `[1921]`): i pattern d'errore anonimizzati raccolti da `diagnostic_events.py` e `BrainMemoryStore` (`memory/brain_metrics.json`) generano proposte di nuovi casi in `tests/eval/harness_suite.yaml` e pesi di routing per ruolo, **mai** modifiche automatiche alle policy di sicurezza o a `regole e vincoli.md`.

### 2.5 Trasformare `my-prompt-library` da `3.53 GB` di Zavorra a Capability & Eval Engine (`SKILL.md`)
Oggi `my-prompt-library/` occupa **`3.53 GB` su disco** (`00_TELEMETRIA_E_REA_2026-12-06.md` §2.5D: include `.git/objects/pack` da `970.05 MB`, doppi `node_modules/` con `@next/swc` x2 e 6 Prisma engines, più PDF/MP4) pur essendo usato solo come archivio passivo.
- **Visione**:
  1. **Indicizzazione leggera (~5–15 MB)**: estrarre un indice SQLite FTS5 locale (`prompts_index.sqlite3`, generato offline da `prompts.csv` = `3,259` righe + `plugins/claude/prompts.chat/skills/*/SKILL.md`) interrogabile dal `ToolRouter` / `IntellectualCore` via tool `prompt_lookup` / `skill_lookup` (stile `skill-lookup/SKILL.md:10-40`).
  2. **Riuso attivo dei classificatori/valutatori**: adottare il pattern di `quality-check.prompt.yml` (soglia `confidence >= 0.85`, false-positive conservative, `testData`) e `improve-prompt.prompt.yml` come skill interna per validare le bozze prodotte da `core/intellectual_core.py` prima del handoff a Copilot (`core/copilot_bridge.py`).
  3. **Scorporo fisico del submodule pesante**: spostare il clone completo `my-prompt-library` fuori dal runtime checkout (o in sparse-checkout senza `public/book-pdf`, `animation.mp4`, `node_modules` e pack completo), recuperando **>3.4 GB** di footprint.

---

## 3. Prospettiva 8: Constructive Critic (`criticare in modo costruttivo`)

Applicando `[1868]` (*devil adv* — Steelman prima della critica), `[1284]` (*DeepThink* — Red Team vs Blue Team), `[2247]` (*PRD Critic*), `[1415]` / `[2593]` (*Code Review*) e `[3252]` (*Gap Audit*).

### 3.1 Steelman: Cosa Funziona Davvero Bene in JARVIS VII (`OBSERVED`)
Prima di attaccare i difetti, la critica onesta riconosce i risultati ingegneristici solidi già presenti nel codice live `6a8b05c`:
1. **Onestà semantica dei tool (`core/outcome.py:1-250`)**: il design a 5 stati (`done`, `unverified`, `failed`, `ask`, `started`) con parametri positional-only (`/`) e wrapper `untrusted(source, content)` anti-prompt-injection con escaping di `<<<END UNTRUSTED>>>` (`core/outcome.py:226-229`) è pragmatico, lucido e guidato da incidenti reali documentati nel codice.
2. **Difesa a strati sul confine OS (`core/guardrails.py`, `core/terminal_guard.py`, `core/plugin_sandbox.py`, `core/secret_store.py`, `core/agent_os.py`)**:
   - `SecretStore` (`core/secret_store.py:31-108`) cifra con **Windows DPAPI** (`CryptProtectData`) senza fallback in chiaro e salva atomicamente (`mkstemp` + `fsync` + `os.replace`).
   - `core/plugin_sandbox.py:61-130` isola i plugin in sub-processo con ambiente ripulito (`_ALLOWED_ENV_KEYS`), lettori chunkati anti-OOM e **Windows Job Object** (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | ACTIVE_PROCESS | JOB_MEMORY`).
   - `TerminalGuard` (`core/terminal_guard.py:73-160`) è *fail-closed* su YAML di policy e usa `shlex` + controllo operatori shell.
   - `AgentOS` (`core/agent_os.py:89-132`) media rate-limit, deny-list azioni e grant temporizzati per PID (`cua_driver.py:153-160`).
3. **Pipeline audio/barge-in disaccoppiata (`runtime/audio_io.py`, `core/voice_pipeline.py`, `core/echo.py`)**: l'uso di callback `sounddevice.RawOutputStream` real-time (`runtime/audio_io.py:715-765`), `AdaptiveJitterBuffer` auto-calibrante (`core/voice_pipeline.py:23-160`) ed `EchoGuard` a sottrazione spettrale di bande logaritmiche (`core/echo.py:98-312`) affronta il problema reale dell'eco WASAPI con matematica leggera e lock granulari.
4. **Orchestratore DAG con Blackboard (`core/multi_agent_brain.py:63-395`)**: `SharedBlackboard` thread-safe, `BrainMemoryStore` persistente e validazione topologica di Kahn (`_validate_dag`, linee 266-300) sono ben progettati e testati.
5. **Ottimizzazione UI mirata (`ui_components/mark58_deck.py:143-200`) e Copertura Test**: caching `QPixmap` del layer statico con invalidazione a chiave e pausa timer su `hideEvent` (`mark58_deck.py:182-194`); suite non-live con **`2,699` test passati e `0` `IC01` cicli di importazione a import-time** (`00_TELEMETRIA_E_REA_2026-12-06.md` §2.1, §2.5C).

---

### 3.2 Devil's Advocate & Findings Critici (`CRITIC-01` .. `CRITIC-11`)

> **Posizione originale implicita del repo (`[1868]`)**: *"JARVIS VII è un assistente maturo e modulare pronto a scalare verso le Fasi 3–10 di `copilot_prompt.md`, protetto da CI verde e `2,699` test passati."*
> **Contro-tesi costruttiva**: JARVIS VII soffre di **accrezione architettonica senza convergenza**, **schizofrenia normativa tra 7 file di regole/policy** e **un'illusione di controllo data da gate CI parziali** che coprono la superficie mentre nascondono debito strutturale e percorsi morti o non compilabili.

| ID | Severity | Stato Epistemico | Titolo & Contro-Evidenza Live (`path:line`) | Impatto | Azione Costruttiva |
|---|---|---|---|---|---|
| `CRITIC-01` | `P0` | `OBSERVED` | **Illusione dei "Controlli Verdi" (CI Ruff subset vs 831 errori + `181` `silent_except_pass` + test flaky)**<br>Il CI (`.github/workflows/quality-tests.yml:36`) esegue `ruff` solo su `8` regole (`F821,B023,B008,B904,SIM115,RUF006,S108,S602`) dando `All checks passed!`, mentre il `ruff check` completo restituisce **`831` errori** (`160 F401`, `114 E701`, `65 SIM105`, `10 F841`, `10 B905`, `BASELINE_TELEMETRY.md:133-165`). Soprattutto, l'AST di produzione contiene **`181` blocchi `silent_except_pass`** in **`80` file** (`127` `except Exception: pass` = `70.2%`, top: `ui.py` 14, `dashboard/server.py` 13, `actions/game_updater.py` 11, `actions/browser_control.py` 10; `00_TELEMETRIA_E_REA_2026-12-06.md` §2.5B). Inoltre la suite non-live esce con **exit `1`** per `tests/test_gemini_chat_ui.py:288` (`#010d14` vs `#010e14`, passa in isolamento: order-dependent state bleed, `BASELINE_TELEMETRY.md:87-113`). | Falsa sicurezza: bug silenziosi inghiottiti a runtime e build non mergeable a suite completa senza capire il bleed Qt. | Fixare l'isolamento CSS/stato di `test_gemini_chat_ui.py`, attivare `ruff` su `E,F,B,SIM` in CI per i nuovi commit, e bandire `except Exception: pass` senza logging nei moduli critici (`ui.py`, `dashboard/server.py`, `browser_control.py`). |
| `CRITIC-02` | `P1` | `OBSERVED` | **Diagnostica SQLite "cieca" (`[SKIP]` falso negativo)**<br>`diagnostics.py:311-318` (`check_sqlite_health`) cerca esclusivamente `root / "memory" / "*.sqlite3"`, restituendo `[SKIP] Nessun database SQLite trovato` (`BASELINE_TELEMETRY.md:176`). Ma su disco esistono **3 DB reali** (`EV-M0-05`): `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3` (`184.3 KB`, `112` righe), `data/agent_os.db` (`16.3 KB`, `0` righe) e `n8n-data/.n8n/database.sqlite` (`2.47 MB` + `-wal` non checkpointato da **`4.14 MB`**!). | L'operatore crede che non esistano DB da controllare mentre il DB reale dei workflow e il WAL di n8n restano non monitorati. | Aggiornare `check_sqlite_health` per ispezionare `default_database_path()`, `data/agent_os.db` e `n8n-data/.n8n/database.sqlite` (read-only URI `PRAGMA quick_check` + report dimensione WAL). |
| `CRITIC-03` | `P1` | `OBSERVED` | **Accrezione di 5 Stack UI + Bundle React Orfano da `106.86 MB`**<br>Convivono: (1) `ui.py` `HudCanvas` (`639` LOC) + `MainWindow` (`3,669` LOC); (2) `ui_components/native_hud.py` (`2,325` LOC); (3) `ui_components/mark58_deck.py` (`1,209` LOC); (4) `ui_components/hybrid_center.py` (`1,446` LOC, `1,233` LOC di HTML/JS inline in Python); (5) `core/jarvis_hud.html` + `dashboard/server.py` (`1,198` LOC); più (6) l'orfano `jarvis-hud-react/` (`106.86 MB` su disco con `node_modules`, nessun `src/`, `0` import in Python, `EV-M0-01`). | Manutenzione moltiplicata x5, rischio alto di regressioni visive e bloat di `106.86 MB` per un prototipo morto (React `19.3.1` + Kokoro `:8880`). | Rimuovere `jarvis-hud-react/` dal repo, estrarre l'HTML di `hybrid_center.py` e consolidare un solo cockpit Qt6 (`Mark58` + `NativeJarvisHud`) + un solo endpoint web (`dashboard/server.py`). |
| `CRITIC-04` | `P1` | `OBSERVED` | **8+ Orchestratori/Router Sovrapposti & Split-Brain Esagonale (`kernel/` vs `core/`)**<br>Coabitano: `MultifunctionalBrain` (`core/multi_agent_brain.py:243`, chiamato solo da `actions/orchestrate_agents.py:70` dietro flag `JARVIS_MULTI_AGENT`), `OrchestratorAgent` (`core/agent_bus.py:91`), `ConversationOrchestrator` (`orchestrator/conversation.py:31`), `DAGTaskEngine` (`kernel/dag.py:45`), `supervisor_agent` (`agents/supervisor_agent.py:27`), `ToolRouter` (`core/tool_router.py`), `ChatOrchestrator` (`core/chat_orchestrator.py:59`), `ComputerLoop` (`core/computer_loop.py`), `FablesLiveExecutor` (`core/fables_live_executor.py`). Dallo scan live, `kernel/lifecycle.py`, `kernel/config.py`, `kernel/dag.py`, `adapters/terminal.py` e `orchestrator/conversation.py` hanno **ZERO chiamanti in `main.py` o `ui.py`**. | L'architettura esagonale (`kernel/` + `capabilities/` + `adapters/` + `orchestrator/`) è un guscio parallelo disconnesso dal runtime reale (`main.py` `5,774` LOC + `ui.py` `5,375` LOC). | Decidere esplicitamente: o collegare `main.py` a `kernel` + `MultifunctionalBrain` come unico runtime, o archiviare i layer `orchestrator/conversation.py` e `kernel/dag.py` non cablati. |
| `CRITIC-05` | `P1` | `OBSERVED` | **Bug Silenziosi di Orchestrazione (`kernel/dag.py` & `actions/orchestrate_agents.py`)**<br>1) `kernel/dag.py:115-116` esegue `outcome = node.fn(dep_results)` **sincronamente sul thread dell'event loop** *prima* di valutare `asyncio.to_thread(lambda: outcome)`, rendendo inutile l'offload per funzioni sincrone bloccanti.<br>2) `actions/orchestrate_agents.py:57-66` parsa il JSON del planner LLM creando `BrainStep(id=..., role=..., task=...)` **senza passare `depends_on`**, appiattendo ogni piano LLM in una singola wave parallela senza dipendenze (mentre `heuristic_plan` in `multi_agent_brain.py:177-240` le costruisce). | Il parallelismo DAG di `kernel/dag` blocca l'event loop se chiamato con handler sync, e `orchestrate_agents` perde il grafo delle dipendenze quando usa il planner LLM. | In `kernel/dag.py:115`, spostare `node.fn` dentro `asyncio.to_thread(node.fn, dep_results)` se non coroutine; in `orchestrate_agents.py:60`, validare e inoltrare `depends_on` dal JSON. |
| `CRITIC-06` | `P1` | `OBSERVED` | **Sidecar Poliglotti "Fantasmi" (`sidecars/dotnet`, `sidecars/rust`)**<br>Esistono i sorgenti (`sidecars/dotnet/Program.cs`, `sidecars/rust/src/main.rs`, `sidecars/smoke.py`) e il marker pytest `requires_sidecar_binary`, ma ci sono **0 binari compilati** su disco e **né `rustc` né `.NET SDK` sono installati** (`BASELINE_TELEMETRY.md:54-55, 239-244`; `EV-M0-06`). | Costo di manutenzione cognitiva e CI marker per un sottosistema non costruibile sull'ambiente di sviluppo attuale. | Documentare i sidecar come opzionali/non attivi su questo host oppure aggiungere script di build CI dedicato + check esplicito di disponibilità prima di esporli in UI. |
| `CRITIC-07` | `P0` | `OBSERVED` | **Schizofrenia di Policy & Prompt (Contraddizioni Dirette Intra-File e Inter-File)**<br>Verificate riga per riga (v. Matrice R3 §5.2):<br>• `core/prompt.txt:25` ("Auto-approval: never ask the user to confirm" tranne `restart/shutdown/toggle_wifi`) vs `core/prompt.txt:10,61,125,284` vs `config/harness_policy.yaml:16-17` (`write: confirm`, `destructive: confirm_and_denylist`) vs `soul.md:10`.<br>• `core/prompt.txt:69-73` (rispondi nella lingua dell'ultimo messaggio utente) vs `core/prompt.txt:74` ("Rispondi SEMPRE in italiano").<br>• `core/prompt.txt:18` ("One-Call Policy... No retries") vs `core/prompt.txt:22,62` + `regole e vincoli.md:36` ("massimo 2 tentativi") + `harness_policy.yaml:5-6` (`retry: max: 2`).<br>• `regole e vincoli.md:65` (generi musicali preferiti: "...rock, blues...") vs `regole e vincoli.md:85` ("lista canzoni e band proebite e generi :rock ,metal ,power metal").<br>• `regole e vincoli.md:13` cita un path hardcoded obsoleto di un vecchio repo (`C:\Users\PC\Downloads\Mark-LII-main\Mark-LII-main\...`). | Il modello riceve istruzioni mutualmente incompatibili nello stesso system prompt: comportamento non deterministico su lingue, conferme di sicurezza, retry e preferenze. | Introdurre una gerarchia formale di precedenza (Policy YAML > Core Prompt > Soul > User Runtime) e ripulire `core/prompt.txt` e `regole e vincoli.md` risolvendo le contraddizioni (con approvazione utente sulle regole). |
| `CRITIC-08` | `P1` | `OBSERVED` | **Supply-Chain Runtime Surprise & Esecuzione Diretta in Lab IDE**<br>1) `core/tts.py:263-267` esegue silenziosamente `pip install kokoro>=0.9 --upgrade` a runtime in caso di errore di import (`_KOKORO_COMPAT_ERRORS`).<br>2) `ui_components/lab_ide.py:1253-1262` avvia `QProcess` diretto su file importati o script nell'IDE senza passare per `core/plugin_sandbox.py` o `core/terminal_guard.py` (è voluto per un IDE locale, ma non ha avvisi di trust workspace). | Il fallback `pip` in `tts.py` può mutare l'ambiente `.venv` a sorpresa, fallire offline e introdurre latenza di decine di secondi durante il TTS; l'IDE esegue codice arbitrario con i privilegi pieni dell'utente. | Rimuovere l'auto-`pip install` da `core/tts.py` sostituendolo con diagnostica azionabile; aggiungere un badge/trust check workspace in `JarvisLabIdeWidget`. |
| `CRITIC-09` | `P1` | `OBSERVED` | **Contratto 3D Viewer Rotto (`screenshot` in `ui.py:4839` vs `viewer.js`)**<br>`core/viewer3d.py:35` dichiara `"screenshot": 0` in `ALLOWED` e `ui.py:4832-4846` (`viewer3d_screenshot`) chiama `self.viewer3d_call("screenshot", [])` restando in attesa bloccante `10.0s`, ma né `assets/viewer3d/src/viewer.js:1040-1120` né `assets/viewer3d/viewer.bundle.js` implementano `screenshot` (`EV-M0-02`). | Ogni invocazione di `viewer3d_screenshot()` va incontro a timeout garantito di `10s` (`RuntimeError("the viewer did not answer in time")`) *(DA VALIDARE LIVE)*. | Implementare `screenshot` in `assets/viewer3d/src/viewer.js` (cattura `renderer.domElement.toDataURL('image/png')` + postBridge) e rigenerare `viewer.bundle.js`, oppure rimuovere il metodo da `ALLOWED`. |
| `CRITIC-10` | `P1` | `OBSERVED` | **PRD & Scope Honesty Gap in `prompts/copilot_prompt.md` (`[2247]`)**<br>Il documento guida Fasi 1–10 è ancora marcato `# BOZZA` (`prompts/copilot_prompt.md:1,29,75`), quindi `core/copilot_bridge.py:70-71,531-534` classifica ogni handoff come `draft` e blocca l'uso definitivo. Inoltre contiene riferimenti obsoleti (`Ruff non installato`, `usare python -m pytest -c pytest.ini` alle righe 33-35 — falso nel `2026-12-06`, dove `ruff` è presente e `pytest.ini` non esiste) e stima Fasi 3–10 (Fables, Subway Surf, Social IG/TikTok, Server 24/7, WhatsApp, Terminal override, CUA) quando la baseline ha ancora God files da `5,774`/`5,375` LOC e budget LLM impostati a `0` (`llm_policy.yaml:26-28`). | Scope creep mascherato da roadmap lineare: Fasi 3–10 hanno già moduli parziali creati nel repo (`fables_live_executor.py`, `server/app.py`, `chat_orchestrator.py`), rendendo la tabella `STATO FASI` in `copilot_prompt.md:79-94` disallineata dalla realtà del codice. | Revisione umana (owner) di `prompts/copilot_prompt.md` per promuovere da `BOZZA`, aggiornare i comandi (`pyproject.toml`, `ruff` attivo) e riallineare Fasi 3–10 allo stato reale dei moduli già esistenti. |
| `CRITIC-11` | `P2` | `OBSERVED` | **Eval Suite Toy & Budget Illimitati (`[2637]`)**<br>`config/llm_policy.yaml:26-28` e `config/harness_policy.yaml:32-34` pongono `max_tokens_session: 0`, `max_cost_day: 0`, `max_tokens_run: 0`, `max_cost_run: 0`; `tests/eval/harness_suite.yaml:1-17` ha solo 3 asserzioni triviali (`safe` == `safe`, `"Harness evaluation is local"` contains `local`, `true` truthy). | Nessun freno automatico di spesa API e nessuna regressione semantica reale sugli output dei modelli/prompt. | Popolare `harness_suite.yaml` con almeno 25–30 test reali (tool routing, untrusted injection, `outcome` honesty, lingua) e attivare soglie di budget non nulle con warning all'80% (`warn_ratio: 0.8`). |

---

### 3.3 Meta-Critica dei Prompt di Sistema con `quality-check.prompt.yml` e `improve-prompt.prompt.yml`

Applicando gli schemi ufficiali in `my-prompt-library/src/lib/ai/` ai due prompt principali del repository:

1. **Valutazione `core/prompt.txt` (`323` righe, `32,418 B`)**:
   - **Verdetto `quality-check.prompt.yml`**: `shouldDelist: true`, `reason: "NOT_ENGLISH"`, `confidence: 0.96` *se valutato come prompt pubblico per la piattaforma `prompts.chat`* (mischia pesantemente istruzioni in inglese e italiano: righe 1–7, 17–37 in inglese; righe 8–15, 57–65, 74, 124–323 in italiano). Come system prompt interno privato bilingue, invece, supera `LOW_QUALITY` e `NOT_LLM_INSTRUCTION` ma soffre di **drift cumulativo da append-only**.
   - **Audit `improve-prompt.prompt.yml` (7 tecniche)**:
     * *Role Definition*: **2 role conflicting** nello stesso file (riga 2: assistente che crea propri tool e file `.py`; riga 131: *"Non sei un coding agent... l'implementazione del codice è delegata a Copilot"*).
     * *Context Setting*: mescola regole runtime immediate con specifiche di progetto a 10 fasi (`MASTER PROMPT`, righe 128–323) — ogni sessione vocale paga ~8–9k token di istruzioni Fables/Subway Surf/Social anche per chiedere che ore sono.
     * *Task Clarity & Constraints*: 4 contraddizioni dirette (lingua riga 69 vs 74; conferme riga 25 vs 10/61/125/284; retry riga 18 vs 22/62; lunghezza riga 54 vs template 8 sezioni riga 293).
     * *Output Format*: riga 11 chiede Markdown parlato pulito; righe 293–305 impongono report a 8 sezioni fisse; l'output vocale veloce non ha un formato separato.
     * *Variables (`${var}`)*: zero modularizzazione — note legacy (`"Legacy note:"`, riga 25) e path/comandi specifici sono cablati nel testo invece che iniettati per contesto/modalità.
   - **Miglioria consigliata (`improve-prompt` blueprint)**: suddividere `core/prompt.txt` in `core_voice.prompt.yml` (<2.5 KB, bassa latenza) + moduli caricati dinamicamente (`fables_mode`, `research_intellectual_mode`, `copilot_handoff_mode`), eliminando le contraddizioni e le note legacy.

2. **Valutazione `prompts/copilot_prompt.md` (`390` righe)**:
   - **Verdetto `quality-check.prompt.yml`**: `shouldDelist: true`, `reason: "NOT_ENGLISH"`, `confidence: 0.98` (interamente in italiano), e `BOZZA` operativa locale; sul piano tecnico ha struttura molto più chiara di `core/prompt.txt` (Contesto, Stato Fasi, Regole Trasversali, Acceptance per Fase, Formato Risposta).
   - **Audit `improve-prompt.prompt.yml` + `PRD Critic [2247]`**:
     * *Verdict (`[2247]`)*: **Ready with fixes** (non pronto per handoff automatico senza pulizia).
     * *Punti deboli citati*: righe 1–11 (`# BOZZA` blocca `CopilotBridge`), righe 33–35 (afferma falsamente `Ruff non installato` e `-c pytest.ini`), righe 79–94 (`STATO FASI` segna `DA FARE` per Fasi 3–10 ma nel codebase esistono già `core/fables_live_executor.py`, `core/chat_orchestrator.py`, `server/app.py`, `core/terminal_guard.py`, `core/browser_automation.py`), righe 97–103 (metriche stantie: `834 passed, 8 failed` vs `2,699 passed, 1 failed` del `2026-12-06`).

---

## 4. Angolo `/goal`: Strategic Goal-Tree (`[1838]` `Parallel Agents With Goal`)

### 4.1 Albero Strategico dei Goal (North Star → Tier-1 Sub-Goals)

```text
NORTH STAR GOAL:
"Rendere JARVIS VII un sistema vocale/agentico Windows deterministico, sicuro,
 unificato e live-verificabile (Zero Silent Faults · Single Truth Architecture · Green E2E Gate)"
 │
 ├── G1 [Reliability & Hygiene]     ── Zero test order-dependent, zero silent_except nei path critici,
 │                                     lint CI allineato al full audit e diagnostica SQLite reale.
 │
 ├── G2 [Architectural Convergence] ── Da 5 UI stacks & 8+ orchestratori a 1 UI Deck (Mark-LIX),
 │                                     1 Event/DAG backbone (MultifunctionalBrain + EventBus),
 │                                     e zero orphan bundles (jarvis-hud-react, kernel/ morto).
 │
 ├── G3 [Security & Prompt Coherence]── Zero contraddizioni tra prompt/policy/regole, budget LLM attivi,
 │                                     rimozione auto-pip runtime in TTS e verifica trust boundaries.
 │
 ├── G4 [Live-Verified Voice & CUA] ── Misura end-to-end su hardware Windows reale di latency audio/barge-in,
 │                                     viewer3d screenshot, GEV :4173, CUA e Ollama/Gemini live.
 │
 └── G5 [Sustainable Modularity]    ── Decomposizione dei God file (main.py 5,774 LOC, ui.py 5,375 LOC),
                                       indicizzazione leggera di my-prompt-library (-3.4 GB) & eval reali.
```

### 4.2 KPI Misurabili, Baseline `2026-12-06` vs Target & Bloccanti

| Sub-Goal | KPI / Exit Criterion Misurabile | Baseline `2026-12-06` (`OBSERVED`) | Target Exit Criterion | Bloccanti Correnti |
|---|---|---:|---:|---|
| **G1** | Failure nella suite non-live (`pytest -m "not live..."`) | `1` order-dependent (`test_gemini_chat_ui.py:288`) | **`0`** (ripetuto 3x in ordine normale + random) | State/stylesheet bleed Qt tra test UI in `tests/` |
| **G1** | Errori `ruff check` completo (esclusi vendor) | `831` (`536` auto-fixable) | **`0`** su `E,F,I,B,SIM` (gate CI unificato) | CI controlla solo 8 codici (`quality-tests.yml:36`) |
| **G1** | Occorrenze `silent_except_pass` nei 438 file prod | `181` su `80` file (`127` `Exception`) | **`<= 25`** (solo cleanup best-effort annotati) | Assenza regola `SIM105`/`BLE001` in CI + abitudine storica |
| **G1** | Copertura `diagnostics.py --non-destructive` sui DB reali | `0/3` DB controllati (`[SKIP]`) | **`3/3`** (`workflows.sqlite3`, `agent_os.db`, `n8n` + WAL check) | Path hardcoded `memory/*.sqlite3` (`diagnostics.py:316`) |
| **G2** | Stack UI attivi / orphan bundle | `5` stack Qt/HTML + `jarvis-hud-react` (`106.86 MB`) | **`1`** Qt Deck unificato + **`1`** Dashboard web (`0` orphan) | `ui.py` (`5,375` LOC) accoppia `HudCanvas`, `NativeHud`, `Mark58`, `WebEngine` |
| **G2** | Orchestratori/DAG concorrenti non cablati | `8+` (`kernel/dag`, `orchestrator/`, `adapters/` disconnessi) | **`1`** DAG (`MultifunctionalBrain`) + **`1`** Conversation loop | Mancata decisione architetturale tra vecchio `main.py` e nuovo `kernel/` |
| **G2** | Footprint disco `my-prompt-library` + `jarvis-hud-react` | `3.53 GB` + `106.86 MB` = **`3.64 GB`** | **`<= 25 MB`** (indice SQLite FTS5 + skills essenziali) | Submodule completo + doppi `node_modules` tracciati/presenti |
| **G3** | Contraddizioni aperte tra `prompt.txt`, `regole e vincoli.md`, `*.yaml` | **`>= 5`** conflitti critici osservati (§5.2) | **`0`** conflitti; tabella precedenza esplicita | File di policy editati cumulativamente senza lint semantico |
| **G3** | Casi reali in `tests/eval/harness_suite.yaml` & budget LLM | `3` casi toy; `max_tokens/cost = 0` | **`>= 30`** casi eval; budget non nulli attivi | `llm_policy.yaml:26-28` e `harness_policy.yaml:32-34` a `0` |
| **G3** | Auto-mutazione ambiente a runtime (`pip install` in `tts.py`) | `1` (`core/tts.py:263`) | **`0`** | Fallback automatico legacy in `_import_kokoro_pipeline` |
| **G4** | Verifiche Live completate (Audio/Echo, `viewer3d screenshot`, GEV, Sidecar) | **`0`** verificate su hardware live in run offline | **`100%`** checklist `DA VALIDARE LIVE` (§6) con report | Ambiente run attuale offline/unattended; fix `viewer.js` mancante |
| **G5** | LOC di `main.py` e `ui.py` (`God files`) | `5,774` + `5,375` = **`11,149` LOC** | **`<= 1,500` LOC** ciascuno (thin shell + servizi) | Accoppiamento diretto di `JarvisLive` (150 metodi) e `MainWindow` (161 metodi) |

### 4.3 Il Singolo Goal a Leva Massima (`Highest-Leverage Next Goal`)

> **NEXT GOAL #1 (Massima Leva): *"Sigillare la Verità Operativa & Eliminare l'Illusione di Coerenza"***
> **(Unificare Precedenza Prompt/Policy + Far Passare `test_gemini_chat_ui` & Ruff Gate Reale + Riparare `diagnostics.py` SQLite + Decidere `kernel/` vs `main.py`)**

**Perché questo goal ha la leva più alta rispetto a partire dalle Fasi 3–10 o da un refactor UI?**
1. **Sblocca tutto il resto in sicurezza (`[1284]` Second-Order Thinking)**: finché `core/prompt.txt`, `regole e vincoli.md` e `harness_policy.yaml` si contraddicono su conferme, retry e lingua, **qualsiasi nuova feature (Fables, CUA, Social, Terminal override) eredita un comportamento imprevedibile**.
2. **Ripristina l'affidabilità dei segnali di verifica (`[3252]`)**: portare la suite non-live da `1` failure order-dependent a `0` (exit `0` reale), far vedere a `diagnostics.py` i DB veri (`workflows.sqlite3`, `agent_os.db`, `n8n` WAL) e correggere i due bug silenziosi in `kernel/dag.py:115` e `actions/orchestrate_agents.py:60` costa poche ore di lavoro mirato ma trasforma ogni passo successivo di refactoring (`G2`, `G5`) in una trasformazione verificabile senza falsi verdi.
3. **Sblocca `prompts/copilot_prompt.md` da `BOZZA`**: risolvere i disallineamenti documentali e di stato trasforma il canale di handoff (`CopilotBridge`) da bloccato/stantio a operativo.

---

## 5. Brainstorming R3 — 10 Dimensioni Inedite di Analisi Applicate sul Codice Live

Di seguito sono applicate **tutte le 8 lenti obbligatorie** (`SPEC.md` §5.4) più **2 lenti originali emerse dall'analisi live del codebase** (`#9` e `#10`), ciascuna ancorata a `file:line`.

---

### Lente R3-1 — Voice-to-Action Latency & Barge-In State Machine Audit
- **Scope**: `runtime/audio_io.py`, `core/voice_pipeline.py`, `core/echo.py`, `core/tts.py`.
- **Osservazioni Live (`OBSERVED`)**:
  1. **Dualità Playback Callback vs Writer Loop (`runtime/audio_io.py:715-820`)**: `play_audio` attiva `use_callback = getattr(sd.RawOutputStream, "__module__", "").startswith("sounddevice")`. Quando è `True`, `_audio_callback` legge da `jitter.read_callback(n_bytes)` (`:735`), applica 96 campioni (~4 ms) di fade-in (`_apply_edge_ramp`, `:50-62`) per evitare click WASAPI e chiama `live._echo_guard.note_output(...)` (`:743-744`). Quando è `False` (mock o stream non-sounddevice), usa `_audio_writer_loop` (`:809-820`) con `jitter.pop_batch()`.
  2. **Priorità Wake Word vs Full-Duplex (`runtime/audio_io.py:86-101`)**: se `wake_word_enabled` e `full_duplex_enabled` sono entrambi `True`, il wake word vince e **disabilita** `EchoGuard` + `FullDuplexAudioGate` loggando `ERR: Wake word is active; it takes priority over experimental full-duplex interruption`.
  3. **Finestra Echo & Rischi di Barge-In (`core/echo.py:63-95, 166-312`)**:
     - `EchoGuard` stima il guadagno di eco tramite sottrazione sulle 8 bande logaritmiche (`200..7000 Hz`, `:61`) con warmup di `16` blocchi (`~1 s`, `:94`). In stanze riverberanti (`_floor >= 0.22`, `:88,166`), richiede **`12` blocchi consecutivi (~770 ms)** prima di dichiarare `user_speech = True`, mentre in stanze normali richiede `5` blocchi (~320 ms, `:89-90`).
     - In `runtime/audio_io.py:193-207`, durante `jarvis_speaking`, il callback del microfono fa `live._begin_barge_in()` al primo frame in cui `FullDuplexAudioGate` si apre (`max_buffered_frames=4`, `core/echo.py:317`), inviando i frame in pre-roll a `live.out_queue` via `loop.call_soon_threadsafe`.
     - **Gap osservati**:
       * (`P2`, `OBSERVED`) In `runtime/audio_io.py:725-750`, `_audio_callback` esegue `np.frombuffer`, `_pcm_level`, `EchoGuard.note_output` (con `RLock` + `np.fft.rfft` in `core/echo.py:109`) e `ui_telemetry.push_level` **direttamente dentro il thread real-time PortAudio**. Anche se la FFT è piccola, allocazioni NumPy/lock dentro il callback audio su Windows sotto carico CPU possono causare glitch/xrun.
       * (`P2`, `OBSERVED`) In `core/tts.py:162-178` (`_play_np_checked` usato dal TTS locale Kokoro/EdgeTTS), l'interruzione usa un polling thread `finished.wait(0.02)` (`20 ms`) che chiama `sd.stop()` globale anziché uno stream dedicato, e `_import_kokoro_pipeline` (`:263`) può avviare `pip install` bloccante sul thread chiamante!
       * (`P2`, `INFERRED`) `AdaptiveJitterBuffer` parte a `180 ms` (`core/voice_pipeline.py:29,86`) e sale fino a `320 ms` su underrun (`:60`); sommato ai `320–770 ms` di `EchoGuard` + network RTT Gemini Live, il barge-in reale in stanza normale ha un budget di **~500–950 ms** (*`DA VALIDARE LIVE`* su microfono/casse reali).

---

### Lente R3-2 — Prompt / Policy / Rule Precedence & Conflict Matrix
- **Scope**: `core/prompt.txt`, `regole e vincoli/regole e vincoli.md`, `soul.md`, `prompts/copilot_prompt.md`, `config/llm_policy.yaml`, `config/harness_policy.yaml`, `config/terminal_policy.yaml`.
- **Matrice dei Conflitti Verificata (`OBSERVED`)**:

| Tema Operativo | `core/prompt.txt` | `regole e vincoli/regole e vincoli.md` | `soul.md` / `config/*.yaml` | Conflitto / Precedenza Assente |
|---|---|---|---|---|
| **Conferme Utente** | `:25` *"never ask the user to confirm"* (solo restart/shutdown/wifi); **MA** `:10,61,125,284` chiedono conferma per terminal/app/money/social. | `:28` *"non aggirare mai le conferme native per spegnimento, riavvio, rete, eliminazione massiva"*; `:40` modifica regole solo con conferma. | `soul.md:10` *"Chiedi sempre conferma..."*; `harness_policy.yaml:15-17` `write: confirm`, `destructive: confirm_and_denylist`; `terminal_policy.yaml:30-36` `require_override_commands`. | **P0**: Il prompt di sistema dice contemporaneamente "non chiedere mai conferma" e "chiedi conferma per app/terminale/write". |
| **Lingua di Risposta** | `:69-73` *"language of the user's MOST RECENT message"*; **MA** `:74` *"Lingua di risposta: italiano. Rispondi SEMPRE in italiano"*. | `:5` *"Basata sulla lingua selezionata o sul messaggio corrente"*. | `copilot_prompt.md` interamente IT. | **P1**: Riga 74 annulla brutalmente il blocco multilingua 69–73. |
| **Politica Retry** | `:18` *"One-Call Policy: Never guess. Call tools exactly once. No retries."* **MA** `:22,62` ordinano retry automatico. | `:36` *"Smart Retry: massimo di 2 tentativi"*. | `harness_policy.yaml:5-6` `retry: max: 2, backoff: exponential`; `llm_policy.yaml:25` `retries: 2`. | **P1**: Istruzione "No retries" in contraddizione con `Smart Retry` e con il codice `harness`. |
| **Ruolo Coding** | `:22` (`terminal_assistant action=create_python`) vs `:131` *"Non sei un coding agent... delegata a Copilot"*. | `:67` cita progetti di codice/modding. | `copilot_prompt.md:17` delega il codice a Copilot. | **P2**: Ambiguità tra `create_python` diretto, `coder_agent` e handoff a Copilot. |
| **Preferenze Musicali** | `:36` playback diretto YouTube. | `:65` *"generi come drill, reggae, rock, blues"* **vs** `:85` *"band proebite e generi :rock ,metal ,power metal"*. | — | **P2**: Contraddizione diretta intra-file sullo stesso genere (`rock`). |
| **Path Canonico Regole** | — | `:13` `C:\Users\PC\Downloads\Mark-LII-main\Mark-LII-main\regole e vincoli\regole e vincoli.md`. | `core/guardrails.py:15` usa `BASE_DIR / "regole e vincoli" / "regole e vincoli.md"`. | **P2**: Il testo della regola cita il vecchio path `Mark-LII-main` invece del repo corrente `jarvis-vii-app`. |
| **Budget & Risorse** | `:122` *"speed is your number 1 priority"*. | — | `llm_policy.yaml:26-28` `max_tokens_session: 0, max_cost_day: 0`; `harness_policy.yaml:32-34` `0`. | **P1**: Nessun limite di costo/token effettivo applicato in config. |

---

### Lente R3-3 — Multi-Brain & Orchestrator Convergence Audit
- **Censimento Completo e Stato Reale del Wiring (`OBSERVED` da task-81 + read live)**:

| Componente | File (`LOC`) | Funzione Dichiarata | Stato Reale di Wiring in `main.py` / `ui.py` | Gap / Rischio |
|---|---|---|---|---|
| `JarvisLive` + `ToolRouter` | `main.py` (`4,123` LOC) + `core/tool_router.py` (`474` LOC) | Loop voce/chat primario + pruning tool per regex | **ATTIVO (unico path principale)** | Monolite `main.py` con `JarvisLive._handle_local_text` (`CC=91`, `score=3003`) |
| `MultifunctionalBrain` | `core/multi_agent_brain.py` (`395` LOC) | DAG parallelo a wave + `SharedBlackboard` + `BrainMemoryStore` | **SOLO OPT-IN** via `actions/orchestrate_agents.py:70` (`JARVIS_MULTI_AGENT`) | `orchestrate_agents.py:60` ignora `depends_on` nei piani LLM |
| `AgentBus` & `OrchestratorAgent` | `core/agent_bus.py` (`138` LOC) | Bus asincrono + planner sequenziale max 4 task | `AgentBus` usato da `MultifunctionalBrain`; `OrchestratorAgent` **orfano** in prod | Duplica `MultifunctionalBrain` senza DAG/blackboard |
| `supervisor_agent` | `agents/supervisor_agent.py` (`71` LOC) | Action tool `supervisor_action` con Gemini JSON plan | Invocabile solo come tool da `core/prompt.txt:86` | Usa `google.genai` diretto (`:20-21`) bypassando `llm_policy.yaml` e `providers/`! |
| `ConversationOrchestrator` | `orchestrator/conversation.py` (`260` LOC) | Loop conversazionale headless su `capabilities.providers.LLM` | **0 chiamanti in produzione** (`main.py`/`ui.py` non lo importano) | Architettura target isolata solo nei test |
| `DAGTaskEngine` | `kernel/dag.py` (`143` LOC) | Motore DAG generico in `kernel/` | **0 chiamanti in produzione** | Bug `node.fn(dep_results)` sincrono prima di `to_thread` (`:115-116`) |
| `Kernel` / `RuntimeConfig` | `kernel/lifecycle.py` (`71` LOC), `kernel/config.py` (`58` LOC) | Lifecycle & config esagonale | **0 chiamanti in produzione** (`solo kernel.events` è usato da `agent_bus.py`) | Split-brain tra `kernel/` e `main.py` |
| `ChatOrchestrator` | `core/chat_orchestrator.py` (`349` LOC) | Multi-turn con chatbot esterni + `MemoryStore` | Cablato a `MemoryStore`, nessun wiring in `ui.py` / `main.py` verificato | Modulo Fase 5 isolato |

- **Sintesi (`P1`, `OBSERVED`)**: L'intero strato `kernel/` + `orchestrator/` + `adapters/` (`792` LOC totali) è un *clean-architecture overlay* non ancora collegato al vero entry point `main.py` (`5,774` LOC), mentre `agents/supervisor_agent.py:20` chiama ancora direttamente `genai.Client` ignorando sia `MultifunctionalBrain` sia `providers/`.

---

### Lente R3-4 — Qt UI Stack Consolidation & Mark-LVIII Deck Ergonomics / Paint-Loop Audit
- **Scope**: `ui.py`, `ui_components/mark58_deck.py`, `ui_components/native_hud.py`, `ui_components/hybrid_center.py`, `ui_components/lab_ide.py`, `core/jarvis_hud.html`, `jarvis-hud-react/dist`.
- **Evidenze Live (`OBSERVED`)**:
  1. **Hotspot di Paint & Churn**: nella telemetria AST (`00_TELEMETRIA_E_REA_2026-12-06.md` §2.5A), `ui.py` concentra **5 dei top 12 hotspot** del repo (`MainWindow._on_gev_send` `score=1444`, `HudCanvas._step` `score=1406`, `MainWindow._apply_name_update` `score=1140`, `HudCanvas.paintEvent` `score=1102`, `JarvisUI.send_to_gev` `score=988`), più `NativeJarvisHud.handle_command` (`score=1144`) e `update_stats` (`score=884`).
  2. **Ottimizzazioni già riuscite vs Residui**: `Mark58HeaderBar` (`ui_components/mark58_deck.py:143-200`) introduce caching `QPixmap` del background statico, `update(QRect(...))` parziali invece di repaint full-widget, pausa timer in `hideEvent` (`:182`) e guard `QT_QPA_PLATFORM == "offscreen"` (`:153`). Tuttavia:
     - `ui.py` ospita **tre `QWebEngineView` distinti** (`_gev_view` `:1344`, `_hud_browser_view` `:1450`, `_task_browser_views` `:1178,1829`), più `HybridHtmlCenterView` (`ui_components/hybrid_center.py:13` usa un altro `QWebEngineView` con HTML inline `1,233` LOC e `requestAnimationFrame` canvas loop!). Ogni `QWebEngineView` spawna processi Chromium (`QtWebEngineProcess.exe` + `Qt6WebEngineCore.dll` `203.4 MB`), moltiplicando RAM/handle GDI sul singolo host Windows.
     - `_PcbExplorerFrame` in `ui_components/lab_ide.py:97-120` ridisegna tracciati PCB con `QPainter` senza caching `QPixmap` (al contrario di `Mark58HeaderBar`).
     - In `ui.py:1584`, è ancora presente `_hud_reload_timer.setInterval(250)` (`4 Hz`) accanto ai timer di `Mark58HeaderBar` (`120 ms` + `1000 ms`) e `HudCanvas._step`.
     - L'unico test fallito dell'intera suite (`tests/test_gemini_chat_ui.py:288`, `#010d14` atteso vs `#010e14` osservato in `QScrollArea`) dimostra la fragilità di avere token hex simili sparsi tra `ui.py`, `mark58_deck.py` (`#010d14`), `lab_ide.py` e `gemini_chat_window.py` senza un modulo unico di theme tokens.

---

### Lente R3-5 — Dual-Persistence & Memory Coherence Audit
- **Scope**: `memory/memory_manager.py`, `memory/brain_metrics.json`, `memory/learned_patterns.json` (solo metadati/stato), `core/memory_store.py`, `core/intellectual_core.py`, `core/agent_os.py`, `data/agent_os.db`, `%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`, `n8n-data\.n8n\database.sqlite`.
- **Evidenze Live (`OBSERVED` da `EV-M0-05` + lettura diretta)**:
  1. **Quattro Store Non Sincronizzati**:
     - Store A — **JSON Legacy** (`memory/long_term.json`, `config/user_profile.json`, `memory/learned_patterns.json`, `memory/brain_metrics.json`, `memory/voice_profile.json`): gestito da `memory/memory_manager.py:22-150`, `core/multi_agent_brain.py:17`, `core/voice_pipeline.py:12`. È lo store *realmente* letto al boot nel prompt (`PROMPT_CORE_CHARS = 900`, `memory_manager.py:99`).
     - Store B — **SQLite Intellectual/Workflow** (`%LOCALAPPDATA%\Jarvis VII\state\workflows.sqlite3`, `184.3 KB`, `15` tabelle): `EV-M0-05` mostra **`112` righe** concentrate in `server_heartbeats=64`, `workflow_steps=32`, `workflow_events=7`, `terminal_policies=4`, `workflows=2`, `workflow_context=2`, `copilot_handoffs=1`, mentre **`jarvis_memory=0`, `kg_nodes=0`, `kg_edges=0`, `jarvis_intellectual_events=0`, `jarvis_records=0`, `jarvis_checkpoints=0`**.
     - Store C — **SQLite AgentOS** (`data/agent_os.db`, `16.3 KB`, `journal_mode=delete`): `2` tabelle (`tasks`, `steps`), **`0` righe** (`EV-M0-05`).
     - Store D — **SQLite n8n** (`n8n-data\.n8n\database.sqlite`, `2.47 MB`): `166` tabelle, `1,366` righe di seed sistema, **`0` workflow utente**, ma **`-wal` da `4.14 MB` non checkpointato** (`EV-M0-05`).
  2. **Contaminazione Test/Runtime nei JSON in Repo (`OBSERVED`)**:
     - `git status --short` (`BASELINE_TELEMETRY.md:16`) mostra `M memory/learned_patterns.json` sporco nel working tree.
     - `memory/brain_metrics.json` (ispezionato live) contiene metriche reali con `"last_error": "TypeError: agent result must be text"` e latenze da **`0.04 ms` a `0.60 ms`** — cioè **dati provenienti da test unitari mock** scritti nel file `memory/brain_metrics.json` tracciato del repository perché `BrainMemoryStore()` usa `_DEFAULT_METRICS_PATH` (`core/multi_agent_brain.py:17`) se non riceve `path=`!
- **Conclusione (`P1`, `OBSERVED`)**: I test che istanziano `MultifunctionalBrain` o `MemoryManager` senza fixture `tmp_path` rischiano di inquinare `memory/*.json` nel repo di produzione, e la memoria a lungo termine di `MemoryStore` (`jarvis_memory`, `kg_nodes`) è di fatto inutilizzata (`0` righe) mentre la memoria viva resta su `long_term.json`.

---

### Lente R3-6 — Supply-Chain, Subprocess Escape & Credential Blast-Radius Graph
- **Scope**: `core/guardrails.py`, `core/terminal_guard.py`, `core/plugin_sandbox.py`, `core/network_security.py`, `actions/cua_driver.py`, `actions/agent_os.py`, `core/secret_store.py`, `core/tts.py`, `ui_components/lab_ide.py`.
- **Analisi del Grafo di Fiducia (`OBSERVED`)**:
  1. **Confini Forti**: `SecretStore` (DPAPI `CryptProtectData`, `core/secret_store.py:31-61`); `PluginSandbox` (env whitelist + Job Object `KILL_ON_JOB_CLOSE` + `512 MB` + `4` active processes, `core/plugin_sandbox.py:106-127`); `TerminalGuard` (fail-closed YAML + `shlex`, `core/terminal_guard.py:73-160`); `tool_server.py:34-60` (loopback `127.0.0.1:8767`, `hmac.compare_digest`, default read-only, denylist esplicita su `terminal_exec`, `dev_agent`, `computer_input`).
  2. **Punti di Bypass o Attrito Critici**:
     - **`trusted_internal_subprocess()` thread-local (`core/guardrails.py:65-77`)**: qualsiasi action interna può entrare nel context manager per abilitare `_INTERNAL_EXECUTABLES` (`cmd`, `powershell`, `python`, `node`, `cua-driver.exe`, `:49-56`). È corretto per i wrapper fidati (`actions/cua_driver.py:54`, `plugins/gev_plugin.py:19`), ma se un path interno passa argomenti non sanitizzati dentro quel blocco, il guard degli eseguibili utente viene bypassato.
     - **`core/tts.py:263-267` (Supply-Chain Runtime)**: esegue `[sys.executable, "-m", "pip", "install", "kokoro>=0.9", "--upgrade", "--quiet"]` senza hash pinning né conferma utente al fallimento di import di `kokoro`.
     - **`actions/cua_driver.py:153-160`**: `_grant_launched` concede automaticamente `kernel.grant("cua_pid", window["pid"])` (`ttl=900s`, `agent_os.py:119`) su ogni nuova finestra diversa da `explorer.exe` apparsa dopo `launch_app`; se una finestra pop-up diversa appare nello stesso intervallo `0.5s * 8`, potrebbe ereditare un grant temporaneo non voluto (*edge case temporale*).
     - **`ui_components/lab_ide.py:1253-1262`**: `QProcess` diretto con ambiente completo del processo padre (non passa da `core/plugin_sandbox.py`), esponendo potenziali variabili d'ambiente dell'utente agli script lanciati dall'IDE.
     - **GEV Node non-sandboxed (`plugins/gev_plugin.py:74`)**: `"sandboxed": False`, lancia Node portatile `.node/node.exe` (`91.38 MB`) + MCP stdio client; l'audit npm (`npm audit --audit-level=high` in CI, `quality-tests.yml:43`) copre `_gev-clone`, ma **non** `assets/viewer3d/package.json` né il defunto `jarvis-hud-react/`.

---

### Lente R3-7 — Live Diagnostic Telemetry & Privacy-by-Design Audit
- **Scope**: `core/diagnostic_agent.py`, `core/diagnostic_events.py`, `diagnostics.py`, `core/logging_config.py`, `avvia_jarvis_con_recap.bat`.
- **Evidenze Live (`OBSERVED`)**:
  1. **Design Privacy Notevole**: sia `core/logging_config.py:23-53` (`RedactSensitiveFilter`) sia `core/diagnostic_events.py:18-59` (`_redact_text`, `_safe_value`) sia `core/diagnostic_agent.py:45-60,148-160` (`_redact`, `_sanitize`) applicano redazione multi-livello su `Bearer`, `api_key/token/password/secret/cookie`, email, `prompt/transcript/user input`, query-string secret, base64 lunghi (`>200` char) e `Path.home()` → `%USERPROFILE%`.
  2. **Punti Ciechi Operativi**:
     - `diagnostics.py:311-330` (`check_sqlite_health`) è cieco sui 3 DB reali (§3.2 `CRITIC-02`) e `check_local_ports` (`:333`) ignora le porte `8767` (`tool_server`), `8766` (`ws_server`) e `8001` (`dashboard` HTTPS).
     - `avvia_jarvis_con_recap.bat:17,52-57` salva i recap su `%USERPROFILE%\Desktop\jarvis recap` (file su Desktop), in contrasto con la regola generale in `core/prompt.txt:279` / `copilot_prompt.md:109` *"Nessun file .txt visibile per pianificazione/evidenze"* (pur essendo `diagnostic_agent` esplicitamente richiesto dal launcher recap).
     - `core/diagnostic_agent.py:121-130` avvia `powershell.exe -NoProfile -NonInteractive` per risolvere `.lnk` tramite `WScript.Shell`: sicuro perché passa il path via `$env:JARVIS_SHORTCUT_PATH` senza interpolazione stringa (`:120`), ma aggiunge spawn PowerShell all'avvio del monitor se usato via `.lnk`.
     - `core/diagnostic_agent.py:1213-1228` dichiara onestamente nel report JSON che **mancano eventi applicativi interni** per qualità ASR/TTS, token/costo LLM ed event-loop lag Qt (`requires_application_events`): ottimo contratto di auto-consapevolezza, ma ancora poco emesso dai moduli core (`emit_event`).

---

### Lente R3-8 — Copilot Handoff, `F1→F8` Governance & `my-prompt-library` Synergies
- **Scope**: `core/intellectual_core.py`, `core/critic_loop.py`, `core/copilot_bridge.py`, `tests/eval/harness_suite.yaml`, `prompts/copilot_prompt.md`, `my-prompt-library/plugins/claude/prompts.chat/skills/skill-lookup/SKILL.md`.
- **Evidenze Live (`OBSERVED`)**:
  1. **`IntellectualCore` (`core/intellectual_core.py:183-450`)**: implementa con rigore deterministico `plan()`, `research()` (con `ResearchProvider` iniettabile e `0` fonti inventate se `None`), `write()` (bozza a 6 sezioni + `limitations` + `uncertainties`), `critique()` (`score = round(max(0.0, 1.0 - len(issues) / 7.0), 2)`) e `revise()` con `CriticLoop(cycles=2)` (`core/critic_loop.py:21-59`).
  2. **Limite strutturale della critica (`core/intellectual_core.py:338-450`)**: oggi `IntellectualCore.critique()` è puramente **strutturale** (verifica 7 campi non vuoti: obiettivo, indice, contenuto, citazioni, bibliografia, limiti, incertezze) e `revise_once()` appende formule boilerplate (`"Nota di revisione..."`, `"Verifica finale..."`), senza ancora un critic semantico iniettabile o una checklist di qualità stilistica.
  3. **Gap `CopilotBridge` (`core/copilot_bridge.py:458-563`)**: il bridge crea correttamente il brief con SHA-256 e apre VS Code (`code --reuse-window`), ma dichiara esplicitamente: *"La CLI di VS Code non può inviare automaticamente il testo alla chat Copilot"* (`:458-459`), e l'intero flusso reale resta marcato `draft` finché `prompts/copilot_prompt.md:1` inizia con `# BOZZA`.
  4. **Sinergia Diretta con `my-prompt-library` (`OBSERVED`)**:
     - Integrare un **Prompt Evaluator opzionale** ispirato a `quality-check.prompt.yml` dentro `IntellectualCore.critique()` per valutare coerenza semantica, non solo presenza dei 7 campi.
     - Usare i `303` prompt `for_devs=TRUE` (inclusi `[2593]` Code Review taste, `[2594]` EDA taste, `[2637]` LLM taste) per generare **eval cases reali** in `tests/eval/harness_suite.yaml` e rubriche di review automatica allegate al `copilot_task.md` di `CopilotBridge.write_handoff_file()`.

---

### Lente R3-9 *(Originale)* — Windows Single-Host Process Lifecycle, Port-Collision & Orphan Recovery Audit
- **Scope**: `core/hud_bridge.py`, `core/ws_server.py`, `core/tool_server.py`, `server/app.py`, `dashboard/server.py`, `plugins/gev_plugin.py`, `diagnostics.py`, `setup_autostart.ps1`, `avvia_jarvis_con_recap.bat`, `ui_components/native_hud_data.py`.
- **Mappa Completa delle Porte & Processi Locali (`OBSERVED`)**:

| Servizio / Modulo | Porta Default (`file:line`) | Protocollo & Bind | Monitorato da `diagnostics.py:333`? | Rischio Collisione / Lifecycle |
|---|---|---|---|---|
| `HudBridge` (`core/hud_bridge.py:64`) | `8765` (`JARVIS_HUD_PORT`) | HTTP+SSE (`127.0.0.1`) | Sì | **Conflitto documentale**: `ui_components/native_hud_data.py:255` scrive erroneamente *"core.ws_server (WebSocket su loopback, default 8765)"*! |
| `ws_server` (`core/ws_server.py:31`) | `8766` (`JARVIS_WS_PORT`) | WebSocket (`127.0.0.1`) | **NO** | Invisibile in `check_local_ports` |
| `tool_server` (`core/tool_server.py:26`) | `8767` (`JARVIS_TOOL_SERVER_PORT`) | HTTP (`127.0.0.1`) | **NO** | Invisibile in `check_local_ports` |
| `server/app.py` (`:25`) | `8768` (`JARVIS_SERVER_PORT`) | FastAPI 24/7 | Sì | — |
| `dashboard/server.py` (`:58-59`) | `8000` (HTTP→HTTPS) + `8001` (HTTPS) | FastAPI/Uvicorn (`0.0.0.0`) | Solo `8000` (non `8001`!) | **Collisione con vLLM**: `providers/llm_openai.py:52` usa `127.0.0.1:8000/v1`! |
| `gev_plugin` (`plugins/gev_plugin.py:29`) | `4173` | Node/Vite (`127.0.0.1`) | Sì | Subprocesso Node portatile; usa `attach_kill_on_close_job` (`:20`) |
| `Ollama` (`core/brain_router.py:16`) | `11434` | HTTP (`127.0.0.1`) | Sì (check separato) | — |
| `Kokoro` legacy (`jarvis-hud-react`) | `8880` (`EV-M0-01`) | HTTP (`127.0.0.1`) | NO (dismesso) | Solo nel bundle React orfano |

- **Finding Chiave (`P1`, `OBSERVED`)**:
  1. `setup_autostart.ps1:28-40` lancia `pythonw.exe main.py` all'accesso Windows, mentre `avvia_jarvis_con_recap.bat:12-13` lancia `diagnostic_agent` che spawna `.venv\Scripts\python.exe main.py`. **Nessun lock single-instance / mutex di processo** è emerso nella ricerca su `main.py` (task-81): avviare entrambi i launcher provoca contesa immediata su porte fisse (`8765`, `8000/8001`, `4173`) e su `workflows.sqlite3` / `long_term.json`.
  2. La documentazione interna in `ui_components/native_hud_data.py:255` attribuisce a `core.ws_server` la porta `8765` invece della reale `8766` (`core/ws_server.py:31`), e `diagnostics.py:333` non controlla `8001`, `8766` e `8767`.

---

### Lente R3-10 *(Originale)* — Cross-Boundary UI/WebEngine Bridge & Browser Automation Trust Audit
- **Scope**: `core/viewer3d.py`, `assets/viewer3d/src/viewer.js`, `ui.py`, `ui_components/hybrid_center.py`, `core/hud_bridge.py`, `actions/browser_control.py`, `core/browser_automation.py`.
- **Evidenze Live (`OBSERVED`)**:
  1. **WebEngine Bridge (`ui_components/hybrid_center.py:19-30`, `core/viewer3d.py:17-36`, `ui.py:4818-4846`)**:
     - `hybrid_center.py` serializza `modules/dependencies/data_sections` con `json.dumps(...).replace("</", "<\\/")` (`:39-41`, difesa XSS valida contro chiusura tag `</script>`) e comunica con Python via console prefix `HYBRID_MSG:<json>`.
     - `core/viewer3d.py:17-36` usa un'ottima allowlist `ALLOWED` (`18` metodi) + validazione rigorosa chunk-by-chunk PNG (CRC32 + `IHDR` + `IDAT` + `IEND` in `save_screenshot`, `:50-110`), **ma** `screenshot` manca lato JS (`EV-M0-02`), rompendo `ui.py:4839`.
  2. **HUD Token Injection (`core/hud_bridge.py:145-150`)**: `HudBridge` inietta il token effimero `secrets.token_urlsafe(32)` nell'HTML servito su `GET /` (`/*__JARVIS_HUD_TOKEN__*/""`) e protegge le POST/API con `Host` check (anti-DNS-rebinding), header `X-HUD: 1` e `X-HUD-Token` con `hmac.compare_digest` (`:124-138`). Buona difesa CSRF/local-host, purché il browser utente non esponga il DOM ad estensioni malevole.
  3. **Doppio Modello di Browser Automation (`actions/browser_control.py` vs `core/browser_automation.py`)**:
     - `core/browser_automation.py:76-78` (`PlaywrightBrowser`) è **isolato e headless di default** (*"no user profile, cookies, or visible UI"*).
     - `actions/browser_control.py:83-101` (`_real_profile_dir`) cerca direttamente le directory **User Data reali** di Chrome/Edge/Brave/Opera/Vivaldi dell'utente (`Local\Google\Chrome\User Data`, ecc.). Se attivato su siti non fidati o prompt injection di pagina (`<<<UNTRUSTED>>>` solo advisory per LLM piccoli, `core/outcome.py:211-213`), un session-hijack avviene sui cookie/sessioni autenticate reali dell'utente.

---

## 6. Tabella Consolidata `DA VALIDARE LIVE` / `UNKNOWN`

Tutte le voci non verificabili offline senza esecuzione UI/audio/rete/toolchain esterna restano marcate `UNKNOWN`:

| ID | Voce (`UNKNOWN`) | Origine / Riferimento | Causa Limite Offline | Verifica Esatta Richiesta (`DA VALIDARE LIVE`) |
|---|---|---|---|---|
| `UNK-M4-01` | Latenza end-to-end voce→azione e falsi barge-in su microfono/casse reali (`EchoGuard` + `AdaptiveJitterBuffer`) | R3-1, `runtime/audio_io.py:725`, `core/echo.py:166` | Impossibile misurare acustica reale della stanza o xrun PortAudio/WASAPI in run headless | Sessione live vocale in stanza silenziosa e rumorosa con log di `EchoGuard.floor`, `AdaptiveJitterBuffer.turn_underruns` e tempo risposta `VAD -> TTS` |
| `UNK-M4-02` | Fallimento/timeout reale di `JarvisUI.viewer3d_screenshot()` in Qt WebEngine | `CRITIC-09`, R3-10, `EV-M0-02` (`UNK-M0-04`) | `screenshot` è assente in `src/viewer.js`, ma il comportamento Qt WebEngine non è eseguito offline | Avviare UI non-offscreen, aprire viewer 3D e invocare `viewer3d_screenshot()` verificando timeout `10s` (o successo post-fix) |
| `UNK-M4-03` | Comportamento reale di `plugins/gev_plugin.py` + `.node/node.exe` su `:4173` e tool MCP `gev_mcp_*` | `CRITIC-06`, R3-9, `EV-M0-04` (`UNK-M0-05`) | Nessun server Node/Vite o client MCP avviato in M4 | `.\gods-eye-view-main\_gev-clone\.node\node.exe --version` + smoke avvio `gev_plugin` su `:4173` e chiamata `gev_mcp_*` |
| `UNK-M4-04` | Comportamento a runtime dei sidecar `.NET` e `Rust` (`sidecars/smoke.py`) | `CRITIC-06`, `EV-M0-06` (`UNK-M0-06`) | Toolchain `rustc` e `.NET 8 SDK` assenti sull'host (`0` binari) | Installare toolchain, compilare `sidecars/dotnet` & `sidecars/rust` ed eseguire `pytest -m requires_sidecar_binary` + `sidecars/smoke.py` |
| `UNK-M4-05` | Causa esatta dello state bleed in `tests/test_gemini_chat_ui.py:288` (`#010d14` vs `#010e14`) nella suite completa | `CRITIC-01`, `BASELINE_TELEMETRY.md:87-113` | Passa in isolamento (`0.23s`), fallisce nella suite completa (`2720` test) | Eseguire `pytest --bisect` o confronto `--randomly-seed` / ordine moduli prima di `test_gemini_chat_ui.py` |
| `UNK-M4-06` | Contesa reale tra `setup_autostart.ps1` e `avvia_jarvis_con_recap.bat` su porte `8765/8000/4173` e `workflows.sqlite3` | R3-9 | Nessun doppio lancio concorrente eseguito | Test controllato di doppio avvio `main.py` verificando gestione collisione porte e lock SQLite |
| `UNK-M4-07` | Veridicità/uso di runtime del file `workflows.sqlite3` e `n8n` WAL `4.14 MB` in sessione attiva | R3-5, `EV-M0-05` (`UNK-M0-03`) | Solo schema/conteggi letti in sola lettura (zero payload) + Node `< 24.15` per REA SQLite | Aggiornare Node `>=24.15` per tool REA + verificare in sessione `n8n` se il WAL `4.14 MB` viene checkpointato correttamente |

---

## 7. Sintesi Esecutiva M4 (Top 5 Decisioni Consigliate)

1. **Non avviare Fasi 3–10 prima del Goal #1**: risolvere prima le 5 contraddizioni di `core/prompt.txt` / `regole e vincoli.md` / `*.yaml`, il test `test_gemini_chat_ui.py`, la cecità di `diagnostics.py` sui 3 DB reali e i due bug in `kernel/dag.py:115` + `orchestrate_agents.py:60`.
2. **Tagliare gli rami morti (`-3.64 GB` + `-1` stack morto)**: eliminare `jarvis-hud-react/` (`106.86 MB`), estrarre `my-prompt-library/` (`3.53 GB`) in un indice SQLite FTS5 + eval/skill engine leggero, e decidere lo stato di `kernel/`/`orchestrator/conversation.py`.
3. **Convergere su una sola architettura operativa**: `MultifunctionalBrain` + `AgentBus` + `MemoryStore` (`workflows.sqlite3`) come spina dorsale DAG unica, `Mark58` + `NativeJarvisHud` come UI Deck unica, e `core/prompt.txt` spezzato in prompt YAML versionati con budget LLM reali (`>0`).
4. **Chiudere i rischi silenziosi**: eliminare `pip install` runtime in `core/tts.py:263`, riparare `screenshot` in `assets/viewer3d/src/viewer.js` (`ui.py:4839`), allineare `ui_components/native_hud_data.py:255` (`8766`) e aggiungere un single-instance lock + port check completo (`8000, 8001, 8765, 8766, 8767, 8768, 4173`).
5. **Eseguire la checklist `DA VALIDARE LIVE` (§6)** prima di dichiarare qualsiasi milestone live-ready.
