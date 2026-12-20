# JARVIS VII – Analisi critica e Root Map implementativa (v2)

> **Principio guida:** local-first by default, cloud as fallback; *verify before trust; measure before declare.*
> **Stato documento:** Revisione v2 della Root Map originale ([JARVIS_VII_Analisi_e_Root_Map.md](./JARVIS_VII_Analisi_e_Root_Map.md)), allineata allo stato reale del repository e ai vincoli dell'analisi avversariale. La v1 resta intatta come riferimento storico.

## Indice

- [§0 – Tabella unica delle soglie numeriche (SSOT)](#0--tabella-unica-delle-soglie-numeriche-ssot)
- [Pre-fase bloccante – ADR-001 e ADR-002 (Gate G0)](#pre-fase-bloccante--adr-001-e-adr-002-gate-g0)
- [Parte I – Analisi critica allineata al codebase](#parte-i--analisi-critica-allineata-al-codebase)
- [Parte II – Root Map implementativa (WS-1..WS-6)](#parte-ii--root-map-implementativa-ws-1ws-6)
- [Timeline e allocazione risorse (due scenari)](#timeline-e-allocazione-risorse-due-scenari)
- [Appendice – Cosa è cambiato vs v1](#appendice--cosa-è-cambiato-vs-v1)

---

## §0 – Tabella unica delle soglie numeriche (SSOT)

Questa tabella è la **Single Source of Truth (SSOT)** per tutte le soglie numeriche di prestazione, qualità, affidabilità e recovery di JARVIS VII. **Nessuna soglia viene ridefinita altrove nel documento**: tutte le sezioni successive fanno riferimento agli ID qui riportati.

| ID | Area | Metrica | Target CPU mid-range | Target GPU / Cloud | Scope / Note |
|---|---|---|---|---|---|
| `T-STT-WER` | WS-1 / PR-1 | WER italiano (`faster-whisper`) | ≤ 10% (`base` INT8, 100 utterance IT) | ≤ 10% (`small` FP16) | Misurato su audio reale, non mock |
| `T-STT-LAT` | WS-1 | Latenza STT p95 (utterance 3–5 s) | ≤ 1.2 s (`base` INT8) | ≤ 0.4 s (`small` FP16) | Coerente con `providers/stt_whisper.py` |
| `T-TTS-MOS` | WS-1 | Qualità TTS locale (`Piper`) | MOS ≥ 3.5 | MOS ≥ 3.5 | Voci italiane locali |
| `T-TTS-TTFA` | WS-1 | Time-to-first-audio (`Piper`) | ≤ 200 ms | ≤ 200 ms | Sintesi streaming a chunk |
| `T-VOICE-E2E` | WS-1 / PR-1 | Latenza vocale e2e p95 (STT + LLM + TTS TTFA) | ≤ 3.5 s (locale CPU) | ≤ 1.5 s (GPU locale o cloud fallback) | Dichiarare sempre cold vs warm boot |
| `T-VOICE-SW` | WS-1 / PR-2 | Tempo di switch locale → cloud | ≤ 1.0 s | ≤ 1.0 s | Con log esplicito di ogni switch |
| `T-VOICE-FB` | WS-1 / PR-1 | `fallback_rate` cloud in uso normale | ≤ 10% | ≤ 10% | Soglia unica (unificata vs v1) |
| `T-MEM-APP` | WS-2.1 | Append evento SQLite | ≤ 5 ms | ≤ 5 ms | Append-only locale |
| `T-MEM-QRY` | WS-2.1 | Query per sessione (su 1M eventi) | ≤ 20 ms | ≤ 20 ms | Con indici temporali |
| `T-MEM-REC` | WS-2.2 / WS-5.2 | Semantic `recall@5` (200 query annotate) | ≥ 0.85 | ≥ 0.85 | Soglia unica (unificata vs v1); su embedding neurale reale |
| `T-MEM-LAT` | WS-2.2 | Latenza query vettoriale (10k chunk) | ≤ 100 ms | ≤ 100 ms | Sul motore unico deciso da `ADR-002` |
| `T-MEM-FTH` | WS-5.2 | RAG faithfulness | ≥ 0.85 | ≥ 0.85 | Valutato con RAGChecker o equivalente |
| `T-RTR-REC` | WS-3.4 | Error recovery automatico (errore singolo transiente) | ≥ 95% | ≥ 95% | Retry esponenziale + circuit breaker |
| `T-HITL-TO` | WS-4.4 | Timeout approvazione HITL | ≤ 30 s (default deny) | ≤ 30 s (default deny) | Sincrono per T2 irreversibili e T3 |
| `T-EVAL-RUN` | WS-5.1 | Durata esecuzione suite snella (15–20 task reali) | ≤ 15 min | ≤ 15 min | Eseguibile in locale e in CI |
| `T-EVAL-SUC` | PR-1 | Task success rate per categoria | ≥ 80% | ≥ 80% | Su task reali end-to-end |
| `T-EVAL-HAL` | PR-1 | Hallucination rate | < 5% | < 5% | Misurato su benchmark reale |
| `T-EVAL-REG` | WS-5.3 | Regression gate CI (calo massimo vs baseline) | ≤ 5% | ≤ 5% | Blocca il merge se superato |
| `T-SOAK` | PR-1 | Stabilità benchmark pre-release | 7 giorni consecutivi | 7 giorni consecutivi | Gate G3 |
| `T-DR-MEM` | PR-2 | Export/import rollback memoria | ≤ 5 min | ≤ 5 min | Testato con drill reale |
| `T-DR-REC` | PR-2 | Recovery completo perdita DB | ≤ 30 min | ≤ 30 min | DR drill documentato |

> **Nota su `T-MEM-REC`:** `T-MEM-REC` copre due metriche distinte misurate sullo stesso dataset annotato: semantic `recall@5` (retrieval, WS-2.2) e RAG `context recall` (valutazione end-to-end, WS-5.2). Il target comune `0.85` è una scelta di unificazione, non un'identità di metrica.

---

## Pre-fase bloccante – ADR-001 e ADR-002 (Gate G0)

Prima di avviare qualsiasi workstream di Cycle 0 (`WS-1..WS-5`), devono essere approvati e committati due Architecture Decision Record vincolanti.

### ADR-001 – Risoluzione del doppio nucleo architetturale (**BLOCKING**)

- **Problema osservato nel repo:** come documentato in [MANUALE_AMBIENTAZIONE.md](./MANUALE_AMBIENTAZIONE.md), il runtime attivo risiede in `main.py` + `runtime/` + `core/`, mentre `kernel/`, `orchestrator/`, `capabilities/`, `adapters/` costituiscono un **nucleo esagonale isolato/disconnesso** (usato oggi da `server/app.py` e test dedicati).
- **Rischio:** sviluppare `WS-2`, `WS-3` e `WS-4` senza questa decisione introduce una terza architettura parallela e duplica contratti, registry e policy.
- **Opzioni da decidere:**
  1. **Convergenza:** definire il perimetro di migrazione progressiva di `main.py`/`core/` verso `kernel/`/`orchestrator/` con interfacce chiare e un unico owner per il runtime desktop e headless.
  2. **Consolidamento/Archiviazione:** mantenere `main.py` + `runtime/` + `core/` come unico nucleo di produzione e archiviare/rimuovere i moduli disconnessi non necessari a `server/app.py`.
- **Criterio di uscita:** documento `ADR-001` approvato, con confini espliciti dei moduli che ospiteranno `WS-2`, `WS-3` e `WS-4`.

### ADR-002 – Scelta del vector store unico (**BLOCKING**)

- **Problema osservato nel repo:** [plugins/memory_rag.py](./plugins/memory_rag.py) integra già **ChromaDB** locale con modello ONNX MiniLM e un fallback lessicale (`HASH_EMBEDDER` basato su hashing di parole e trigrammi, **non** un embedding semantico neurale), mentre la memoria strutturata attuale risiede in `memory/long_term.json`.
- **Rischio:** introdurre `sqlite-vec` o `LanceDB` senza dismettere ChromaDB creerebbe due motori vettoriali paralleli, doppio consumo RAM/disco e indici incoerenti.
- **Opzioni da decidere:**
  1. **Opzione A — Evolvere ChromaDB:** mantenere ChromaDB già presente in `plugins/memory_rag.py` come unico store vettoriale, collegarlo al log episodico SQLite (`WS-2.1`) e rimuovere dipendenze ridondanti.
  2. **Opzione B — Migrare a `sqlite-vec`:** consolidare eventi episodici e vettori nello stesso DB SQLite, pianificando la migrazione e la **dismissione esplicita** di ChromaDB da `plugins/memory_rag.py`.
- **Nota di onestà tecnica:** il fallback `HASH_EMBEDDER` di `plugins/memory_rag.py` deve restare esplicitamente etichettato come *euristica lessicale* (token/trigram hashing) e non può essere conteggiato come embedding semantico per il gate `T-MEM-REC`.
- **Criterio di uscita:** documento `ADR-002` approvato con un unico motore scelto, modello di embedding locale definito e piano di migrazione da `memory/long_term.json`.

> **Regola Gate G0:** nessun workstream del Cycle 0 può partire senza `ADR-001` e `ADR-002` approvati e firmati.
>
> **Stato Gate G0:** ✅ **CHIUSO** — `ADR-001` ✅ Firmato A ([ADR-001-doppio-nucleo.md](./docs/02-architettura/ADR-001-doppio-nucleo.md)) · `ADR-002` ✅ Firmato B (`sqlite-vec` `v0.1.9`, `p95 = 3.427 ms` su 10k chunk; [ADR-002-vector-store-unico.md](./docs/02-architettura/ADR-002-vector-store-unico.md)).
>
> **Nota:** `QW-1..QW-4` test unitari di scaffolding eseguiti in locale (`12 passed, 4 skipped` su Python `3.13.7`); i 4 test di integrazione/e2e live restano in `status: unverified`. Feature flag (`voice.local`, `verify.v1`, `router.v2`, `memory.v2`) restano `off` di default fino a verifica e2e verde.

---

# Parte I – Analisi critica allineata al codebase

## 1. Sintesi dello stato reale di JARVIS VII

JARVIS VII è un assistente AI desktop **Windows-first** basato su Python (`main.py`, `ui.py`, `runtime/`, `core/`), con architettura ibrida locale + cloud: Gemini Live per il realtime opzionale, n8n Cloud per webhook/workflow esterni, dashboard LAN cifrata (HTTPS + AES-256-GCM), sandbox plugin Windows Job Object e logging diagnostico strutturato con OpenTelemetry.

L'ispezione diretta del repository corregge alcuni assunti della v1:

- **Voce locale già parzialmente presente:** esistono già [providers/stt_whisper.py](./providers/stt_whisper.py) (`faster-whisper` CPU/INT8 di default, input PCM 16 kHz senza dipendenza da `ffmpeg`, limitazione thread per non bloccare audio/avatar) e la sintesi locale `Piper`. Il gap reale non è l'assenza di STT/TTS locale, ma la mancanza di VAD/wake-word consolidati, telemetria completa, fallback fluido e benchmark reali CPU vs GPU.
- **RAG vettoriale locale già presente:** [plugins/memory_rag.py](./plugins/memory_rag.py) implementa già un indice vettoriale locale su ChromaDB (con ONNX MiniLM e fallback lessicale `HASH_EMBEDDER`) per `workspace/Projects/` e `workspace/.reports/`. Manca invece l'unificazione con la memoria conversazionale/episodica (`memory/long_term.json`) e la valutazione formale della qualità di retrieval.
- **Skill dichiarative già presenti:** la cartella `skills/` adotta già il formato `SKILL.md` (`app-launcher`, `google-workspace-briefing`, `hud-ui`, `ologramma`). Non serve inventare un formato YAML/JSON parallelo.
- **Orchestrazione multi-agente confermata come embrionale:** [agents/supervisor_agent.py](./agents/supervisor_agent.py) è un wrapper JSON su `gemini-flash-latest` (71 righe, dipendenza cloud, senza router locale né pattern paralleli/circuit breaker).
- **Debito strutturale non rilevato nella v1:** il doppio nucleo (`main.py`/`core/` vs `kernel/`/`orchestrator/`/`capabilities/`/`adapters/` disconnesso) rappresenta il principale rischio di frammentazione architetturale del progetto.

## 2. Confronto con i sistemi più evoluti

| Dimensione | Stato attuale JARVIS VII | Gap reale rispetto a sistemi avanzati (PESA, pattern multi-agente) |
|---|---|---|
| Architettura core | Runtime attivo `main.py`/`core/` + nucleo esagonale isolato | Necessario un solo nucleo canonico (`ADR-001`) |
| Pipeline vocale | `providers/stt_whisper.py` + `Piper` presenti; default ancora dipendente da Gemini Live per UX completa | Consolidare VAD, wake word, telemetria, policy `local-first` e misurare `T-STT-WER` / `T-STT-LAT` / `T-VOICE-E2E` |
| Memoria | `memory/long_term.json` + ChromaDB separato (`plugins/memory_rag.py`) | Unificare memoria episodica e semantica in un solo motore (`ADR-002`); sync cross-device rimandato a Cycle 3 |
| Skills procedurali | 4 skill in `skills/*/SKILL.md` | Estendere lo stesso formato con precondizioni, postcondizioni e rollback |
| Orchestrazione multi-agente | `agents/supervisor_agent.py` centralizzato e cloud-only | Introdurre registry e router deterministico + escalation controllata all'LLM principale |
| Sicurezza e verifica | Guardrail in `core/guardrails.py`, sandbox Job Object, DPAPI, redaction | Aggiungere classificazione T0–T3, capability bounds deterministici e HITL sincrono su azioni irreversibili |
| Valutazione | Suite unit/mock ampia, pochi benchmark end-to-end reali | Anticipare un benchmark reale snello (P0) prima di modificare voce, memoria e router |

## 3. Analisi avversariale (punti di forza e vulnerabilità corrette)

### Punti di forza (da preservare)

1. **Processo disciplinato (F1→F8) e onestà operativa:** il protocollo `done` / `unverified` / `failed` / `ask` / `started` e `LIMITI.md` prevengono false dichiarazioni di completamento.
2. **Sicurezza di base solida:** `core/guardrails.py` (blocco comandi pericolosi, redaction segreti/carte, policy path), DPAPI, sandbox plugin con Job Object, dashboard AES-256-GCM.
3. **Fondamenta local-first già avviate:** `faster-whisper` CPU/INT8, `Piper` e `plugins/memory_rag.py` sono già nel repository e vanno consolidati, non riscritti.
4. **Osservabilità nativa:** logging strutturato con redaction e integrazione OpenTelemetry.

### Vulnerabilità critiche reali

1. **Doppio nucleo non risolto:** rischio concreto di costruire nuove astrazioni sul ramo sbagliato (`main.py` vs `kernel/`/`orchestrator/`).
2. **Memoria frammentata:** nessuna vista unica tra memoria episodica/conversazionale e indice vettoriale di `plugins/memory_rag.py`; rischio di duplicazione motori senza `ADR-002`.
3. **Orchestrazione rigida e cloud-dependent:** `agents/supervisor_agent.py` dipende da Gemini per la pianificazione e non ha un router deterministico locale con gestione errori strutturata.
4. **Verifica azioni critiche insufficiente:** mancanza di una classificazione esplicita T0–T3 collegata a HITL sincrono e capability bounds deterministici sugli argomenti dei tool.
5. **Assenza di baseline task-level reale:** senza una suite snella eseguita prima delle modifiche architetturali, è impossibile distinguere miglioramenti da regressioni reali (inclusi cold boot vs warm boot).
6. **Documentazione plugin web incompleta (`PLUGIN_WEB.md`):** declassata a Cycle 3 perché non blocca la qualità né la sicurezza del core v7.

## 4. Impatto reale nell'uso quotidiano

### Budget risorse su desktop Windows (rischio da governare)

Su un PC Windows da 16 GB di RAM senza GPU dedicata, eseguire contemporaneamente PyQt6 + Chromium WebEngine + viewer 3D/Cesium + STT locale + TTS locale + Ollama LLM + embedding locale + un secondo LLM dedicato al routing saturerebbe rapidamente RAM e CPU, causando stutter dell'avatar, audio frammentato e latenze peggiorate.

La v2 mitiga questo rischio con tre scelte esplicite:

- **Nessun secondo LLM residente in RAM** per il routing (`WS-3` usa routing deterministico + escalation all'LLM principale).
- **Un solo motore vettoriale locale** (`ADR-002`), evitando la coesistenza ChromaDB + `sqlite-vec` / `LanceDB`.
- **Nessun checker cloud obbligatorio nel turno vocale** (`WS-4` usa policy simboliche locali e HITL sincrono solo su T2 irreversibili / T3).

### Esperienza utente e sicurezza percepita

- **Usabilità offline:** consolidare `providers/stt_whisper.py` e `Piper` consente uso vocale locale affidabile anche senza rete o crediti cloud, rispettando le soglie realistiche `T-VOICE-E2E` e `T-VOICE-FB` definite in [§0](#0--tabella-unica-delle-soglie-numeriche-ssot).
- **Riduzione dell'approval fatigue:** classificare con precisione T0–T3 evita di chiedere conferme continue su azioni innocue o reversibili, riservando il blocco sincrono (`T-HITL-TO`) alle sole azioni esterne/irreversibili o distruttive.
- **Misurabilità reale:** avviare subito `WS-5` in versione snella rende visibili eventuali peggioramenti di latenza (es. cold boot) o qualità prima di ogni merge.

## 5. Root Map delle criticità (v2)

```text
JARVIS VII – Root Map v2 (criticità → causa radice → intervento)

├── 0. Doppio nucleo & rischio doppio vector store [BLOCKING]
│   ├── Causa: main.py/core vs kernel/orchestrator; ChromaDB vs nuovo store
│   ├── Impatto: architetture parallele, debito tecnico, doppio consumo RAM
│   └── Azione: ADR-001 + ADR-002 bloccanti in Pre-fase (Gate G0)
│
├── 1. Consolidamento vocale locale (WS-1)
│   ├── Causa: stt_whisper.py e Piper già presenti ma non integrati con VAD/telemetria/policy
│   ├── Impatto: esperienza offline discontinua, latenze non misurate
│   └── Azione: consolidare provider esistenti; cloud Gemini solo fallback opt-in
│
├── 2. Memoria frammentata (WS-2)
│   ├── Causa: long_term.json separato da plugins/memory_rag.py
│   ├── Impatto: recall incompleto tra sessioni e progetti
│   └── Azione: log episodico SQLite + motore unico (ADR-002) + estensione SKILL.md
│
├── 3. Orchestrazione multi-agente embrionale (WS-3)
│   ├── Causa: supervisor_agent.py cloud-only senza router locale
│   ├── Impatto: latenza, dipendenza cloud, scarsa resilienza agli errori
│   └── Azione: router deterministico/rule-based + escalation LLM principale
│
├── 4. Verifica azioni critiche insufficiente (WS-4)
│   ├── Causa: assenza classificazione T0–T3, capability bounds formali e HITL sincrono unificato
│   ├── Impatto: rischio errori irreversibili e prompt injection su tool esterni
│   └── Azione: policy engine simbolico locale + HITL sincrono T2/T3 + red-team continuo
│
├── 5. Valutazione task-level assente (WS-5, promosso a P0)
│   ├── Causa: test prevalenti unit/mock, nessun benchmark e2e baseline
│   ├── Impatto: regressioni silenziose su latenza e affidabilità reale
│   └── Azione: suite snella 15–20 task reali subito in Cycle 0
│
└── 6. Documentazione plugin web incompleta (WS-6, posticipato a Cycle 3)
    ├── Causa: PLUGIN_WEB.md non ancora presente
    ├── Impatto: limita estensioni HTML/JS, ma non blocca il core v7
    └── Azione: rimandare a Cycle 3 (P2)
```

---

# Parte II – Root Map implementativa (WS-1..WS-6)

**Vincolo di perimetro:** nessun nuovo workstream aggiunto rispetto alla v1. La v2 riordina, consolida e corregge i workstream esistenti (`WS-1`..`WS-6`).

## 0. Struttura generale dei cicli

```text
JARVIS VII – Implementation Root Map v2
│
├── PRE-FASE (BLOCKING – Gate G0)
│   ├── ADR-001  Risoluzione doppio nucleo (main.py/core vs kernel/orchestrator)
│   └── ADR-002  Scelta vector store unico (ChromaDB evoluto vs sqlite-vec)
│
├── CYCLE 0 – Architectural Revision (WS-5 avviato per primo come baseline)
│   ├── WS-5  Task-Level Evaluation (P0 – versione snella)
│   ├── WS-1  Voice Local Pipeline (P0 – consolidamento provider esistenti)
│   ├── WS-2  Unified Local Memory Layer (P0 – senza WS-2.4)
│   ├── WS-3  Multi-Agent Router (P0 – deterministico + escalation LLM principale)
│   └── WS-4  Independent Verification (P0 – local-first, HITL sincrono)
│
├── CYCLE 1 – Integration & Hardening
│   ├── INT-1  Integrazione WS-1..WS-5 nel nucleo deciso da ADR-001
│   ├── INT-2  Security regression (red-team continuo, capability bounds, sandbox)
│   └── INT-3  Documentation update (LIMITI.md, MANUALE_AMBIENTAZIONE.md, ARCHITECTURE)
│
├── CYCLE 2 – Production Readiness
│   ├── PR-1  Benchmark gate (soglie in Tabella §0)
│   ├── PR-2  Rollback & disaster recovery (soglie in Tabella §0)
│   └── PR-3  Release candidate (v7.0.0)
│
└── CYCLE 3 – Maturity (post-release)
    ├── WS-2.4  Sincronizzazione cross-device (CRDT / sync E2EE)
    ├── WS-6    Web Plugin SDK (P2)
    ├── M-1     Cross-device identity continuity
    ├── M-2     Apprendimento procedurale skill da dimostrazione
    └── M-3     Ecosystem plugin marketplace
```

**Regola di ingresso:** nessun workstream del Cycle 0 entra in Cycle 1 senza Acceptance Criteria soddisfatti e test suite verde. Ogni workstream segue il ciclo `F1→F8`.

---

## 1. Cycle 0 – Workstream dettagliati

### WS-5 – Task-Level Evaluation (P0 – versione snella, avviato per primo)

Promosso a **P0** e posizionato in testa a Cycle 0 per congelare una baseline misurabile *prima* delle modifiche a voce, memoria e router.

```text
WS-5 Task-Level Evaluation (P0 snello)
│
├── 5.1 Baseline benchmark snella (subito)
│   ├── Categorie: QA documentale, automazione desktop, multi-step tool use, voce e2e
│   ├── Dimensione iniziale: 15–20 task reali end-to-end versionati in repo (espandibili post-Cycle 0)
│   ├── Metriche: task success rate, latency p50/p95 (cold vs warm boot), error recovery, hallucination rate
│   ├── Acceptance: baseline misurata e committata; esecuzione conforme a T-EVAL-RUN (Tabella §0)
│   └── Dipendenze: nessuna (avviabile appena chiuso G0)
│
├── 5.2 RAG evaluation (dopo WS-2.2)
│   ├── Scelta: RAGChecker o equivalente (faithfulness, context recall)
│   ├── Dataset: 200 query annotate su corpus di test (con embedding neurale reale, mai HASH_EMBEDDER)
│   ├── Acceptance: metriche conformi a T-MEM-FTH e T-MEM-REC (Tabella §0)
│   └── Dipendenze: WS-2.2
│
├── 5.3 CI integration
│   ├── Gate: blocca il merge se il success rate degrada oltre T-EVAL-REG (Tabella §0)
│   ├── Report: artefatto HTML per ogni PR con confronto esplicito cold vs warm
│   ├── Acceptance: report generato su ogni PR che tocca core/runtime/providers/memory
│   └── Dipendenze: 5.1, 5.2
│
└── 5.4 Regression detection
    ├── Confronto automatico vs baseline precedente e alert su drift latenza/qualità
    ├── Acceptance: alert automatico entro 24 ore dalla regressione introdotta
    └── Dipendenze: 5.3
```

### WS-1 – Voice Local Pipeline (P0 – consolidamento)

**Non ricostruire da zero:** il lavoro parte dai moduli già funzionanti nel repository (`providers/stt_whisper.py` e integrazione `Piper`).

```text
WS-1 Voice Local Pipeline
│
├── 1.1 Consolidamento STT locale (providers/stt_whisper.py)
│   ├── Base esistente: faster-whisper (CPU/INT8 di default, no ffmpeg, thread throttling)
│   ├── Integrazioni da chiudere: Silero VAD (pre-segmentazione) e openWakeWord offline opzionale
│   ├── Verifica reale: misurare modelli base (CPU) e small (GPU) su 100 utterance italiane reali
│   ├── Acceptance: conformità a T-STT-WER e T-STT-LAT (Tabella §0)
│   └── Dipendenze: Gate G0
│
├── 1.2 Consolidamento TTS locale (Piper)
│   ├── Base esistente: voci italiane locali Piper già integrate
│   ├── Integrazioni da chiudere: sintesi streaming a chunk per ridurre time-to-first-audio
│   ├── Acceptance: conformità a T-TTS-MOS e T-TTS-TTFA (Tabella §0)
│   └── Dipendenze: Gate G0
│
├── 1.3 Fallback cloud (Gemini Live)
│   ├── Trigger: errore locale, superamento soglia latenza o richiesta esplicita utente
│   ├── Policy: opt-in per feature, mai opt-out silenzioso (local-first)
│   ├── Acceptance: switch conforme a T-VOICE-SW (Tabella §0) e log esplicito di ogni switch
│   └── Dipendenze: 1.1, 1.2
│
└── 1.4 Config & telemetry
    ├── Flag: voice.mode = local | cloud | auto
    ├── Metriche OTel: stt_latency (cold/warm), tts_ttfa, e2e_latency, wer_sample, fallback_rate
    ├── Acceptance: dashboard mostra metriche reali conformi a T-VOICE-E2E e T-VOICE-FB (Tabella §0)
    └── Dipendenze: 1.1–1.3
```

**Rischio residuo:** degrado STT su audio rumoroso. *Mitigazione:* Silero VAD + denoise opzionale (RNNoise) prima di `faster-whisper`.

### WS-2 – Unified Local Memory Layer (P0 – senza WS-2.4)

```text
WS-2 Unified Local Memory Layer
│
├── 2.1 Memoria episodica (event sourcing locale)
│   ├── Scelta: SQLite append-only + indici temporali
│   ├── Schema: event_id, session_id, ts, actor, type, payload, embedding_ref
│   ├── Acceptance: conformità a T-MEM-APP e T-MEM-QRY (Tabella §0)
│   └── Dipendenze: ADR-001, ADR-002
│
├── 2.2 Memoria semantica (motore vettoriale unico da ADR-002)
│   ├── Scelta: UN SOLO motore tra ChromaDB (evoluzione di plugins/memory_rag.py) oppure sqlite-vec (con dismissione ChromaDB)
│   ├── Embedding: modello neurale locale (ONNX MiniLM o embedder via Ollama); HASH_EMBEDDER etichettato come euristica lessicale di solo fallback
│   ├── Chunking: semantico per paragrafo/turno
│   ├── Acceptance: conformità a T-MEM-REC e T-MEM-LAT (Tabella §0)
│   └── Dipendenze: 2.1, ADR-002
│
├── 2.3 Memoria procedurale (estensione skills/*/SKILL.md)
│   ├── Scelta: estendere il formato esistente skills/*/SKILL.md (usato da app-launcher, google-workspace-briefing, hud-ui, ologramma)
│   ├── Estensioni frontmatter/sezioni: trigger, precondizioni, postcondizioni, rollback (nessun nuovo formato YAML/JSON parallelo)
│   ├── Acceptance: 5 skill verificabili end-to-end con controllo delle postcondizioni
│   └── Dipendenze: 2.2
│
├── 2.4 Sincronizzazione cross-device (CRDT)
│   └── SPOSTATO IN CYCLE 3 (dipende da un secondo client reale in M-1)
│
└── 2.5 Migrazione da memory/long_term.json e indici preesistenti
    ├── Script: backfill eventi → 2.1; re-embed → 2.2 (motore unico)
    ├── Dual-write controllato durante la transizione (feature flag memory.v2)
    ├── Acceptance: migrazione verificata con checksum e rollback testato conforme a T-DR-MEM (Tabella §0)
    └── Dipendenze: 2.1–2.3
```

### WS-3 – Multi-Agent Router (P0 – leggero, zero LLM extra in RAM)

```text
WS-3 Multi-Agent Router
│
├── 3.1 Agent Registry
│   ├── Ogni agente dichiara: capabilities, cost, latency_class, risk_level (allineato a WS-4.1)
│   ├── Formato: dataclass Python + validazione JSON Schema nel nucleo canonico (ADR-001)
│   ├── Acceptance: tutti gli agenti attivi registrati e ispezionabili via API interna
│   └── Dipendenze: ADR-001
│
├── 3.2 Router deterministico/rule-based + escalation LLM principale
│   ├── Livello 1 (default): routing deterministico/rule-based su intent, tool metadata, capability e risk_level (latenza ~0 ms, 0 RAM aggiuntiva)
│   ├── Livello 2 (escalation): uso dell'LLM principale già attivo solo per task complessi multi-step (sequential, fan-out/fan-in, supervisor→workers)
│   ├── Vincolo esplicito: NESSUN secondo modello permanente residente in RAM (no qwen2.5-3b dedicato al routing)
│   ├── Decision trace: ogni instradamento loggato con regola applicata o motivazione escalation
│   ├── Acceptance: decomposizione multi-agente su task complesso verificata e trace ispezionabile
│   └── Dipendenze: 3.1
│
├── 3.3 Confini netti con n8n
│   ├── n8n resta per: integrazioni esterne, scheduling, webhook
│   ├── Python router per: orchestrazione intra-sessione e decisioni realtime
│   ├── Contratto: n8n invocato solo via tool-call tipizzati (nessuna logica di routing duplicata in n8n)
│   ├── Acceptance: 0 decisioni di routing intra-sessione nei workflow n8n
│   └── Dipendenze: 3.2
│
└── 3.4 Gestione errori e retry
    ├── Politica: retry esponenziale per errori transienti; circuit breaker per provider
    ├── Fallback: provider alternativo → agente alternativo → ask (protocollo esistente)
    ├── Acceptance: conformità a T-RTR-REC (Tabella §0)
    └── Dipendenze: 3.2, 3.3
```

### WS-4 – Independent Verification (P0 – local-first)

```text
WS-4 Independent Verification
│
├── 4.1 Classificazione rischio azioni (in core/guardrails.py)
│   ├── T0: read-only locale (nessuna conferma)
│   ├── T1: write locale reversibile (verifica simbolica leggera)
│   ├── T2: write irreversibile o effetto esterno (policy engine + HITL sincrono se non pre-autorizzato da allowlist)
│   ├── T3: azioni distruttive, finanziarie o su credenziali (policy engine + HITL sincrono obbligatorio)
│   ├── Nota UX: evitare default cieco su T2 per azioni T0/T1 ben definite, prevenendo approval fatigue
│   ├── Acceptance: tutte le azioni registrate classificate con test di policy dedicati
│   └── Dipendenze: ADR-001
│
├── 4.2 Policy engine simbolico locale + checker opzionale
│   ├── Controllo primario (deterministico, locale): regole simboliche, allow/deny list, capability bounds (es. resolve_safe_path, domini/destinatari ammessi)
│   ├── Controllo umano (sincrono): approvazione HITL sincrona prima di eseguire T2 irreversibili e T3
│   ├── Checker LLM secondario (opzionale): disabilitabile, LOCALE di default; provider cloud solo se abilitato esplicitamente dall'utente
│   ├── Vincolo di sicurezza: MAI esecuzione asincrona del checker su azioni irreversibili (T2/T3)
│   ├── Acceptance: nessuna azione T3 (e nessuna T2 irreversibile fuori allowlist) eseguita senza gate superato; audit trail completo
│   └── Dipendenze: 4.1
│
├── 4.3 Anti prompt-injection hardening (difesa in profondità)
│   ├── Barriera primaria: capability bounds deterministici sugli argomenti dei tool (contenuti esterni non possono ampliare path, destinatari o permessi)
│   ├── Separazione dati/istruzioni: ogni contenuto esterno (web, email, OCR, MCP, n8n) wrappato in [UNTRUSTED]...[/UNTRUSTED]
│   ├── Verifica continua: suite red-team iterativa con payload nuovi e mutati (non lista statica); nessuna promessa di blocco totale assoluto
│   ├── Acceptance: ogni bypass rilevato nella suite red-team viene convertito in test di regressione bloccante
│   └── Dipendenze: 4.2
│
└── 4.4 Human-in-the-loop UI sincrona
    ├── Richiesta approvazione: HUD + notifica esplicita + timeout con default deny conforme a T-HITL-TO (Tabella §0)
    ├── Audit: chi, cosa, quando, parametri validati, motivazione, esito
    ├── Acceptance: tutte le decisioni HITL registrate e verificabili
    └── Dipendenze: 4.2
```

---

## 2. Cycle 1 – Integration & Hardening

```text
CYCLE 1 Integration & Hardening
│
├── INT-1 Integrazione core
│   ├── Feature flag per ogni WS attivo: voice.local, memory.v2, router.v2, verify.v1, eval.ci
│   ├── Ordine di integrazione: WS-5 (baseline) → WS-1 → WS-2 → WS-3 → WS-4
│   ├── Acceptance: tutti i flag attivi in staging nel nucleo canonico (ADR-001); 0 regressioni sulla suite esistente
│   └── Dipendenze: WS-1..WS-5
│
├── INT-2 Security regression
│   ├── Red-team iterativo: prompt injection con payload nuovi/mutati, sandbox escape, privilege escalation, bypass T2/T3
│   ├── Verifica locale: audit permessi su DB SQLite, vector store unico e token DPAPI
│   ├── Acceptance: 0 finding critici e 0 high aperti prima del Gate G2
│   └── Dipendenze: INT-1
│
└── INT-3 Documentation update
    ├── LIMITI.md: rimuovere voci chiuse con evidenza reale, aggiungere nuovi limiti emersi
    ├── MANUALE_AMBIENTAZIONE.md e ARCHITECTURE.md: riflettere ADR-001 e ADR-002
    ├── README.md: quickstart local-first con requisiti hardware reali
    ├── Acceptance: doc review completata; 0 riferimenti obsoleti a moduli rimossi o doppi motori
    └── Dipendenze: INT-1
```

## 3. Cycle 2 – Production Readiness

```text
CYCLE 2 Production Readiness
│
├── PR-1 Benchmark gate
│   ├── Verifica di tutte le soglie applicabili in Tabella §0:
│   │   ├── T-EVAL-SUC, T-EVAL-HAL
│   │   ├── T-VOICE-E2E (CPU vs GPU dichiarati), T-VOICE-FB
│   │   └── T-STT-WER, T-MEM-REC, T-MEM-FTH
│   ├── Soak test: durata conforme a T-SOAK (Tabella §0)
│   └── Dipendenze: WS-5, INT-1
│
├── PR-2 Rollback & disaster recovery
│   ├── Rollback memoria conforme a T-DR-MEM (Tabella §0)
│   ├── Rollback voce (switch a cloud) conforme a T-VOICE-SW (Tabella §0)
│   ├── DR drill (perdita DB e ripristino) conforme a T-DR-REC (Tabella §0)
│   └── Dipendenze: WS-1, WS-2
│
└── PR-3 Release candidate
    ├── Versioning semantico (v7.0.0), changelog completo, installer verificato
    ├── Acceptance: RC validato end-to-end su Win10, Win11 e hardware low-end/mid-range (dichiarando limiti CPU)
    └── Dipendenze: PR-1, PR-2
```

## 4. Cycle 3 – Maturity (post-release)

```text
CYCLE 3 Maturity (post-release)
│
├── WS-2.4 Sincronizzazione cross-device (CRDT / sync server E2EE con chiave derivata da DPAPI)
│   └── Riattivato solo quando esisterà un secondo client reale (M-1)
│
├── WS-6 Web Plugin SDK (P2 – ex Cycle 0)
│   ├── 6.1 Specifica PLUGIN_WEB.md (manifest, CSP strict, postMessage tipizzato)
│   ├── 6.2 Loader sandboxed con verifica hash/firma
│   └── 6.3 SDK JS/TS e 3 esempi (widget meteo, pannello note, visualizzatore log)
│
├── M-1 Cross-device identity continuity (profilo e sessioni tra device; dipende da WS-2.4)
├── M-2 Apprendimento procedurale skill da dimostrazione (estende skills/*/SKILL.md)
└── M-3 Ecosystem plugin marketplace (dipende da WS-6)
```

---

## 5. Quick wins vs investimenti strutturali & Gate decisionali

```text
Quick wins (basso rischio, valore immediato – eseguibili subito dopo G0)
├── QW-1  Flag voice.mode + telemetria reale fallback_rate e cold/warm latency (WS-1.4)
├── QW-2  Wrapper [UNTRUSTED] + capability bounds sugli argomenti tool ad alto rischio (WS-4.3)
├── QW-3  Mappa classificazione rischio T0–T3 in core/guardrails.py (WS-4.1)
└── QW-4  Baseline benchmark snella (15–20 task reali end-to-end) in CI (WS-5.1)

Investimenti strutturali
├── IS-1  Consolidamento memoria unificata SQLite + motore unico ADR-002 (WS-2.1–2.3, 2.5)
├── IS-2  Router deterministico + escalation controllata + circuit breaker (WS-3)
├── IS-3  Consolidamento vocale offline con VAD/wake word e switch fluido (WS-1.1–1.3)
└── IS-4  Policy engine simbolico + HITL sincrono T2/T3 + red-team continuo (WS-4.2–4.4)
```

### Gate decisionali (Go / No-Go)

| Gate | Momento | Criterio Go | Se No-Go |
|---|---|---|---|
| **G0** | Fine Pre-fase | `ADR-001` e `ADR-002` approvati; owner assegnati | **Blocco totale**: nessun WS di Cycle 0 parte |
| **G1** | Fine Cycle 0 | Baseline `WS-5` attiva; AC di `WS-1..WS-4` soddisfatti; test suite verde | Rimandare Cycle 1 e aprire remediation mirata |
| **G2** | Fine Cycle 1 | `INT-2` senza finding critici/high; `INT-3` allineato al codebase | Remediation sicurezza/doc prima del soak test |
| **G3** | Fine Cycle 2 | Tutte le soglie `Tabella §0` rispettate per `T-SOAK`; DR drill superato; RC validato | Estendere soak test o fix bloccanti prima di `v7.0.0` |

---

## Timeline e allocazione risorse (due scenari)

Le stime coprono **Pre-fase (ADR-001/002) + Cycle 0 + Cycle 1 + Cycle 2 fino a `v7.0.0`**. Cycle 3 (`WS-2.4`, `WS-6`, `M-1..M-3`) resta post-release.

### Matrice dipendenze e sforzo per workstream

| Elemento | Priorità | Dipende da | Blocca | Allocazione principale |
|---|---|---|---|---|
| **ADR-001 & ADR-002** | Blocking | — | Tutti i WS | Architetto / Lead |
| **WS-5 (snello)** | P0 | G0 | Gate qualità PR-1 | Dev QA / Backend |
| **WS-1 Voice local** | P0 | G0 | PR-1, PR-2 | Dev Audio/ML |
| **WS-2 Memory (no 2.4)** | P0 | G0 | WS-5.2, INT-1 | Dev Backend/Data |
| **WS-3 Router** | P0 | G0 | INT-1 | Dev Systems/Agents |
| **WS-4 Verification** | P0 | G0 | INT-2 | Dev Security/Systems |
| **INT-1..INT-3** | P0 | WS-1..WS-5 | PR-1..PR-3 | Tutto il team |
| **PR-1..PR-3** | P0 | INT-1..INT-3 | Release `v7.0.0` | Tutto il team |
| **WS-2.4 & WS-6** | P2 (Cycle 3) | PR-3 | M-1 / M-3 | Post-release |

### Scenario A — Team 4 full-time (**10–12 settimane**)

| Settimane | Fase | Attività parallele |
|---|---|---|
| **Sett. 1** | Pre-fase + avvio WS-5 | `ADR-001` & `ADR-002` (Gate G0) + bootstrap `WS-5.1` (baseline 15–20 task) |
| **Sett. 2–7** | Cycle 0 | Track A: `WS-1` \| Track B: `WS-2` (2.1–2.3, 2.5) \| Track C: `WS-3` \| Track D: `WS-4` + `WS-5.2..5.4` |
| **Sett. 8–10** | Cycle 1 | `INT-1` integrazione, `INT-2` security regression (red-team continuo), `INT-3` docs |
| **Sett. 10–12** | Cycle 2 | `PR-1` soak test (`T-SOAK`), `PR-2` DR drill, `PR-3` RC `v7.0.0` |

*Allocazione Scenario A:* Dev A (`WS-1`), Dev B (`WS-2`), Dev C (`WS-3`), Dev D (`WS-4` + supporto `WS-5`).

### Scenario B — Team 2 full-time (**18–22 settimane**)

| Settimane | Fase | Attività serializzate a coppie |
|---|---|---|
| **Sett. 1** | Pre-fase | `ADR-001` & `ADR-002` (Gate G0) |
| **Sett. 2–4** | Cycle 0 (onda 1) | Dev 1: `WS-5.1` baseline + `QW-1..QW-3` \| Dev 2: spike e avvio `WS-2.1` |
| **Sett. 5–10** | Cycle 0 (onda 2) | Dev 1: `WS-1` (consolidamento `stt_whisper.py` + `Piper`) \| Dev 2: `WS-2.2`, `WS-2.3`, `WS-2.5` |
| **Sett. 11–15** | Cycle 0 (onda 3) | Dev 1: `WS-3` (router deterministico) + `WS-5.2..5.4` \| Dev 2: `WS-4` (policy simbolica + HITL sincrono) |
| **Sett. 16–18** | Cycle 1 | `INT-1`, `INT-2`, `INT-3` |
| **Sett. 19–22** | Cycle 2 | `PR-1` (`T-SOAK`), `PR-2` (DR drill), `PR-3` (RC `v7.0.0`) |

> **Regola di scaling per team più piccoli:** se il team ha meno di 2 persone full-time (es. 1 FTE), moltiplicare proporzionalmente la durata (circa **36–44 settimane** per il perimetro completo) e consegnare in tagli verticali: Pre-fase (`G0`) → `WS-5.1` → `WS-1` + `WS-2` → `WS-3` + `WS-4`.

## Rischi residui e mitigazioni

| Rischio | Probabilità | Impatto | Mitigazione |
|---|---|---|---|
| Scelta tardiva su `ADR-001` / `ADR-002` | Media | Alto | Gate G0 bloccante: nessuna feature Cycle 0 avviata senza firma |
| Saturazione RAM/CPU su Windows 16 GB | Media | Alto | Nessun LLM extra per il routing (`WS-3`), motore vettoriale unico (`ADR-002`), misure cold/warm su hardware target |
| Qualità STT locale insufficiente in italiano rumoroso | Media | Medio | Silero VAD + denoise opzionale; fallback cloud opt-in entro `T-VOICE-FB` (`Tabella §0`) |
| Approval fatigue su HITL (`WS-4`) | Media | Medio | Separazione netta T0/T1 vs T2 irreversibili/T3; allowlist esplicite per azioni ripetitive fidate |
| Nuove tecniche di prompt injection | Alta | Alto | Difesa in profondità con capability bounds deterministici + red-team continuo con payload mutati (ogni bypass diventa test) |
| Deriva prestazionale silenziosa | Media | Alto | `WS-5` attivo fin da inizio Cycle 0 con gate `T-EVAL-REG` (`Tabella §0`) |

---

# Appendice – Cosa è cambiato vs v1

| Elemento | Stato | Motivo |
|---|---|---|
| **ADR-001 (doppio nucleo)** | Aggiunto (Pre-fase blocking) | La v1 ignorava la coesistenza tra `main.py`/`core/` e il nucleo esagonale isolato (`kernel/`, `orchestrator/`, `capabilities/`, `adapters/`) |
| **ADR-002 (vector store unico)** | Aggiunto (Pre-fase blocking) | La v1 ignorava `plugins/memory_rag.py` (ChromaDB già presente), rischiando di creare due store vettoriali paralleli |
| **Tabella §0 (SSOT soglie)** | Aggiunta in testa al documento | Elimina contraddizioni interne della v1 (`fallback_rate` incoerente tra WS-1 e PR-1, `recall` incoerente tra WS-2 e WS-5, latenza CPU irrealistica) |
| **WS-1 (Voice Local)** | Revisionato (consolidamento) | Riusa `providers/stt_whisper.py` e `Piper` già presenti invece di ricostruire da zero; soglie realistiche separate CPU vs GPU |
| **WS-2.2 (Memoria semantica)** | Revisionato | Un solo motore deciso da `ADR-002`; chiarito che `HASH_EMBEDDER` è euristica lessicale, non embedding semantico neurale |
| **WS-2.3 (Memoria procedurale)** | Revisionato | Estende il formato già in uso `skills/*/SKILL.md` invece di introdurre un nuovo formato YAML/JSON |
| **WS-2.4 (CRDT / sync cross-device)** | Spostato a Cycle 3 | Prematuro in Cycle 0 senza un secondo client reale (`M-1`); bloccava inutilmente il percorso critico |
| **WS-3.2 (Router dinamico)** | Revisionato | Router deterministico/rule-based + escalation all'LLM principale; rimosso `qwen2.5-3b` residente in RAM |
| **WS-4.2 (Checker indipendente)** | Revisionato (local-first) | Policy engine simbolico locale + HITL sincrono su T2 irreversibili e T3; rimosso obbligo cloud API e rimosso il checker asincrono su T2 (falla di sicurezza) |
| **WS-4.3 (Anti prompt-injection)** | Revisionato | Rimossa la promessa di blocco totale su lista statica di payload; introdotti capability bounds deterministici e red-team continuo con payload nuovi/mutati |
| **WS-5 (Task-Level Evaluation)** | Promosso a P0 (versione snella) | Baseline reale da 15–20 task anticipata all'inizio di Cycle 0 per rilevare regressioni effettive (cold vs warm) |
| **WS-6 (Web Plugin SDK)** | Spostato a Cycle 3 (P2) | Non blocca affidabilità, sicurezza né rilascio `v7.0.0` |
| **Timeline e risorse** | Revisionato (due scenari) | Eliminata l'incoerenza tra §8 e §10 della v1; due scenari espliciti (4 FTE: 10–12 sett.; 2 FTE: 18–22 sett.) + regola di scaling |
| **Nuovi WS** | Nessuno aggiunto | Rispettato il vincolo di perimetro: solo allineamento e correzione di `WS-1..WS-6` |
