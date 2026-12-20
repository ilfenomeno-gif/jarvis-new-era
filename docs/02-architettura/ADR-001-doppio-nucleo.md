# ADR-001 – Risoluzione del doppio nucleo architetturale (Runtime desktop vs Nucleo esagonale)

| Campo | Valore |
|---|---|
| **ID** | `ADR-001` |
| **Titolo** | Risoluzione del doppio nucleo architetturale (Runtime desktop vs Nucleo esagonale) |
| **Stato** | **Firmato — Opzione A (Strangler Fig)** |
| **Riferimento** | [JARVIS_VII_Analisi_e_Root_Map_v2.md](../../JARVIS_VII_Analisi_e_Root_Map_v2.md) |
| **Condizione di chiusura** | Firma formale congiunta di `ADR-001` e `ADR-002` (Gate G0) |
| **Workstream bloccati** | `WS-1`, `WS-2`, `WS-3`, `WS-4`, `WS-5` (nessun WS di Cycle 0 parte senza firma) |
| **Decisione correlata** | `ADR-002` (scelta del vector store unico — bloccante insieme a `ADR-001` per Gate G0) |

---

## 1. Contesto e stato fattuale verificato nel repository

Dalla lettura diretta dei file del repository e da [MODULE_TRIAGE.md](./MODULE_TRIAGE.md) emergono **due nuclei architetturali coesistenti e non collegati** sul percorso critico di esecuzione:

### Mondo A — Runtime desktop attivo

- **`main.py`** (`6.107` righe): entrypoint desktop principale (`JarvisLive`, loop vocale/testo, wiring runtime verso UI e provider).
- **`runtime/`** (`live_session.py`, `tool_dispatcher.py`, `command_queue.py`, `audio_io.py`): moduli estratti da `main.py` per gestione sessione live, dispatch tool, coda comandi e I/O audio.
- **`core/`** (`guardrails.py`, `action_loader.py`, `plugin_loader.py`, `plugin_sandbox.py`, `hud_bridge.py`, `tool_server.py`, `internal_workflow`, ecc.): policy di sicurezza, loader azioni/plugin, sandbox Windows Job Object e bridge HTTP/SSE.
- **`agents/supervisor_agent.py`** (`71` righe): wrapper JSON cloud-only su `gemini-flash-latest`, privo di router deterministico locale o circuit breaker.

### Mondo B — Nucleo esagonale isolato (e servizi collegati)

- **`capabilities/providers.py`**: già layer canonico dei protocolli (`Engine`, `LLM`, `STT`, `TTS`, `FunctionCall`, `Msg`, `Transcription`, `ServerContent`, `ToolCall`), con **zero import da `providers.*`** (regola verificata da `tests/test_architecture_boundaries.py`). `providers/base.py` li ri-esporta per retrocompatibilità.
- **`kernel/`**: `events.py` (`EventEnvelope`) e `dag.py` (`DAGTaskEngine` asincrono con rilevamento cicli).
- **`orchestrator/`**:
  - `conversation.py` (`ConversationOrchestrator` per conversazione headless indipendente dalla UI Qt).
  - `plugins.py` (`43` righe): `AgentRegistry` già tipizzato su `ToolCall`, `ToolReply`, `ActionContext` e `AgentPlugin`, con controllo di unicità dei nomi e verifica corrispondenza `call_id`/`name`.
- **`adapters/terminal.py`**: `GuardedTerminalAdapter`, anti-corruption layer che adatta `core.terminal_agent.TerminalAgent` a `capabilities.terminal`, traducendo `OverrideRequired` / `CommandBlocked` in eccezioni di capability.
- **`server/app.py`** (`169` righe, porta default `8768`): microservizio FastAPI headless con `TaskQueue` SQLite e `HeartbeatService` (`max_rows=10_000`). **Nota fattuale:** `server/app.py` importa `core.internal_workflow` e i propri moduli (`server.health`, `server.heartbeat`, `server.queue`), ma **non** importa direttamente `orchestrator/`.

### Perché questa decisione è bloccante per Cycle 0

I workstream `WS-2` (memoria unificata), `WS-3` (AgentRegistry e router deterministico) e `WS-4` (classificazione T0–T3, policy engine e HITL sincrono) richiedono **un solo owner architetturale** per contratti, registro agenti e punto unico di dispatch. Procedere senza chiudere `ADR-001` produrrebbe una terza architettura parallela e duplicherebbe registry, policy e test.

---

## 2. Opzioni a confronto

### Opzione A — Convergenza incrementale (*Strangler Fig* sul nucleo esagonale)

