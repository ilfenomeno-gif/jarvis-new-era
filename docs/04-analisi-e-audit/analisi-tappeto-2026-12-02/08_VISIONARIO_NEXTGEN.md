# 08 — Visionario & Evoluzione Next-Gen: JARVIS VIII / Mark-LV+

- **Data analisi**: `2026-12-02`
- **Track / Ruolo**: `track_08` — Visionario & Evoluzione Next-Gen (`JARVIS VII` → `JARVIS VIII / Mark-LV+`)
- **Repository analizzato**: `C:\Users\PC\Downloads\jarvis-vii-app` (422 file Python di produzione, 222 file Python di test — [`00_TELEMETRIA_GROUND_TRUTH.md`](file:///c:/Users/PC/Downloads/jarvis-vii-app/docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md))
- **Metodologia & Prompt di riferimento (`my-prompt-library/prompts.csv`)**:
  - Row `1921` — *AI Agent Architect — Design Production-Ready Agents in 15 Steps* (architettura agente in 15 step, distinzione LLM vs script deterministico, tier 🟢 MVP / 🟡 STABLE / 🔵 PRO, checklist sicurezza/test/readiness)
  - Row `1428` — *Deep Research Agent Role* (decomposizione in task tracciabili `TASK-X.Y`, separazione esplicita fra fatti osservati, interpretazioni e proiezioni, livelli di confidenza, checklist `TODO` integrata nella Sezione 7 in ottemperanza al vincolo di scrittura sul solo deliverable)
  - Row `2594` — *Event-Driven Architecture taste* (eventi al passato, envelope versionati con `correlation_id`/`causation_id`, consumer idempotenti, transactional outbox, retry con backoff+jitter e Dead-Letter Queue, AsyncAPI catalog)
  - Row `1434` — *Apple-Level UI System Designer (2026 Standard)* (chiarezza, sottrazione del rumore visivo, gerarchia tipografica, palette neutra con accento funzionale, componentizzazione e micro-interazioni sobrie)

---

## Executive Summary

**JARVIS VII** possiede già fondamenta ingegneristiche sorprendentemente solide su sicurezza e modularità di base: un boundary esagonale pulito (`kernel/`, `orchestrator/`, `capabilities/`, `adapters/`), un sistema di policy fail-closed (`core/harness/policy.py`), un registro connector/skill con disclosure progressiva (`core/connectors.py`, `core/skills.py`), una pipeline locale STT→LLM→TTS (`providers/engine_pipeline.py`), un sandbox plugin con Windows Job Object (`core/plugin_sandbox.py`) e un avatar olografico matematicamente curato (`core/avatar.py`, `core/viseme.py`).

Tuttavia, l'analisi diretta del codice rivela che JARVIS VII soffre di una **frammentazione strutturale tra prototipi evolutivi e runtime effettivo**: il nucleo event-driven `kernel/` + `orchestrator/` è disconnesso da `main.py`, coesistono quattro diversi motori di orchestrazione/coda, la memoria è spezzata in quattro archivi isolati con `embed` non implementato (`NotImplementedError`), il layer vocale locale manca di streaming e barge-in, e l'interfaccia utente è spaccata su tre stack concorrenti (`PyQt6 HudCanvas`, `core/jarvis_hud.html` con iframe esterno `mira-humanoid.vercel.app`, e `jarvis-hud-react/dist` privo di sorgenti).

### Riepilogo Finding Architetturali (Solo Evidenze Verificate)

| Severità | Conteggio | Sintesi dei blocchi per l'evoluzione a JARVIS VIII |
|---|---:|---|
| **P0 (Critico)** | **2** | 1) Runtime desktop accoppiato a coda FIFO sincrona (`runtime/command_queue.py`) con `kernel/` + `orchestrator/` scollegati e 4 orchestratori sovrapposti; 2) Sistema `embed` non implementato (`core/llm_engine.py:171`) e memoria frammentata in 4 silo senza grafo associativo né redazione uniforme in `MemoryStore`. |
| **P1 (Alto)** | **4** | 3) Pipeline locale Voice+Vision bloccante (`1.5–4s`, `barge_in: False` in `providers/engine_pipeline.py:138`); 4) Budget token/costi disattivati di default (`0`) e bypass `genai.Client` in `agents/supervisor_agent.py`; 5) Sandbox plugin senza confinamento OS su FS/rete (`LIMITI.md:12-14`) + `SkillRouter` solo lessicale; 6) UI/Avatar frammentati su 3 stack con CDN esterni e `mira-humanoid.vercel.app`. |
| **P2 (Medio)** | **3** | 7) `core/viseme.py` orfano e `push_visemes`/`glance` non cablati in `ui.py:315`; 8) `Scheduler` a polling `1s` con riscrittura JSON integrale ed `EventBus` privo di envelope/DLQ; 9) `test_a01_hud_bridge_enforces_ephemeral_token` fallito su Windows (`WinError 10053`) + log prefisso client ID in `core/jarvis_runtime.py:45-51`. |
| **P3 (Basso / Igiene)** | **2** | 10) Monoliti `main.py` (`5529` LOC) e `ui.py` (`5028` LOC), `mypy` assente in `.venv`, `824` warning Ruff; 11) Contrasto/rumore visivo HUD (`Courier New`, scanline, font/Three.js su CDN esterno in `core/jarvis_hud.html:7,214`). |
| **Totale** | **11** | **2 P0 · 4 P1 · 3 P2 · 2 P3** |

> [!IMPORTANT]
> **Distinzione Epistemica (Prompt 1428)**: In questo report ogni riferimento `path:line` è un **fatto verificato** direttamente nei file letti o in `00_TELEMETRIA_GROUND_TRUTH.md`. Le diagnosi di accoppiamento sono **interpretazioni architetturali** supportate dalle evidenze citate (confidenza `0.90–0.95`). I target numerici di JARVIS VIII (latenza `<700 ms`, riduzione overhead, ecc.) e le integrazioni hardware/runtime non eseguite in questa sessione sono **proiezioni** e vengono marcate esplicitamente `DA VALIDARE LIVE`.

---

## 1. Mappa della Realtà Attuale vs Debito Evolutivo (Fatti Verificati)

Prima di disegnare **JARVIS VIII / Mark-LV+**, ancoriamo l'analisi ai sottosistemi reali ispezionati (in coerenza con la Regola Ferrea #2 di [`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md`](file:///c:/Users/PC/Downloads/jarvis-vii-app/JARVIS_FILE_IMPLEMENTATIVO_MASTER.md#L22)):