**Descrizione tecnica:** nessuna riscrittura *big-bang* di `main.py`. I nuovi moduli di Cycle 0 nascono nei confini puliti già esistenti:
- **`capabilities/`** ospita i protocolli e le interfacce astratte (provider, memoria, policy, agenti).
- **`orchestrator/`** ospita l'estensione di `AgentRegistry` e il router deterministico (`WS-3.1`, `WS-3.2`).
- **`kernel/`** ospita primitive di eventi (`EventEnvelope`) e orchestrazione DAG (`DAGTaskEngine`).
- **`adapters/`** ospita i bridge verso implementazioni concrete e legacy (`core/guardrails.py`, `WS-2`, `core.terminal_agent`).
- **`runtime/tool_dispatcher.py`** funge da unico bridge sottile di ingresso dal loop desktop di `main.py` verso il nucleo esagonale, dietro feature flag (`router.v2`, `verify.v1`).

| Aspetto | Valutazione |
|---|---|
| **Pro** | Contenimento della crescita di `main.py` (`6.107` LOC); riuso di `capabilities/providers.py`, `orchestrator/plugins.py`, `kernel/dag.py`, `adapters/terminal.py` e dei relativi test già esistenti; testabilità headless in `pytest` puro senza `PyQt6`; percorso pulito per future modalità server/CLI. |
| **Contro** | Introduce un layer di bridging esplicito (`runtime/tool_dispatcher.py ↔ orchestrator/`); richiede disciplina sui boundary (`tests/test_architecture_boundaries.py`). |
| **Rischi** | Possibile sovra-ingegneria del bridge o leggera complessità di debugging tra due layer durante la transizione. |
| **Costo iniziale pre-WS** | **1–2 giorni-uomo** per il bridge minimale in `runtime/tool_dispatcher.py` + test di boundary e contratto. |

### Opzione B — Consolidamento su `main.py` + `runtime/` + `core/` e archiviazione del nucleo esagonale

**Descrizione tecnica:** `main.py` + `runtime/` + `core/` restano l'unico nucleo di produzione. `server/app.py` continua a funzionare invariato (dipende già solo da `core.internal_workflow`). I protocolli di `capabilities/providers.py` vengono mantenuti come solo file tipi oppure riassorbiti in `providers/base.py`. `WS-2`, `WS-3` e `WS-4` vengono sviluppati interamente in `core/` e `runtime/`, mentre `orchestrator/`, `adapters/`, `kernel/` e i relativi test vengono archiviati/rimossi.

| Aspetto | Valutazione |
|---|---|
| **Pro** | Un solo stile architetturale nel breve periodo; nessun layer di adattamento tra `runtime/` e `orchestrator/`; curva di onboarding leggermente più piatta nel brevissimo termine. |
| **Contro** | Accresce ulteriormente `core/` e il rischio di ri-accoppiamento con `main.py` (`6.107` LOC); butta codice già scritto e testato (`orchestrator/plugins.py`, `kernel/dag.py`, `adapters/terminal.py`, `test_headless_conversation.py`, `test_orchestrator_agent_integration.py`, `test_harness_h2.py`); rende più costoso testare `WS-2/3/4` senza ambiente Qt/desktop. |
| **Rischi** | Debito tecnico crescente sul monolite desktop; rifacimento successivo necessario se si vorrà esporre il router/memoria anche da `server/app.py`. |
| **Costo iniziale pre-WS** | **1–2 giorni-uomo** per consolidare i tipi, rimuovere i moduli con `git rm` tracciato e aggiornare test/documentazione. |

---

## 3. Criteri di scelta misurabili (Matrice decisionale)

Scala punteggi: `1` (sfavorevole) → `5` (ottimale). Pesi sommati al `100%`.

| Criterio | Peso | Misura oggettiva | Opzione A | Opzione B | Note fattuali |
|---|---:|---|---:|---:|---|
| **Costo di abilitazione pre-WS** | 20% | Giorni-uomo stimati prima di avviare `WS-1..WS-5` | 4 (`0.80`) | 4 (`0.80`) | Entrambe richiedono ~1–2 g/u di preparazione (bridge vs cleanup/rimozione) |
| **Testabilità headless senza Qt/GUI** | 20% | Quota di `WS-2/3/4` eseguibile in `pytest` puro senza `PyQt6` | 5 (`1.00`) | 2 (`0.40`) | `orchestrator/` e `capabilities/` sono già isolati da `PyQt6` |
| **Contenimento crescita `main.py` (`6.107` LOC)** | 20% | Delta LOC in `main.py` durante Cycle 0 (target: ≤ 0 o solo wiring minimale) | 5 (`1.00`) | 2 (`0.40`) | `A` sposta logica in `orchestrator/`/`adapters/`; `B` concentra tutto in `core/`/`main.py` |
| **Overhead runtime (RAM / latenza dispatch)** | 15% | Latenza aggiunta per dispatch in-process (`< 1 ms`), LLM extra in RAM (`0`) | 4 (`0.60`) | 5 (`0.75`) | Chiamate async Python in-process in `A` hanno overhead trascurabile ma > 0 rispetto a chiamata diretta in `B` |
| **Riuso codice già testato** | 15% | Numero di moduli/test esistenti preservati (`capabilities/`, `orchestrator/`, `kernel/`, `adapters/`) | 5 (`0.75`) | 1 (`0.15`) | `B` archivia/rimuove `orchestrator/`, `kernel/`, `adapters/` e relativi test |
| **Rischio regressione su runtime desktop attuale** | 10% | Superficie di modifica iniziale in `main.py` / `ui.py` | 4 (`0.40`) | 3 (`0.30`) | `A` usa feature flag nel solo bridge `runtime/tool_dispatcher.py` |
| **Totale ponderato** | **100%** | — | **`4.55`** | **`2.80`** | — |

### Raccomandazione tecnica

**Raccomandazione: Opzione A — Convergenza incrementale (*Strangler Fig* sul nucleo esagonale).**

> **Clausola di uscita oggettiva (*kill-switch*):** se durante la fase preparatoria il bridge `runtime/tool_dispatcher.py ↔ orchestrator/` richiede **più di 3 giorni-uomo** oppure introduce regressioni nella suite `pytest` non risolvibili prima della chiusura del Gate G0, la decisione decade automaticamente e si esegue il fallback controllato su **Opzione B**.

---

## 4. Conseguenze e mappa di ownership dei moduli

### Sede canonica dei workstream (confronto A vs B)

| Workstream | Sede canonica — Opzione A *(raccomandata)* | Sede canonica — Opzione B *(fallback)* |
|---|---|---|
| **WS-1 (Voice Local)** | `providers/stt_whisper.py` + `Piper` conformi ai protocolli in `capabilities/providers.py` | `providers/stt_whisper.py` + `Piper` con protocolli in `providers/base.py` |
| **WS-2 (Unified Local Memory)** | Interfacce in `capabilities/` + implementazione locale in `adapters/`/`memory/` (motore unico da `ADR-002`) + estensione `skills/*/SKILL.md` | Implementazione diretta in `memory/` + `plugins/memory_rag.py` (motore unico da `ADR-002`) + estensione `skills/*/SKILL.md` |
| **WS-3 (Multi-Agent Router)** | `orchestrator/plugins.py` (`AgentRegistry`) + router deterministico in `orchestrator/` + bridge in `runtime/tool_dispatcher.py` | Nuovo `core/router.py` collegato a `runtime/tool_dispatcher.py` |
| **WS-4 (Independent Verification)** | Regole e policy simboliche in `core/guardrails.py` esposte via adapter al dispatch di `orchestrator/`; HITL sincrono nel layer di runtime | Policy e gate HITL sincrono interamente in `core/guardrails.py` + `runtime/tool_dispatcher.py` |
| **WS-5 (Task-Level Evaluation)** | `tests/` / `benchmarks/` (suite snella eseguibile headless contro `orchestrator/` e e2e contro il desktop) | `tests/` / `benchmarks/` (eseguibile contro `core/`/`runtime/` e e2e contro il desktop) |

### Regole di dipendenza vincolanti

1. **Inversione delle dipendenze (verificata da `tests/test_architecture_boundaries.py`):**
   - `capabilities/` ha **0 import** da `providers/`, `main.py`, `ui.py` e `PyQt6`.
   - Nessun import circolare tra `core/` e `orchestrator/`.
2. **Invarianza dei servizi periferici:**
   - `server/app.py` (porta `8768`, dipendente da `core.internal_workflow`) resta operativo in entrambe le opzioni.
   - `sidecars/` (`.NET` / `Rust`) resta opzionale e fuori dal cold-boot desktop in entrambe le opzioni.
3. **Nessun impatto sul perimetro WS:** `ADR-001` definisce *dove* vivono `WS-1..WS-5`, senza aggiungere nuovi workstream.

---

## 5. Piano operativo

### Tracciato A — Migrazione incrementale (*Strangler Fig*, se approvata Opzione A)