| Dominio | Stato attuale verificato (`path:line`) | Limite strutturale per Next-Gen | Confidenza |
|---|---|---|---|
| **Loop & Coda Comandi** | `runtime/command_queue.py:140-328` esegue comandi uno alla volta in thread dedicati (`jarvis-command-fifo` → `jarvis-command-item`) con `threading.Timer` watchdog. Intanto `kernel/events.py:54-109` e `kernel/lifecycle.py:26-71` definiscono `EventBus`/`Kernel` asincroni ma `docs/MODULE_TRIAGE.md:7` conferma che `orchestrator/` è **non collegato** a `main.py`. | Impossibilità di eseguire DAG paralleli nativi nel loop principale; stato spaccato fra `CommandQueue`, `TaskOrchestrator` (`main.py:1511`), `AgentBus` (`core/agent_bus.py:26`) e `InternalWorkflowStore` (`core/internal_workflow.py:140`). | Alta (`0.95`) |
| **Multi-Agente & Policy** | `main.py:1499-1520` cabla `TaskOrchestrator` + `TaskManager` (JSON `tasks.json`, `max_concurrent=3` in `core/task_manager.py:69`) con 2 worker (`writer`, `browser`). `core/agent_bus.py:78-125` (`JARVIS_MULTI_AGENT=1`) usa planner Ollama sequenziale max 4 task. `agents/supervisor_agent.py:18-63` istanzia `genai.Client` direttamente. | Bypass di `LLMEngine` e `llm_budget` da parte di `supervisor_agent.py`; limiti budget disattivati (`max_tokens_session: 0`, `max_cost_day: 0` in `config/llm_policy.yaml:27-28`; `max_tokens_run: 0` in `config/harness_policy.yaml:33`). | Alta (`0.95`) |
| **Memoria & RAG** | `memory/memory_manager.py:95-110` salva JSON piatto (`long_term.json`) con `redact_sensitive` (`:184`). `core/memory_store.py:49-149` usa SQLite WAL (`jarvis_memory`, `jarvis_checkpoints`, `jarvis_records`, `jarvis_intellectual_events`) ma non invoca `redact_sensitive`. `core/local_rag.py:49` usa FTS5 BM25 senza vettori. `core/llm_engine.py:171` lancia `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`. | Nessun retrieval semantico ibrido; nessun grafo associativo tra entità/progetti/episodi richiesto da [`regole e vincoli.md`](file:///c:/Users/PC/Downloads/jarvis-vii-app/regole%20e%20vincoli/regole%20e%20vincoli.md#L47); `pattern_learner.py:15-17` limitato a 100 record (prevalentemente 3D). | Alta (`0.95`) |
| **Voice & Vision** | `runtime/live_session.py:16` usa Gemini Live (`gemini-2.5-flash-native-audio-preview-12-25`). Il fallback locale `providers/engine_pipeline.py:18-24,84-89,138-140` dichiara `1.5-4s` di latenza seriale, VAD energetica (`_VAD_SILENCE_MS=700`), `barge_in: False`, `non_blocking: False`, `resumption: False`. `runtime/audio_io.py:24-40` disabilita il full-duplex sperimentale se `wake_word` è attivo. | Esperienza vocale locale scattosa rispetto a Live; nessuna sintesi TTS incrementale per frase; nessun routing speculativo locale→cloud a soglia di confidenza. | Alta (`0.95`) |
| **Sandbox, Skill & MCP** | `core/plugin_sandbox.py:61-120,187-195` isola i plugin via `subprocess.Popen` + `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, ma gira con l'utente corrente (`LIMITI.md:12-14`) e lascia `JobMemoryLimit` non impostato (`:97`). `core/skills.py:81-160` gestisce `review_required` su cambio permessi; `core/skill_router.py:43-55` usa solo keyword/overlap. `core/mcp_transport.py:25-73` ha già `CircuitBreaker` + retry. | Un plugin malevolo o buggato eredita tutti i diritti su filesystem/rete dell'utente Windows; il routing delle skill degrada su richieste parafrasate o multi-intento. | Alta (`0.90`) |
| **HUD & Avatar** | `ui.py:165-177` usa `HudCanvas` + `HoloAvatar` QPainter software (`core/avatar.py:11-14`), ma `push_visemes` e `glance` non sono cablati in `ui.py:313-318` (`LIMITI.md:15-16`) e `core/viseme.py` è orfano (`00_TELEMETRIA_GROUND_TRUTH.md` sez. 7). `core/jarvis_hud.html:7,197,214` dipende da Google Fonts + Three.js CDN e incorpora `https://mira-humanoid.vercel.app` (`ui_components/hud_host.py:113,123-151`). `jarvis-hud-react/` contiene solo `dist/`. | Tre superfici UI non allineate, dipendenza da internet/terze parti (`vercel.app`, `cdnjs`, `fonts.googleapis.com`) per HUD e umanoide, e perdita della sincronia fonetica text+formant di `core/viseme.py`. | Alta (`0.95`) |

---

## 2. Visione Strategica JARVIS VIII / Mark-LV+: I 6 Pilastri

### Pilastro 1 — Kernel Event-Driven Reattivo & Task Graph Asincrono (DAG)

*(Metodologia applicata: Prompt `2594` — Event-Driven Architecture taste)*

L'attuale `main.py` mantiene un loop ibrido in cui la GUI Qt, il session loop `asyncio` (`runtime/live_session.py`), il `ProactiveEngine` su thread dedicato (`core/proactive_engine.py:96`), lo `Scheduler` a polling 1 Hz (`core/scheduler.py:171`) e la `CommandQueue` su thread bloccanti (`runtime/command_queue.py:239-328`) comunicano tramite callback ad-hoc e lock manuali. Nel frattempo, `kernel/events.py` (`EventBus`) e `kernel/lifecycle.py` (`Kernel`) esistono già ma gestiscono solo eventi minimali (`name`, `payload`, `correlation_id`) senza garanzie di consegna, né dead-letter routing.

**Evoluzione Target (JARVIS VIII):**
1. **Unificazione sul `Kernel` + `EventBus` tipizzato**: collegare `main.py` al ciclo di vita deterministico di [`kernel/lifecycle.py`](file:///c:/Users/PC/Downloads/jarvis-vii-app/kernel/lifecycle.py#L26-L71) e promuovere [`kernel/events.py`](file:///c:/Users/PC/Downloads/jarvis-vii-app/kernel/events.py#L29-L46) a **Event Envelope v1** secondo lo standard `2594`:
   - Nomi al **passato** nel linguaggio di dominio (es. `CommandReceived`, `ToolExecutionRequested`, `ToolExecutionSucceeded`, `ToolExecutionFailed`, `TurnCompleted`, `MemoryFactCommitted`), mai legati al nome della tabella o del thread produttore.
   - Envelope immutabile con: `event_id` (UUIDv7/hex), `event_type`, `schema_version` (`"1.0"`), `timestamp_utc`, `correlation_id` (ID sessione/richiesta), `causation_id` (ID evento padre), `idempotency_key`.
   - **Schema Registry & Catalogo AsyncAPI**: definire gli schemi degli eventi di kernel in `config/events_schema/` (JSON Schema validato in CI) e mantenere un catalogo vivente `docs/ASYNCAPI.yaml`.
2. **Transactional Outbox & Consumer Idempotenti**:
   - Quando un workflow o un task aggiorna lo stato su SQLite (`core/internal_workflow.py` / `core/memory_store.py`), scrivere l'evento nella stessa transazione SQLite (`outbox_events` table) prima del publish asincrono sul bus, eliminando divergenze fra stato persistito e notifiche HUD/agenti.
   - Ogni subscriber (HUD bridge, logger JSONL, pattern learner, memory indexer) traccia `processed_event_ids` (bounded LRU/SQLite) così eventuali replay o riconnessioni sono sicuri e idempotenti.
3. **Bounded Retry + Jitter & Dead-Letter Queue (DLQ)**:
   - Sostituire l'attuale `EventDispatchError` che si limita a raccogliere eccezioni sincrone (`kernel/events.py:98-99`) con retry limitati (exponential backoff + jitter) per errori transienti e instradamento verso una **DLQ** persistente in SQLite (`dead_letter_events`), esponendo metriche di `consumer_lag` e `dlq_depth` su `HudBridge`.
4. **Dal FIFO Bloccante al Task Graph Asincrono (DAG)**:
   - Sostituire la coda lineare `run_command_queue` (`runtime/command_queue.py:320`) con un **DAG Task Engine** costruito sopra `TaskManager` (`core/task_manager.py`): nodi tipizzati con `depends_on: list[str]`, `timeout_seconds`, `cancel_signal`, esecuzione parallela dei rami indipendenti (es. *ricerca web + lettura file locale*) e barriera di sincronizzazione prima della sintesi vocale finale.
   - Mantenere chiamate dirette sincrone/RPC per query a bassa latenza (`get_hud_state`, `recall_memory`, `approval_check`) senza forzare request-response attraverso code (principio `2594`).
   - Sostituire il polling `self._wake.wait(1)` di [`core/scheduler.py:171`](file:///c:/Users/PC/Downloads/jarvis-vii-app/core/scheduler.py#L171) con sleep calcolato esattamente sul `next_run - now` del primo task in heap, svegliato da evento solo su `add()`/cancellazione.

---

### Pilastro 2 — Orchestrazione Multi-Agente & Sub-Agent Nativi con Budget/Policy Guardrail

*(Metodologia applicata: Prompt `1921` — AI Agent Architect in 15 Steps)*

Oggi in JARVIS VII l'orchestrazione è divisa fra `ConversationOrchestrator` (`orchestrator/conversation.py`, scollegato e limitato a `1` tool call per round a riga 171), `TaskOrchestrator` (`core/task_orchestrator.py`, 2 worker statici), `OrchestratorAgent` (`core/agent_bus.py`, dietro flag `JARVIS_MULTI_AGENT=1`, planner Ollama max 4 task senza grafo), `ComputerLoop` (`core/computer_loop.py`) e `agents/supervisor_agent.py` (che bypassa `LLMEngine`). Inoltre i limiti in `config/llm_policy.yaml:27-28` e `config/harness_policy.yaml:33-34` sono a `0` (disattivati).

#### Design in 15 Step dell'Orchestratore Unificato (JARVIS VIII)

| Step (Prompt 1921) | Applicazione concreta su JARVIS VIII |
|---|---|
| **1. Fasi discrete** | `(a) Ingress & Context Hydration` → `(b) Intent & Risk Triage` → `(c) DAG Planning (opzionale)` → `(d) Policy & Budget Gate` → `(e) Parallel/Guarded Execution` → `(f) Result Verification` → `(g) Synthesis & Memory Commit`. |
| **2. LLM vs Script deterministico** | **Script deterministico** per: routing fast-path (`intent_router`, `geo_router`, `skill_router`), validazione JSON Schema (`capabilities.py`), calcolo budget (`llm_budget.py`), policy risk check (`ApprovalPolicy.evaluate`), redazione segreti (`redact_sensitive`). **LLM** solo per: decomposizione obiettivi ambigui, sintesi multi-fonte, generazione/fix codice, analisi visiva. |
| **3. Input/Output per fase** | Input normalizzato in `TurnEnvelope(session_id, modality, text, media_refs, correlation_id)`; ogni nodo DAG emette `StepArtifact(node_id, status, facts, evidence_refs, tokens_used, cost_usd)`. |
| **4. Tool, API & Credenziali** | Unico registro federato (`ActionRegistry` + `PluginRegistry` + `ConnectorRegistry` + `McpServer`) esposto via `Capability` contract (`core/harness/capabilities.py:43`); token risolti esclusivamente via `SecretStore` DPAPI (`core/secret_store.py`), **mai** da `os.environ` grezzo o `api_keys.json` legacy (`core/llm_engine.py:78-118`). |
| **5. Memoria & Stato** | Stato di esecuzione DAG su SQLite WAL (`workflows`, `workflow_steps`, `outbox_events` estendendo `core/internal_workflow.py`) con checkpoint atomici per step per ripresa post-crash. |
| **6. Main Agent Loop** | Unico `ConversationOrchestrator` connesso al `Kernel`: supporta **N tool call paralleli per round** (superando `len(calls) != 1` di `orchestrator/conversation.py:171`) con join asincrono e streaming verso TTS/HUD. |
| **7. Verifica post-stadio** | Ogni step critico applica il contratto `verify` già introdotto in `core/computer_loop.py:158-167` + `eval` rules di `config/harness_policy.yaml:37-57` (exit code, JSON schema, DOM selector, hash file). |
| **8. Retry, Error Handling & Fallback** | Retry limitati a max 2 tentativi per errori transienti (`regole e vincoli.md:35`), circuit breaker sui connettori (`core/mcp_transport.py:25`), fallback automatico Gemini → Ollama su quota/rete (`BrainRouter`), e nessuna ri-esecuzione cieca di tool side-effect. |
| **9. Condizioni di Stop & Rate Limit** | Hard cap configurabili e **non nulli** di default: `max_steps=12`, `max_tool_rounds=5`, `max_tokens_run` / `max_cost_day` attivi in `llm_budget.py`, cooldown per tool e rilevazione loop di chiamate identiche (estendendo `_done_calls` di `providers/engine_pipeline.py:163`). |
| **10. Human-in-the-Loop** | `ApprovalPolicy.evaluate` (`core/harness/policy.py:35`) + `confirm_gate` keyed HUD (`docs/ARCHITETTURA.md:145-165`) obbligatori per `write`/`destructive`, invio messaggi esterni, pagamenti, modifica di `regole e vincoli.md`, installazione nuovi plugin/skill. |
| **11. Logging, Metriche & Alerting** | Trace context OpenTelemetry (`providers/engine_pipeline.py:52`) propagato dal `Kernel` fino ai sub-agent e alle chiamate MCP; export verso `logs/jarvis.session.jsonl` e pannello telemetria HUD (latenza p95 per fase, costo giornaliero, DLQ depth). |
| **12. Auto-miglioramento sicuro** | Analisi offline dei fallimenti (`tool_failure`, `correction`, DLQ) che produce proposte di aggiornamento a `SKILL.md` o routing hints in stato `draft` / `review_required` (`core/skills.py:22`), mai auto-promosse in `active` senza eval suite + approvazione umana. |
| **13. Scenari di test** | Regressione policy fail-closed, budget exceeded interruption, cancellazione cooperativa a metà DAG, replay idempotente dopo crash SQLite, prompt injection da pagine web/email trattate come dati passivi. |
| **14. Struttura cartelle** | Consolidare `main.py` in `runtime/bootstrap.py`, migrare `orchestrator/` dentro il runtime attivo, riunire `core/agent_bus.py` + `core/task_orchestrator.py` + `agents/supervisor_agent.py` sotto `orchestrator/dag_planner.py` e `agents/workers/`. |
| **15. Piano incrementale** | Fasi MVP → Stable → Pro sotto flag `JARVIS_DAG_ORCHESTRATOR` (dettagliato nella Sezione 5). |

#### Evoluzione per Versioni (Deliverable Prompt `1921`)

- **🟢 MVP (Fast to Ship)**: Collegare `agents/supervisor_agent.py` e `core/task_orchestrator.py` a `LLMEngine` + `llm_budget` (eliminando il bypass `genai.Client`), attivare limiti di budget non nulli in `config/llm_policy.yaml` e `config/harness_policy.yaml`, e abilitare multi-tool call per round in `orchestrator/conversation.py`.
- **🟡 STABLE (Production Regular Use)**: Connettere `kernel/events.py` + `orchestrator/conversation.py` al runtime di `main.py` tramite `AgentRegistry` unificato, persistenza DAG su SQLite WAL con checkpoint/resume e conferma keyed HUD per ogni ramo `write`/`destructive` dei sub-agent.
- **🔵 PRO (Self-Improving & Observed)**: Sub-agent efimeri isolati con budget individuale (`token_quota`, `wall_clock_budget`), OpenTelemetry end-to-end dal microfono al worker MCP, e ciclo di auto-analisi DLQ → proposta `SKILL.md` in `review_required`.

#### Pseudocodice del Main Reactive Agent Loop (JARVIS VIII)

```python
async def run_reactive_turn(turn: TurnEnvelope, kernel: Kernel) -> None:
    await kernel.bus.publish(Event("TurnStarted", {"turn_id": turn.id}, correlation_id=turn.session_id))
    context = await kernel.memory.hydrate_context(turn.text, budget_tokens=2048)
    route = kernel.router.classify(turn.text, context)

    # Fast-path deterministico: zero LLM planning se intent+skill hanno confidenza >= 0.85
    if route.is_deterministic_fast_path():
        reply = await kernel.executor.dispatch_guarded(route.tool_call, turn.action_ctx)
        await kernel.bus.publish(Event("TurnCompleted", {"reply": reply}, correlation_id=turn.session_id))
        return

    # Pianificazione & esecuzione DAG con budget e policy gate
    plan_dag = await kernel.planner.build_dag(turn, context, max_nodes=8)
    while not plan_dag.is_finished():
        kernel.budget.assert_within_limits(turn.session_id)
        ready_nodes = plan_dag.ready_nodes()
        results = await asyncio.gather(
            *(kernel.executor.run_node_guarded(node, turn.action_ctx) for node in ready_nodes),
            return_exceptions=True,
        )
        for node, res in zip(ready_nodes, results, strict=True):
            if isinstance(res, Exception) and node.retries < 2:
                plan_dag.schedule_retry(node, backoff_with_jitter(node.retries))
            elif isinstance(res, Exception):
                await kernel.dlq.push(node, res)
                plan_dag.mark_failed_or_fallback(node, res)
            else:
                plan_dag.commit_node(node, res)  # transactional outbox in SQLite

    final_answer = await kernel.synthesizer.stream_reply(turn, plan_dag.artifacts())
    await kernel.memory.record_episode(turn, plan_dag, final_answer)  # con redact_sensitive()
    await kernel.bus.publish(Event("TurnCompleted", {"session_id": turn.session_id}, correlation_id=turn.session_id))
```

---

### Pilastro 3 — Memoria Associativa a Grafo / Episodica-Semantica Unificata

In JARVIS VII la memoria è spaccata in 4 componenti indipendenti:
1. `memory/long_term.json` (`memory/memory_manager.py:21,95-110`): KV a 6 categorie con ricerca solo lessicale e truncation guard `200_000` char.
2. `core/memory_store.py:49-149`: SQLite WAL privato (`jarvis_memory`, `jarvis_checkpoints`, `jarvis_records`, `jarvis_intellectual_events`) ma **privo di filtro `redact_sensitive`**.
3. `core/local_rag.py:49`: FTS5 BM25 su cartelle allowlisted, solo testuale.
4. `core/pattern_learner.py:13-20`: apprendimento confinato a max `100` pattern prevalentemente 3D.

Inoltre, `config/llm_policy.yaml:20` dichiara `embed: {provider: none, model: none}` e `core/llm_engine.py:171` lancia `NotImplementedError("embed non configurato: vedi TODO ADAPTER-EMBED")`.

**Architettura Target Unificata (`UnifiedMemoryEngine` in SQLite WAL):**
1. **Chiusura di `TODO ADAPTER-EMBED`**: implementare `embed()` in `core/ollama_adapter.py` (es. `nomic-embed-text` / `bge-m3` locale a costo zero e privacy totale) e in `core/gemini_adapter.py` (`text-embedding-004` fallback), pilotati da `config/llm_policy.yaml`.
2. **Tre livelli nello stesso DB cifrabile/privato** (`%LOCALAPPDATA%\Jarvis VII\state\memory_v8.sqlite3`):
   - **Memoria Episodica** (tabella `episodes`): riassunti compatti di sessioni/task, timestamp, contesto finestra/progetto, link agli artefatti prodotti.
   - **Memoria Semantica Ibrida (FTS5 + Vettori)**: mantenere `LocalRAG` FTS5 (`core/local_rag.py`) affiancato da una tabella `memory_embeddings` (ricerca coseno / `sqlite-vec` o numpy in-memory per `<50k` chunk) fusi con **Reciprocal Rank Fusion (RRF)** per recuperare fatti e documenti anche quando l'utente usa sinonimi o metafore.
   - **Grafo Associativo Leggero** (tabelle `kg_nodes`, `kg_edges`): triple `(subject, relation, object, confidence, updated_at, source_episode_id)` — ad esempio `("Progetto Jarvis", "usa_stack", "PyQt6+FastAPI")`, `("Gioco Euro Truck", "richiede_profile", "focus_mode")` — soddisfacendo finalmente il requisito di [`regole e vincoli.md:47`](file:///c:/Users/PC/Downloads/jarvis-vii-app/regole%20e%20vincoli/regole%20e%20vincoli.md#L47) ("Memoria Associativa e Collegamenti a Lungo Raggio") e riducendo i prompt statici grazie all'iniezione mirata di un **sub-grafo da 2-hop** pertinente alla richiesta.
3. **Privacy & Redazione Obbligatoria su Tutti i Canali**:
   - Portare `redact_sensitive` (`core/guardrails.py`) + la regex anti-credenziali di `memory/memory_manager.py:46-50` a livello di **Privacy Barrier unica** prima di qualunque `remember()`, `save_record()`, `index_root()` o `add_edge()`, bloccando anche i trigger sensibili (`duusuu`/`dusu`/`dusuu` citati in `regole e vincoli.md:88`).
   - Rimuovere il log dei primi 10 caratteri del Client ID Google in [`core/jarvis_runtime.py:44-51`](file:///c:/Users/PC/Downloads/jarvis-vii-app/core/jarvis_runtime.py#L44-L51).

---

### Pilastro 4 — Pipeline Hybrid Local/Cloud Voice+Vision a Bassa Latenza

Oggi [`providers/engine_pipeline.py:15-24,138-141`](file:///c:/Users/PC/Downloads/jarvis-vii-app/providers/engine_pipeline.py#L15-L24) documenta onestamente il divario: Gemini Live risponde in `0.3–0.6s`, mentre il fallback locale STT→LLM→TTS impiega `1.5–4s` perché opera in serie, attende `_VAD_SILENCE_MS = 700` ms basato su soglia energetica (`:84`), non supporta `barge_in` (`"barge_in": False`), né `resumption` (`"resumption": False`).

**Evoluzione Hybrid Target (JARVIS VIII):**
1. **Voice Streaming a Grana di Clausola (Clause-Level Pipeline)**:
   - In `PipelineEngine`, invece di attendere il completamento dell'intera risposta LLM prima di chiamare `tts.synthesize()`, instradare il flusso testuale streaming dell'LLM attraverso uno **Sentence/Clause Chunker** (`[.,!?;:\n]` oltre soglia minima di 25 caratteri) verso una coda TTS asincrona (`tts_piper.py`), riproducendo il primo segmento mentre l'LLM genera il resto. *Proiezione*: riduzione del Time-To-First-Audio locale da `1.5–4s` a `< 700–900 ms` su hardware locale (`DA VALIDARE LIVE`).
2. **VAD Neurale + Full-Duplex Barge-In Reale**:
   - Sostituire la VAD puramente energetica (`_VAD_FLOOR_MARGIN = 3.5` in `providers/engine_pipeline.py:87`) con una VAD neurale leggera locale (es. **Silero VAD** ONNX su CPU, `<1 ms` per frame da 30 ms) integrata con `EchoGuard` e `FullDuplexAudioGate` (`runtime/audio_io.py:29-30`), sbloccando `barge_in: True` anche in modalità offline e riducendo i falsi trigger da rumore ambientale (`DA VALIDARE LIVE`).
3. **Router Speculativo & Escalation Multimodale**:
   - **Tier 0 (Locale <150 ms)**: wake word + comandi naturali rapidi (`skill_router`, mappature come `"abbassa le ali" -> volume_down` in `regole e vincoli.md:91`) eseguiti senza chiamate cloud.
   - **Tier 1 (Locale LLM/VLM)**: conversazione privata, privacy-sensitive o offline via Ollama (`qwen2.5:7b` / modello locale configurabile), con supporto embedding locale e OCR locale (`core/accessibility.py`).
   - **Tier 2 (Cloud Gemini Live / Vision)**: escalation automatica quando il compito richiede ragionamento complesso, latenza sub-secondo full-duplex su rete stabile o analisi visiva profonda, governata da `llm_budget.py` e con graceful degradation verso Tier 1 su errore `429/503` o disconnessione.

---

### Pilastro 5 — Sandbox OS-Level & Ecosistema Skill/MCP Auto-Evolutivo ma Verificato

Come attestato in [`LIMITI.md:12-14`](file:///c:/Users/PC/Downloads/jarvis-vii-app/LIMITI.md#L12-L14) e verificato in [`core/plugin_sandbox.py:61-120,187-195`](file:///c:/Users/PC/Downloads/jarvis-vii-app/core/plugin_sandbox.py#L61-L120), il sandbox attuale isola l'import del plugin in un sottoprocesso Python e garantisce la terminazione dell'albero via `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, **ma gira con gli stessi privilegi dell'utente Windows** e non valorizza neppure i campi `JobMemoryLimit` / `ProcessMemoryLimit` già definiti nella struct `_JOBOBJECT_EXTENDED_LIMIT_INFORMATION` (`core/plugin_sandbox.py:97-98`).

**Evoluzione Target (JARVIS VIII):**
1. **Confinamento OS-Level Reale su Windows**:
   - **Livello 1 (Immediato su Job Object esistente)**: abilitare `JOB_OBJECT_LIMIT_JOB_MEMORY` (`JobMemoryLimit` ~512 MB), `JOB_OBJECT_LIMIT_ACTIVE_PROCESS` (cap processi figli), e `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION` nello stesso wrapper ctypes di `core/plugin_sandbox.py:79-117`.
   - **Livello 2 (Low-Integrity / AppContainer)**: avviare `_plugin_sandbox_worker.py` con **Windows Restricted Token / Low Integrity Level** o **AppContainer** con capability dichiarate nel manifest del plugin (`network: bool`, `fs_read: list[Path]`, `fs_write: list[Path]`), allineando l'enforcement OS al contratto `Capability` già modellato in `core/harness/capabilities.py:43-54` (`DA VALIDARE LIVE` su Windows 10/11).
   - **Livello 3 (Container / Sidecar)**: per esecuzione codice arbitrario (`actions/coder_agent.py`), mantenere Docker rootless/no-network (`docs/ARCHITETTURA.md:127-135`) o sidecar Rust/WASM (`sidecars/`).
2. **Ecosistema Skill/MCP Auto-Evolutivo ma Verificato**:
   - **Routing Ibrido (`SkillRouter v2`)**: combinare il matching lessicale attuale (`core/skill_router.py:38-55`) con similarità coseno su embedding della `description` + filtro sulle `capabilities` e stato del `CircuitBreaker` (`core/mcp_transport.py:25-73`) del connettore richiesto.
   - **Auto-Evoluzione Controllata (Closed-Loop Verificato)**:
     1. *Osservazione*: quando l'utente ripete una sequenza di >=3 comandi o corregge un flusso (`PatternLearner` esteso oltre il solo 3D), un job in background propone una bozza di `skills/<nome>/SKILL.md` in `status: draft`.
     2. *Verifica statica e sandboxed*: validazione frontmatter + `ApprovalPolicy` + suite di regressione `harness_suite.yaml` (`config/harness_policy.yaml:36`) + diff permessi (`SkillRegistry.diff()` in `core/skills.py:142-149`).
     3. *Promozione umana*: stato passa a `review_required`; solo dopo `SkillRegistry.approve(name, reviewer)` (click su ConfirmBanner HUD) la skill diventa `active`.
   - **Esposizione MCP Bidirezionale**: potenziare `core/mcp_server.py` (oggi `read` di default o `--allow-write`, zero `destructive`) con autenticazione per client esterni (es. VS Code / IDE) basata su token effimeri e audit unificato.

---

### Pilastro 6 — HUD Spaziale & Avatar Olografico Unificati (Apple-Level UI System 2026)

*(Metodologia applicata: Prompt `1434` — Apple-Level UI System Designer 2026 Standard)*

Oggi l'interfaccia di JARVIS VII è frammentata e visivamente sovraccarica:
- `ui.py:165-177` ospita il canvas PyQt6 `HudCanvas` con `HoloAvatar` software-rendered (`core/avatar.py`) e palette/stili inline con font `Courier New` (`core/jarvis_hud.html:231` e `ui_components/theme.py`).
- `ui.py:1390-1402` embedda `QWebEngineView` che carica `core/jarvis_hud.html` servito da `HudBridge` (`core/hud_bridge.py`).
- `core/jarvis_hud.html:7,17,70-85,197,214` importa **font da `fonts.googleapis.com`**, carica **`three.min.js` da `cdnjs.cloudflare.com`**, renderizza scanline CRT (`body::before` riga 54), e apre in iframe **`https://mira-humanoid.vercel.app`** con script di auto-click `"ENTER"` iniettato da `ui_components/hud_host.py:123-151`.
- `core/viseme.py` (`text_to_visemes`, 13 visemi articolatori indipendenti dalla lingua) è un **modulo orfano** (`00_TELEMETRIA_GROUND_TRUTH.md` sez. 7) e `push_visemes` / `glance` non sono cablati in `ui.py:313-318` (`LIMITI.md:15-16`).
- `jarvis-hud-react/` contiene solo la build compilata `dist/`, senza sorgenti nel repo.

#### Specifica UI System JARVIS VIII (Apple-Level 2026 Standard — Prompt `1434`)

1. **Product Context**:
   - *Prodotto*: Desktop Ambient OS Assistant & Spatial Telemetry HUD per Windows.
   - *Utente*: Power user / sviluppatore / creatore che usa voce, chat e automazione desktop quotidiana, spesso in modalità `focus` o `coding`.
   - *Azione primaria*: Interagire con JARVIS (voce o comando rapido) osservando a colpo d'occhio stato cognitivo, sicurezza/conferme pendenti e avanzamento dei task asincroni senza distrazione visiva.
2. **UI Overview**:
   - Sostituire l'estetica "sci-fi rumorosa" (scanline CRT su tutto lo schermo, clip-path tagliati, testo tutto maiuscolo in Courier New/Orbitron compresso) con un **Spatial Glass Telemetry System** sobrio, ad alto contrasto e completamente **local-first**: nessuna chiamata a CDN esterni (`fonts.googleapis.com`, `cdnjs`), nessun iframe verso domini esterni non controllati (`mira-humanoid.vercel.app`) per le funzioni core.
3. **Layout Architecture**:
   - **Struttura**: Griglia a 3 zone con respiro generoso (`24px` outer padding, `16px` gutter):
     - *Top Bar (`44px`)*: indicatore stato live (pillola discreta + badge privacy/microfono + costo/budget sessione), switcher Workspace (`Ambient` / `Focus` / `Coding` / `Spatial 3D`).
     - *Canvas Centrale (`1fr`)*: unica superficie adattiva che ospita **HoloAvatar 2.0** (modalità Ambient) oppure **Workspace 3D / GEV / Browser / Diff Viewer** (modalità operativa), senza sovrapporre pannelli opachi.
     - *Inspector Laterale (`340px`, collassabile con `Ctrl+\`)*: Chat unificata + Task DAG stepper + Confirmations pinned in cima (mai nascoste in log scorrevoli).
     - *Bottom Command Dock (`56px`, flottante)*: input unificato, stato microfono/wake-word, barra onda audio minimale a 60 fps.
4. **Typography System**:
   - *Font primari (bundled localmente in `assets/fonts/`)*: **Inter** (o Segoe UI Variable su Windows) per UI e chat; **JetBrains Mono** per metriche numeriche, path, log e codice (con `font-variant-numeric: tabular-nums` per evitare jitter sui gauge CPU/GPU).
   - *Scala gerarchica*:
     - `H1 / Surface Title`: `18px`, weight `600`, tracking `-0.01em`
     - `H2 / Section Header`: `12px`, weight `600`, tracking `+0.06em`, uppercase sobrio
     - `Body / Chat`: `14px`, weight `400`, line-height `1.45`
     - `Caption / Telemetry`: `12px`, weight `500`, `tabular-nums`
5. **Color System (Neutral-First, Accento Funzionale)**:
   - *Base Neutrale*: Canvas `#0A0D12`, Surface Elevated `#11161E` (`rgba(17,22,30,0.82)` con blur `16px`), Hairline Border `rgba(255,255,255,0.08)`, Text Primary `#F1F5F9`, Text Secondary `#94A3B8`, Text Muted `#64748B`.
   - *Accento Singolo Intenzionale*: `#00D4FF` (o tinta scelta dal HueWheel) riservato esclusivamente allo stato attivo, focus ring e controllo primario; eliminazione dei gradienti neon multipli e delle scanline `body::before`.
   - *Ruoli Funzionali*: Success `#10B981`, Warning/Confirm `#F59E0B`, Destructive/Error `#EF4444`.
6. **Component System**:
   - **Buttons**: Primary (riempimento accento/bianco ad alto contrasto, `8px` radius, `32px` height), Secondary (ghost con border `1px solid rgba(255,255,255,0.12)`), Destructive Confirm (sempre esplicito con countdown e contesto hash visibile).
   - **Inputs**: Command Bar pill (`10px` radius, focus ring `2px` accento, zero bordi spessi).
   - **Cards / Containers**: Bordi arrotondati consistenti (`12px`), niente `clip-path` spigolosi che tagliano il testo su DPI scalati.
   - **Navigation**: Segmented control a tab pulite (`Chat`, `Tasks`, `Memory`, `System`) al posto di bottoni compressi a `8px` (`core/jarvis_hud.html:58`).
7. **Interaction Design & Spacing Rhythm**:
   - Scala spaziatura rigorosa multipli di `4px` (`4, 8, 12, 16, 24, 32`).
   - Transizioni `150ms cubic-bezier(0.2, 0, 0, 1)`, rispettando `JARVIS_REDUCED_MOTION=1` e `prefers-reduced-motion`.
   - **Parità Avatar / Visemi**: cablare `core/viseme.py:159` (`text_to_visemes`) con il timing PCM nel flusso audio di `runtime/audio_io.py` → `HoloAvatar.step()` e al canale SSE `HudBridge` (`viseme_frame` events), e collegare `HoloAvatar.glance()` (`core/avatar.py:193`) agli eventi di focus UI (arrivo messaggio, conferma richiesta, errore tool).

---

## 3. Architettura Target Futura (JARVIS VIII / Mark-LV+)

```mermaid
flowchart TB
    subgraph UI_Layer["HUD Spaziale & Avatar Unificati (Local-First)"]
        QtShell["PyQt6 Shell & ConfirmBanner (core/confirm.py)"]
        WebHUD["HUD Locale Unificato (Zero CDN, Three.js + Fonts locali)"]
        AvatarSync["HoloAvatar + Viseme Engine (core/viseme.py + core/avatar.py)"]
        QtShell <-->|"QWebChannel / SSE Token Effimero"| WebHUD
        WebHUD <-->|"viseme_frame / glance"| AvatarSync
    end

    subgraph Kernel_Bus["Kernel Reattivo & Event Mesh (kernel/)"]
        Lifecycle["Kernel Lifecycle (start / reverse close)"]
        EventBus["EventBus v1 (Envelope + Correlation + DLQ)"]
        Outbox["SQLite Transactional Outbox"]
        Scheduler["Event-Driven Heap Scheduler"]
        Lifecycle --- EventBus
        Outbox --> EventBus
    end

    subgraph Orchestration["Orchestrazione Multi-Agente & Guardrail"]
        ConvOrch["ConversationOrchestrator (N parallel tool-calls)"]
        DAGPlanner["DAG Task Engine (TaskManager + AgentRegistry)"]
        PolicyGate["ApprovalPolicy + BudgetGuard (core/harness/policy.py + llm_budget)"]
        ConvOrch --> PolicyGate
        DAGPlanner --> PolicyGate
    end

    subgraph Cognitive_Audio["Pipeline Hybrid Voice + Vision"]
        AudioIn["Audio IO + Silero VAD + EchoGuard"]
        SpecRouter["Tiered Router: Local Fast-Path -> Ollama -> Gemini Live"]
        StreamTTS["Clause-Streaming TTS (Piper / Live Audio)"]
        AudioIn --> SpecRouter --> StreamTTS
    end

    subgraph Memory_Graph["Memoria Unificata & Privacy Barrier"]
        Redactor["Privacy Barrier (redact_sensitive + credenziali)"]
        SQLiteMem["SQLite WAL: Episodic + FTS5 + Embeddings (ADAPTER-EMBED)"]
        KGGraph["Associative Knowledge Graph (kg_nodes / kg_edges)"]
        Redactor --> SQLiteMem
        Redactor --> KGGraph
    end

    subgraph Execution_Sandbox["Esecuzione Isolata & Ecosistema Skill/MCP"]
        WinSandbox["Plugin Sandbox (JobMemoryLimit + Restricted Token / AppContainer)"]
        SkillEngine["SkillRegistry + Hybrid SkillRouter (review_required gate)"]
        MCPClient["MCP Client + CircuitBreaker (stdio / HTTPS)"]
        DockerCoder["Docker No-Net Sandbox (coder_agent)"]
    end

    UI_Layer <-->|"Comandi / Stato / Conferme"| Kernel_Bus
    Cognitive_Audio <-->|"Turn Events / Audio"| Kernel_Bus
    Kernel_Bus <--> Orchestration
    Orchestration <--> Memory_Graph
    Orchestration -->|"Verified ToolCall"| Execution_Sandbox
```

---

## 4. Scommesse ad Alta Leva vs Trappole da Evitare

Coerentemente con la **Regola #9** di [`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:29`](file:///c:/Users/PC/Downloads/jarvis-vii-app/JARVIS_FILE_IMPLEMENTATIVO_MASTER.md#L29) (*"niente trading/esecuzione ordini, niente OAuth fragili all'inizio, niente smart home senza dispositivi, niente troppi plugin insieme"*) e con i confini di `LIMITI.md`:

| Categoria | Scelta | Motivazione ancorata al codice di JARVIS VII | Impatto atteso |
|---|---|---|---|
| **Scommessa #1 (Alta Leva)** | **Collegare `kernel/` + `orchestrator/` a `main.py` e unificare i 4 orchestratori** | Il codice di `EventBus`, `Kernel`, `ConversationOrchestrator`, `AgentRegistry` e `ApprovalPolicy` esiste ed è già testato (`docs/MODULE_TRIAGE.md:7`). Sostituire progressivamente `CommandQueue` evita riscritture da zero. | Altissimo: sblocca DAG paralleli, rimuove duplicazioni e abbatte i deadlock FIFO. |
| **Scommessa #2 (Alta Leva)** | **Implementare `ADAPTER-EMBED` locale + `redact_sensitive` in `MemoryStore` + mini-grafo KG in SQLite** | `core/llm_engine.py:171` ha già il gancio pronto e `core/memory_store.py` + `core/local_rag.py` sono già in SQLite WAL. | Alto: trasforma la memoria lessicale in vera memoria associativa privacy-safe offline. |
| **Scommessa #3 (Alta Leva)** | **Clause-Streaming TTS + Silero VAD in `PipelineEngine`** | `providers/engine_pipeline.py` rispetta già l'interfaccia Live di `main.py` (`engine_pipeline.py:10-13`); ottimizzarlo rende l'uso offline/fallback comparabile a Gemini Live. | Alto: abbatte la latenza percepita locale da `1.5–4s` a `<1s` (`DA VALIDARE LIVE`). |
| **Scommessa #4 (Alta Leva)** | **Cablare `core/viseme.py` + rimuovere CDN/iframe esterni dall'HUD** | `core/viseme.py` e `core/avatar.py` sono già pronti e documentati ma scollegati; rimuovere `cdnjs`/`fonts.googleapis`/`vercel.app` rende l'HUD deterministico, veloce e offline-ready. | Alto: UX coerente, avvio più rapido, zero leakage verso terze parti. |
| **Trappola #1 (Da Evitare)** | **Microservizi distribuiti / Kafka / Redis / Kubernetes** | JARVIS è un assistente desktop single-machine su Windows (`LIMITI.md`, `JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:91`). Aggiungere broker esterni distruggerebbe il cold-boot e la semplicità di installazione. | Negativo: overhead operativo senza benefici. |
| **Trappola #2 (Da Evitare)** | **Trading automatico / Smart Home / Decine di connettori OAuth non validati** | Vietato esplicitamente da Regola #9 (`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:29`) e da `LIMITI.md:5-9` (i workflow n8n reali non sono nemmeno ancora mappati). | Negativo: fragilità auth, rischi finanziari/fisici reali. |
| **Trappola #3 (Da Evitare)** | **Auto-modifica autonoma di codice core o promozione automatica di skill senza gate umano** | Viola `regole e vincoli.md:39` e l'invariante di `core/skills.py:136-159` (`review_required` → `approve`). | Critico: rischio escalation privilegi e regressioni silenziose. |
| **Trappola #4 (Da Evitare)** | **Riscrivere `main.py` (5529 LOC) e `ui.py` (5028 LOC) in un "Big Bang"** | La Fase 3/4 ha dimostrato che l'estrazione incrementale dietro interfacce stabili (`runtime/`, `ui_components/`) mantiene verde la suite di test. | Negativo: alto rischio di regressioni su audio/Qt/guardrail. |

---

## 5. Blueprint di Validazione Incrementale (Zero Regressioni su JARVIS VII)

Ogni salto evolutivo deve seguire il **Ciclo Obbligatorio F1→F8** di [`JARVIS_FILE_IMPLEMENTATIVO_MASTER.md:33-138`](file:///c:/Users/PC/Downloads/jarvis-vii-app/JARVIS_FILE_IMPLEMENTATIVO_MASTER.md#L33-L138), dietro feature flag dedicati (`JARVIS_*`) e con rollback immediato:

| Ondata | Obiettivo Next-Gen | Feature Flag / Gate | Criterio di Chiusura (F6/F7) | Piano di Rollback |
|---|---|---|---|---|
| **Wave 0 (Prerequisito)** | Fix bug `HudBridge` POST 403 (`WinError 10053`), rimozione log prefisso client ID (`jarvis_runtime.py:45-51`), attivazione budget non-zero e routing di `supervisor_agent.py` su `LLMEngine`. | Nessun nuovo flag (fix diretti) | `pytest` 100% verde su `test_audit_remediation.py`, `test_llm_budget*`, test unitari senza regressioni. | Revert singolo commit su branch `fix/nextgen-wave0`. |
| **Wave 1 (Memory & Privacy)** | Implementazione `ADAPTER-EMBED` (Ollama/Gemini), `redact_sensitive` in `core/memory_store.py`, tabelle `episodes` + `kg_nodes`/`kg_edges` e ricerca ibrida RRF in `LocalRAG`. | `JARVIS_MEMORY_GRAPH=1` (default `0` in rollout) | Test di redazione segreti su tutte le write SQLite, test recall associativo 2-hop, benchmark latenza query `<30 ms` su 10k record. | Disattivare flag → fallback automatico su `memory_manager.py` + FTS5. |
| **Wave 2 (Kernel & DAG)** | Collegamento `kernel/` + `orchestrator/conversation.py` (multi-tool round) in `main.py`; Event Envelope v1 + Outbox SQLite + DLQ; Heap Scheduler senza polling 1 Hz. | `JARVIS_KERNEL_LOOP=1` (default `0` in rollout) | Test integrazione crash-recovery outbox, test cancellazione cooperativa DAG multi-ramo, 0 deadlock FIFO. | `JARVIS_KERNEL_LOOP=0` ripristina `runtime/command_queue.py`. |
| **Wave 3 (Voice Streaming)** | Clause-streaming TTS in `PipelineEngine` + Silero VAD + `barge_in: True` locale + router speculativo Tier 0/1/2. | `JARVIS_LOCAL_STREAMING=1` | Test mock streaming chunked + test **DA VALIDARE LIVE** con microfono/speaker reali per latenza TTFA e non-interferenza self-echo. | `JARVIS_LOCAL_STREAMING=0` torna a `PipelineEngine` batch. |
| **Wave 4 (OS Sandbox & Skill v2)** | `JobMemoryLimit` + Restricted Token/Low-Integrity in `core/plugin_sandbox.py`; `SkillRouter` semantico-ibrido; auto-bozza `SKILL.md` in `draft`/`review_required`. | `JARVIS_SANDBOX_STRICT=1` | Test negazione scrittura fuori allowlist dal worker sandbox; verifica flusso `draft` → `review_required` → `approve` umano. | `JARVIS_SANDBOX_STRICT=0` mantiene solo Job Object kill-on-close. |
| **Wave 5 (Apple-Level Unified HUD)** | Unificazione UI system locale (bundle Three.js/font locali, rimozione dipendenza `mira-humanoid.vercel.app` dal core, cablaggio `core/viseme.py` + `glance()` in `ui.py` e HUD). | `JARVIS_HUD_V8=1` | Test QWebEngine / SSE token senza errori di rete offline; validazione visuale + lip-sync **DA VALIDARE LIVE**. | `JARVIS_HUD_V8=0` mantiene HUD/canvas attuali. |

---

## 6. Elementi `DA VALIDARE LIVE` (Fuori Portata Statica / Mock)

In ottemperanza alla Regola #4 e a [`LIMITI.md`](file:///c:/Users/PC/Downloads/jarvis-vii-app/LIMITI.md#L1-L20), i seguenti aspetti **non sono verificabili staticamente né tramite unit test mockati** e richiedono validazione su hardware/servizi reali:

1. **Latenza reale Voice Pipeline Locale (`PipelineEngine`)**: misurazione effettiva del Time-To-First-Audio con microfono reale, Whisper/Silero VAD, Ollama (`qwen2.5:7b` o equivalente) e Piper TTS su CPU/GPU della macchina target (`DA VALIDARE LIVE`).
2. **Barge-In & Self-Echo Cancellation in Full-Duplex**: comportamento acustico reale di `EchoGuard` + `FullDuplexAudioGate` (`runtime/audio_io.py:29-30`) con altoparlanti aperti e microfono vicino (`DA VALIDARE LIVE`).
3. **Sincronia Labiale Visemi + `HoloAvatar.glance()`**: fluidità a 30–60 FPS di Qt `QPainter` (`core/avatar.py`) e sincronia fra `core/viseme.py` e flusso PCM reale in riproduzione (`DA VALIDARE LIVE`).
4. **Rendering WebGL / QWebEngine & Viewer 3D su GPU**: comportamento reale di `QWebEngineView`, `viewer3d` (i 3 test `needs_local_gpu_stack` citati in `LIMITI.md:23-25`) e rimozione di `mira-humanoid.vercel.app` su driver GPU Windows (`DA VALIDARE LIVE`).
5. **Confinamento OS-Level Windows (AppContainer / Restricted Token)**: compatibilità dei plugin esistenti (es. `spotify_music_control.py`, `gev_plugin.py` che avvia Node/Vite) quando eseguiti sotto token ristretto o Low Integrity (`DA VALIDARE LIVE`).
6. **Workflow n8n reali & Connettori OAuth**: verifica end-to-end contro l'istanza `jarvis9090.app.n8n.cloud` (`LIMITI.md:5-9`) e flussi OAuth reali (`core/oauth_flow.py`), attualmente non osservabili (`DA VALIDARE LIVE`).
7. **Dashboard HTTPS & Audio Mobile (`WS /ws/phone-audio`)**: avvio TLS su porta `8001` da browser mobile reale e latenza invio frame PCM telefonici (`LIMITI.md:17-18`, `DA VALIDARE LIVE`).

---

## 7. Checklist Operativa (`TODO_deep-research-agent` Integrato)

> [!NOTE]
> Secondo il Prompt `1428`, le risultanze devono produrre una checklist codificabile e tracciabile. Per rispettare la regola di non scrivere file fuori da `docs/04-analisi-e-audit/analisi-tappeto-2026-12-02/08_VISIONARIO_NEXTGEN.md`, la checklist è inclusa direttamente qui sotto con ID stabili `TASK-X.Y`.

### Gruppo 1 — Stabilizzazione Fondamenta & Sicurezza Immediata (Wave 0)
- [ ] **TASK-1.1**: Correggere `core/hud_bridge.py:238-239` drenando/gestendo correttamente le richieste POST non autorizzate prima del `send_error(403)` per eliminare `ConnectionAbortedError [WinError 10053]` in `tests/test_audit_remediation.py:205`.
- [ ] **TASK-1.2**: Rimuovere il log parziale del `JARVIS_GOOGLE_CLIENT_ID` in `core/jarvis_runtime.py:44-51`.
- [ ] **TASK-1.3**: Configurare limiti non nulli di default per `max_tokens_session` / `max_cost_day` in `config/llm_policy.yaml:27-28` e `max_tokens_run` / `max_cost_run` in `config/harness_policy.yaml:33-34`.
- [ ] **TASK-1.4**: Migrare `agents/supervisor_agent.py:18-25` da `genai.Client` diretto a `LLMEngine` con tracciamento `llm_budget`.

### Gruppo 2 — Kernel Event-Driven & Orchestrazione DAG (Wave 1–2)
- [ ] **TASK-2.1**: Estendere `kernel/events.py` con Event Envelope v1 (`event_id`, `schema_version`, `timestamp_utc`, `correlation_id`, `causation_id`, `idempotency_key`) e pubblicare `docs/ASYNCAPI.yaml`.
- [ ] **TASK-2.2**: Aggiungere tabella `outbox_events` e `dead_letter_events` in SQLite WAL (`core/internal_workflow.py` / `core/memory_store.py`) con worker outbox e retry bounded+jitter.
- [ ] **TASK-2.3**: Sostituire `run_command_queue` (`runtime/command_queue.py`) con il ponte verso `kernel/lifecycle.py` + `orchestrator/conversation.py` abilitando `N` tool-call paralleli per round (`orchestrator/conversation.py:171`).
- [ ] **TASK-2.4**: Sostituire il polling `1s` di `core/scheduler.py:171` con attesa event-driven sul prossimo `next_run` e salvataggio incrementale.

### Gruppo 3 — Memoria Associativa & Privacy Barrier (Wave 1)
- [ ] **TASK-3.1**: Applicare `redact_sensitive` (`core/guardrails.py`) e la guardia anti-credenziali su ogni `remember()` / `save_record()` / `record_event()` in `core/memory_store.py`.
- [ ] **TASK-3.2**: Implementare `ADAPTER-EMBED` (`core/llm_engine.py:171`) su `OllamaAdapter` e `GeminiAdapter` abilitando il ruolo `embed` in `config/llm_policy.yaml:20`.
- [ ] **TASK-3.3**: Unificare `memory/memory_manager.py`, `core/memory_store.py` e `core/local_rag.py` aggiungendo tabelle `episodes`, `memory_embeddings` e `kg_nodes`/`kg_edges` con retrieval ibrido RRF + 2-hop graph context.

### Gruppo 4 — Hybrid Voice+Vision, Sandbox OS & HUD 2026 (Wave 3–5)
- [ ] **TASK-4.1**: Implementare clause-level streaming TTS e Silero VAD in `providers/engine_pipeline.py` per sbloccare `barge_in: True` locale (`DA VALIDARE LIVE`).
- [ ] **TASK-4.2**: Rafforzare `core/plugin_sandbox.py:79-117` con `JobMemoryLimit`, `ActiveProcessLimit` e profilazione per Restricted Token / AppContainer Windows (`DA VALIDARE LIVE`).
- [ ] **TASK-4.3**: Aggiornare `core/skill_router.py` a routing ibrido embedding+capability e collegare `PatternLearner` alla generazione di bozze `SKILL.md` in stato `review_required`.
- [ ] **TASK-4.4**: Eliminare i CDN esterni (`fonts.googleapis.com`, `cdnjs.cloudflare.com`) e la dipendenza core da `mira-humanoid.vercel.app` in `core/jarvis_hud.html` e `ui_components/hud_host.py`, adottando il design system Apple-Level 2026.
- [ ] **TASK-4.5**: Cablare `core/viseme.py:159` (`text_to_visemes`) e `HoloAvatar.glance()` (`core/avatar.py:193`) nel ciclo di `ui.py:313-318` e negli eventi SSE di `core/hud_bridge.py` (`DA VALIDARE LIVE`).

---

## 8. Raccomandazioni Prioritarie per il Master Report

| Priorità | Raccomandazione | Impatto | Rischio | Sforzo stimato |
|---|---|---|---|---|
| **1 (P0)** | **Unificare il runtime sul nucleo `kernel/` + `orchestrator/`** superando la coda FIFO sincrona e consolidando `TaskOrchestrator`, `AgentBus` e `supervisor_agent.py`. | Elimina 4 meccanismi divergenti e abilita esecuzione asincrona parallela + DAG. | Medio (richiede feature flag e test di non-regressione su `main.py`). | Alto |
| **2 (P0)** | **Implementare `ADAPTER-EMBED`, `redact_sensitive` in `MemoryStore` e Grafo Associativo SQLite**. | Unifica i 4 silo di memoria, abilita recall semantico-associativo e chiude gap di privacy. | Basso-Medio (SQLite WAL già presente). | Medio |
| **3 (P1)** | **Attivare Budget Guard reali (`llm_policy.yaml`, `harness_policy.yaml`) e chiusura `supervisor_agent.py` bypass**. | Previene runaway token/costi in ambienti multi-agente autonomi. | Basso. | Basso |
| **4 (P1)** | **Abilitare Clause-Streaming TTS + Silero VAD in `PipelineEngine`**. | Riduce latenza offline da `1.5–4s` a sub-secondo con barge-in reale (`DA VALIDARE LIVE`). | Medio (tuning audio/echo hardware). | Medio |
| **5 (P1)** | **Elevare `plugin_sandbox.py` con `JobMemoryLimit` + Restricted Token/AppContainer e `SkillRouter` ibrido**. | Confinamento OS reale su FS/rete e auto-evoluzione skill sicura via gate `review_required`. | Medio (compatibilità plugin Windows). | Medio-Alto |
| **6 (P1/P2)** | **Unificare HUD Local-First (Apple-Level 2026) + cablare `core/viseme.py` / `glance()` + fix `HudBridge` 403 (`WinError 10053`)**. | Zero dipendenze CDN/iframe esterni, UI pulita ad alta leggibilità e lip-sync reale. | Basso-Medio (`DA VALIDARE LIVE` su GPU/QtWebEngine). | Medio-Alto |