1. **Fase A1 — Bridge e `AgentRegistry` (`pre-WS-3`):**
   - Estendere `orchestrator/plugins.py` (`AgentRegistry`) con metadati `capabilities`, `cost`, `latency_class` e `risk_level` (allineati a `WS-4.1`).
   - Collegare `runtime/tool_dispatcher.py` a `AgentRegistry` tramite bridge sottile controllato dal feature flag `router.v2` (default `off` fino a verifica verde).
   - Verificare con `tests/test_architecture_boundaries.py` e test di dispatch headless (`< 1 ms` overhead in-process).
2. **Fase A2 — Policy T0–T3 e gate sincrono (`WS-4`):**
   - Implementare adapter di policy tra il punto unico di dispatch in `orchestrator/` e `core/guardrails.py`.
   - Collegare l'approvazione HITL sincrona per T2 irreversibili e T3, rispettando `T-HITL-TO` (`Tabella §0` della v2).
3. **Fase A3 — Contratti memoria (`WS-2`):**
   - Definire interfacce di memoria episodica/semantica in `capabilities/` e collegare l'implementazione locale scelta in `ADR-002` tramite adapter.
4. **Fase A4 — Riduzione progressiva legacy (`post-Cycle 1`):**
   - Spostare blocchi legacy da `main.py` verso `orchestrator/`/`runtime/` solo a copertura `WS-5` verde, evitando modifiche invasive non necessarie al runtime desktop.

**Rollback Tracciato A (zero-downtime sul desktop):**
1. Disattivare i feature flag (`router.v2 = false`, `verify.v1 = false`): `runtime/tool_dispatcher.py` torna immediatamente al percorso legacy di `main.py`/`core/` senza perdita di dati.
2. Se il bridge o l'estensione di `orchestrator/plugins.py` causa regressioni bloccanti non risolvibili, eseguire `git revert` del solo commit di bridge in `runtime/tool_dispatcher.py` (il nucleo esagonale torna isolato) e attivare il *kill-switch* verso il Tracciato B.

### Tracciato B — Archiviazione controllata (se approvata Opzione B o scattato *kill-switch*)

1. **Fase B1 — Consolidamento contratti:**
   - Consolidare i protocolli di `capabilities/providers.py` in `providers/base.py` (oppure mantenere il solo modulo tipi privo di dipendenze) e verificare zero import rotti in `server/` e `core/`.
2. **Fase B2 — Sede unica in `core/`:**
   - Implementare `AgentRegistry` e router deterministico direttamente in `core/router.py` e policy T0–T3 + HITL sincrono in `core/guardrails.py`.
3. **Fase B3 — Rimozione tracciata:**
   - Rimuovere `orchestrator/`, `adapters/`, `kernel/` e i soli test esclusivi di quei moduli con `git rm` in un commit atomico dedicato (facilmente reversibile via `git revert`).
4. **Fase B4 — Allineamento documentazione e gate:**
   - Aggiornare [MODULE_TRIAGE.md](./MODULE_TRIAGE.md), [MANUALE_AMBIENTAZIONE.md](../../MANUALE_AMBIENTAZIONE.md) e `tests/test_architecture_boundaries.py`.

---

## 6. Decisione e firma Gate G0

> Il Gate G0 si chiude esclusivamente con la firma formale di entrambi gli ADR (`ADR-001` e `ADR-002`), senza alcuna scadenza temporale.

| Campo | Compilazione alla firma |
|---|---|
| **Opzione approvata** | `[x] Opzione A (Strangler Fig)` / `[ ] Opzione B (Consolidamento + Archiviazione)` |
| **Motivazione sintetica** | Testabilità headless senza Qt/GUI, contenimento crescita `main.py` (`6.107` LOC), riuso codice già testato (`capabilities/`, `orchestrator/`, `kernel/`, `adapters/`); punteggio ponderato `4.55` vs `2.80`. |
| **Eventuale attivazione *kill-switch*** | `[x] No` / `[ ] Sì (motivare sforzo > 3 g/u o regressione bloccante)` |
| **Approvatore** | `[NOME]` *(da sostituire con nome/ruolo del firmatario)* |
| **Esito ratifica** | `[x] Approvato` / `[ ] Respinto` |
| **Stato Gate G0** | `ADR-001`: ✅ Firmato (Opzione A) · `ADR-002`: ✅ Firmato (Opzione B) — **GATE G0 CHIUSO** |

---

## Stato Gate G0

- `ADR-001`: ✅ Firmato — Opzione A (Strangler Fig)
- `ADR-002`: ✅ Firmato — Opzione B (`sqlite-vec` `v0.1.9`)
- **Gate G0:** ✅ **CHIUSO** (Cycle 0 sbloccato)
