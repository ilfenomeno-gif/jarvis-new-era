# JARVIS VII – Analisi critica e Root Map implementativa

> **Principio guida:** local-first by default, cloud as fallback; *verify before trust; measure before declare.*

## Indice

- [Parte I – Analisi critica del piano d'azione](#parte-i--analisi-critica-del-piano-dazione)
- [Parte II – Root Map implementativa](#parte-ii--root-map-implementativa)

---

# Parte I – Analisi critica del piano d'azione

## 1. Sintesi del piano d'azione di JARVIS VII

Il repository documenta un piano strutturato in **10 fasi** (Fase 1 → Fase 10), con un processo implementativo disciplinato **F1→F8** (analisi, progettazione, implementazione, verifica, convalida, recap) e un'architettura ibrida: Python come "cervello" locale, n8n Cloud come motore di workflow via webhook, con realtime vocale sul desktop e integrazione multi-provider (Gemini Live, Ollama, Whisper, Piper).

Il piano include:

- **Multi-agente** (fasi 1–10): World Designer, Game Player, Chat Orchestrator, Social Agent, Terminal Agent, Computer Agent.
- **Sicurezza**: guardrail, DPAPI, sandbox plugin (Job Object, limiti di memoria), dashboard HTTPS + AES-256-GCM, audit.
- **Osservabilità**: logging diagnostico strutturato, OpenTelemetry, test suite isolata.
- **Protocollo di esito onesto**: `done` / `unverified` / `failed` / `ask` / `started`, con anti prompt-injection.
- **LIMITI.md**: elenca esplicitamente le parti *DA VALIDARE LIVE* (workflow n8n reali, conversazione vocale completa, overlay 3D, Docker sandbox).

Nel complesso il piano è maturo, ben documentato e metodologicamente rigoroso, con una chiara consapevolezza dei propri limiti.

## 2. Confronto con i sistemi più evoluti

### 2.1 Orchestrazione multi-agente

| Dimensione | JARVIS VII | Sistemi avanzati (PESA, Google Cloud patterns) |
|---|---|---|
| Modello di orchestrazione | Python centrale + n8n per workflow remoti; agenti specializzati per fase | Router/Worker asincrono, pattern paralleli e gerarchici, decomposizione dinamica dei task |
| Continuità cross-sessione | MemoryStore/SQLite locale; sessioni multi-turno | Memoria a tre livelli + cross-device (PESA), continuità di identità e contesto tra dispositivi |
| Delega dinamica | Agenti per fase, ma con routing probabilmente centralizzato | Handoff peer-to-peer e decisioni distribuite tra agenti |

**Criticità:** JARVIS VII sembra adottare un'orchestrazione per fasi sequenziali più che un vero router dinamico in grado di scegliere agente o pattern (parallelo/gerarchico) in base al task. I sistemi avanzati enfatizzano la decomposizione adattiva e la collaborazione parallela tra agenti specializzati. n8n è un buon compromesso pragmatico, ma non sostituisce un orchestratore nativo multi-agente con routing semantico.

### 2.2 Memoria e personalizzazione

- **JARVIS VII:** MemoryStore/SQLite, `chat_orchestrator` con checkpoint e punti chiave. Non emerge un database vettoriale né una memoria episodica strutturata a lungo termine.
- **PESA:** tre livelli di memoria, archivio di "cose" cross-device (`#T-id`), recall a salti.
- **JARVIS (ACM):** architettura a doppio emisfero (soggettivo/oggettivo) per personalizzazione e neutralità.
- **project-jarvis:** memoria vettoriale con ricerca semantica.

**Criticità:** la memoria di JARVIS VII è prevalentemente transazionale e locale. Mancano un layer di memoria semantica vettoriale e la continuità cross-device. Per un assistente personale "always-on" è un gap significativo.

### 2.3 Sicurezza e robustezza

JARVIS VII ha buone basi (guardrail, sandbox plugin, redaction, DPAPI). La letteratura sui Computer-Using Agents (CUA) indica però come rischi principali:

- Prompt injection tramite contenuti esterni (pagine web, documenti).
- Errori di grounding visivo e di interpretazione della UI.
- Necessità di verifica indipendente delle decisioni consequenziali (checklist di architettura verificabile).

Esistono un wrapper anti prompt-injection e un protocollo di esito, ma **non emerge una verifica incrociata** (secondo modello o checker indipendente) per le azioni critiche. La sandbox plugin è un punto di forza, ma la sicurezza complessiva dipende ancora molto dal modello LLM e dalla configurazione dei guardrail.

### 2.4 Valutazione e affidabilità

- **JARVIS VII:** test suite (596 passed, 8 skipped in un ciclo), OpenTelemetry, logging diagnostico. Molti test sono però offline/mock e le parti live restano *DA VALIDARE*.
- **Sistemi avanzati:** framework come RAGChecker, PAST-Bench, checklist di architettura verificabile (indipendenza, evidenza, neutralità).

**Criticità:** manca un benchmark formale e riproducibile per misurare l'affidabilità end-to-end (tasso di successo su task reali, latenza, recupero dagli errori). I test unitari non sostituiscono una valutazione task-level.

## 3. Analisi avversariale

### Punti di forza (da preservare)

1. **Processo implementativo disciplinato:** il ciclo F1→F8 con gate di fattibilità e convalida live riduce il rischio di fondamenta non verificate.
2. **Onestà dei risultati:** il protocollo `unverified`/`failed` e `LIMITI.md` evitano dichiarazioni fuorvianti.
3. **Sicurezza di base solida:** sandbox plugin con Job Object, DPAPI, dashboard cifrata, redaction estesa.
4. **Osservabilità nativa:** OpenTelemetry e logging strutturato con redaction.
5. **Architettura ibrida pragmatica:** Python locale + n8n per integrazioni, con fallback multi-provider.

### Vulnerabilità critiche

1. **Dipendenza dal cloud per il vocale:** il ciclo audio/trascrizione dipende ancora da Gemini; non è offline totale e manca un TTS locale. Impatto su privacy, latenza, resilienza.
2. **Memoria non distribuita:** niente memoria semantica vettoriale né cross-device. Rischio di frammentazione del contesto e assenza di continuità di identità.
3. **Orchestrazione multi-agente embrionale:** agenti per fase, senza router dinamico capace di decomporre task complessi in parallelo o gerarchia.
4. **Verifica indipendente assente:** le azioni consequenziali non sono controllate da un sistema separato; rischio di errore correlato e prompt injection.
5. **Valutazione task-level mancante:** test prevalentemente unitari/mock, nessuna misura oggettiva su task reali e sotto carico.
6. **Documentazione plugin web incompleta:** `PLUGIN_WEB.md` è dichiarato "non ancora presente", il che limita l'estensibilità HTML/JS.

## 4. Valutazione: revisionare o implementare?

**Giudizio complessivo:** il piano è implementabile nella sua struttura portante, ma non è pronto per un rilascio *production-grade* senza revisioni mirate.

| Area | Stato | Raccomandazione |
|---|---|---|
| Processo implementativo (F1→F8) | ✅ Solido | Procedere |
| Architettura di base (Python + n8n + provider) | ✅ Pragmatica | Procedere, con monitoraggio |
| Sicurezza (guardrail, sandbox, DPAPI) | 🟡 Buona base | Revisione: verifica indipendente e isolamento più forte |
| Memoria e contesto | 🔴 Gap critico | Revisione obbligatoria: memoria vettoriale e cross-device |
| Orchestrazione multi-agente | 🟡 Embrionale | Revisione: router dinamico e pattern paralleli/gerarchici |
| Valutazione e affidabilità | 🔴 Gap | Revisione: benchmark task-level e test di robustezza |
| Dipendenza cloud per il vocale | 🟡 Rischio | Revisione: pipeline offline completa (STT + TTS locale) |
| Documentazione plugin web | 🟡 Incompleta | Completare prima di pubblicizzare l'estendibilità |

**In sintesi:** si può iniziare l'implementazione delle parti già validate, ma prima di considerare il sistema "maturo" serve un ciclo di revisione architetturale su memoria, orchestrazione e sicurezza. Le parti "DA VALIDARE LIVE" non sono debolezze nascoste, ma rischi dichiarati da chiudere con test dedicati.

## 5. Impatto sull'uso

### Per l'utente finale

- **Usabilità:** HUD/avatar e comandi vocali in italiano sono un punto di forza. Senza connessione o API key Gemini, però, l'esperienza vocale si degrada drasticamente.
- **Affidabilità percepita:** il protocollo di esito onesto (`unverified`) è un bene, ma se molte azioni restano non verificate la fiducia può calare. Senza memoria cross-sessione l'assistente è meno "personale" rispetto a PESA.
- **Privacy:** sandbox e DPAPI sono rassicuranti, ma l'invio di audio a Gemini in modalità cloud resta critico. Ollama/Whisper/Piper locali mitigano, ma non sono ancora il default per il vocale.

### Per sviluppatori/estensori

- **Estendibilità:** il loader di plugin Python è maturo; manca quello HTML/JS.
- **Debug e osservabilità:** ottimi strumenti, ma senza benchmark formali è difficile misurare l'impatto delle modifiche.

### Impatto sistemico

JARVIS VII si posiziona come assistente desktop Windows-first con orchestrazione workflow via n8n: una nicchia credibile, ma non ancora competitiva con PESA o le architetture super-agent su continuità cross-device e memoria persistente. Il punto di forza è la trasparenza del processo e la sicurezza di base, non l'avanguardia architetturale.

## 6. Root map delle criticità

```text
JARVIS VII – Root Map (criticità → cause radici → azioni)

├── 1. Dipendenza cloud per il vocale
│   ├── Causa: pipeline STT/TTS ancora legata a Gemini Live
│   ├── Impatto: offline limitato, latenza, privacy
│   └── Azione: completare pipeline locale (Whisper/Piper) come default; Gemini come fallback
│
├── 2. Memoria non distribuita
│   ├── Causa: MemoryStore/SQLite locale, assenza di DB vettoriale e sync cross-device
│   ├── Impatto: frammentazione del contesto, bassa personalizzazione
│   └── Azione: layer di memoria semantica (vettoriale) + modello di sync (CRDT o event sourcing)
│
├── 3. Orchestrazione multi-agente embrionale
│   ├── Causa: agenti per fase sequenziale, routing centralizzato
│   ├── Impatto: difficoltà a gestire task complessi in parallelo
│   └── Azione: router dinamico con pattern paralleli/gerarchici (rif. Google Cloud agentic patterns)
│
├── 4. Verifica indipendente assente
│   ├── Causa: controllo delle azioni critiche affidato allo stesso LLM
│   ├── Impatto: rischio di errore correlato e prompt injection
│   └── Azione: checker indipendente (modello diverso o regole simboliche) per azioni T2/T3
│
├── 5. Valutazione task-level mancante
│   ├── Causa: test unitari/mock dominanti, pochi benchmark end-to-end
│   ├── Impatto: impossibile misurare l'affidabilità reale
│   └── Azione: framework di valutazione (es. RAGChecker, checklist di architettura verificabile)
│
└── 6. Documentazione plugin web incompleta
    ├── Causa: PLUGIN_WEB.md non ancora presente
    ├── Impatto: ecosistema di estensioni HTML/JS limitato
    └── Azione: completare specifica e loader dedicato prima di promuovere l'estendibilità
```

> La root map non include i punti di forza (processo F1→F8, sandbox, logging): sono fattori abilitanti già presenti, da preservare come fondamenta.

## 7. Conclusione

JARVIS VII è un progetto serio, ben ingegnerizzato e metodologicamente onesto. Il piano è implementabile nella sua ossatura, ma non è ancora "pronto per il prime time" senza un ciclo di revisione su memoria, orchestrazione multi-agente, verifica indipendente e valutazione formale. Rispetto a PESA, alle architetture a doppio emisfero e ai pattern multi-agente di Google Cloud, è forte sulla disciplina di processo e sulla sicurezza di base, ma in ritardo su intelligenza distribuita e continuità di contesto.

**Raccomandazione operativa:** procedere con le fasi già validate e pianificare un **"Cycle 0"** di revisione architetturale prima di dichiarare il sistema maturo per l'uso quotidiano.

---

# Parte II – Root Map implementativa

**Obiettivo:** tradurre le 6 criticità della root map di analisi in un piano eseguibile, integrato con il ciclo F1→F8, con dipendenze, criteri di accettazione e gate decisionali.

## 0. Struttura generale

```text
JARVIS VII – Implementation Root Map
│
├── CYCLE 0 – Architectural Revision (parallelo, 6 workstream)
│   ├── WS-1  Voice Local Pipeline
│   ├── WS-2  Distributed Memory Layer
│   ├── WS-3  Multi-Agent Router
│   ├── WS-4  Independent Verification
│   ├── WS-5  Task-Level Evaluation
│   └── WS-6  Web Plugin SDK
│
├── CYCLE 1 – Integration & Hardening
│   ├── INT-1  Integrazione WS-1..WS-6 nel core
│   ├── INT-2  Security regression (prompt injection, sandbox)
│   └── INT-3  Documentation update (LIMITI.md, README, ARCHITECTURE)
│
├── CYCLE 2 – Production Readiness
│   ├── PR-1  Benchmark gate
│   ├── PR-2  Rollback & disaster recovery
│   └── PR-3  Release candidate
│
└── CYCLE 3 – Maturity (post-release)
    ├── M-1  Cross-device identity continuity
    ├── M-2  Procedural memory (skills)
    └── M-3  Ecosystem plugin marketplace
```

**Regola di ingresso:** nessun workstream del Cycle 0 entra in Cycle 1 senza Acceptance Criteria soddisfatti e test suite verde. Ogni workstream segue F1→F8.

## 1. Cycle 0 – Workstream dettagliati

### WS-1 – Voice Local Pipeline (P0)

```text
WS-1 Voice Local Pipeline
│
├── 1.1 STT locale
│   ├── Scelta tecnica: faster-whisper (CTranslate2) o whisper.cpp
│   ├── Modelli: small/medium quantizzati (INT8) su CPU; base su GPU
│   ├── VAD: Silero VAD (pre-segmentazione, riduce allucinazioni)
│   ├── Wake word: openWakeWord (offline) o Porcupine
│   ├── Acceptance: WER ≤ 10% su 100 utterance italiane; latenza end-to-end < 500ms su CPU mid-range
│   └── Dipendenze: nessuna
│
├── 1.2 TTS locale
│   ├── Scelta tecnica: Piper (già in uso) con voci italiane; fallback Kokoro
│   ├── Streaming: sintesi a chunk per ridurre time-to-first-audio
│   ├── Acceptance: MOS ≥ 3.5; time-to-first-audio < 200ms
│   └── Dipendenze: nessuna
│
├── 1.3 Fallback cloud (Gemini Live)
│   ├── Trigger: latenza locale > soglia o richiesta esplicita utente
│   ├── Policy: opt-in per feature, non opt-out (privacy)
│   ├── Acceptance: switch locale→cloud < 1s; log di ogni switch
│   └── Dipendenze: 1.1, 1.2
│
└── 1.4 Config & telemetry
    ├── Flag: voice.mode = local | cloud | auto
    ├── Metriche OTel: stt_latency, tts_ttfa, wer_sample, fallback_rate
    ├── Acceptance: dashboard mostra fallback_rate < 5% in uso normale
    └── Dipendenze: 1.1–1.3
```

**Rischio residuo:** qualità STT su audio rumoroso. *Mitigazione:* VAD + denoise (RNNoise) prima dello STT.

### WS-2 – Distributed Memory Layer (P0)

```text
WS-2 Distributed Memory Layer
│
├── 2.1 Memoria episodica (event sourcing)
│   ├── Scelta: SQLite append-only + indici temporali
│   ├── Schema: event_id, session_id, ts, actor, type, payload, embedding_ref
│   ├── Acceptance: append < 5ms; query per sessione < 20ms su 1M eventi
│   └── Dipendenze: nessuna
│
├── 2.2 Memoria semantica (vettoriale)
│   ├── Scelta: sqlite-vec (leggero, stesso DB) o LanceDB (se serve scalabilità)
│   ├── Embedding: bge-m3 o nomic-embed-text via Ollama locale
│   ├── Chunking: semantico (per paragrafo/turno), non fixed-size
│   ├── Acceptance: recall@5 ≥ 0.85 su 200 query annotate; latenza < 100ms su 10k chunk
│   └── Dipendenze: 2.1
│
├── 2.3 Memoria procedurale (skills)
│   ├── Scelta: YAML/JSON declarativo + esecutore Python
│   ├── Formato: trigger, precondizioni, step, postcondizioni, rollback
│   ├── Acceptance: 5 skill registrate ed eseguibili con verifica postcondizioni
│   └── Dipendenze: 2.2
│
├── 2.4 Sincronizzazione cross-device
│   ├── Scelta: Automerge (CRDT) o ElectricSQL; sync server opzionale self-hosted
│   ├── Policy: E2EE sul sync server; chiave derivata da DPAPI
│   ├── Conflitti: last-writer-wins per eventi, merge per vettori
│   ├── Acceptance: sync < 5s su LAN; 0 perdite dati su 100 conflitti simulati
│   └── Dipendenze: 2.1, 2.2
│
└── 2.5 Migrazione da MemoryStore esistente
    ├── Script: backfill eventi → 2.1; re-embed → 2.2
    ├── Dual-write durante la transizione (feature flag memory.v2)
    ├── Acceptance: 100% eventi migrati; rollback testato
    └── Dipendenze: 2.1–2.4
```

**Nota architetturale:** la memoria a tre livelli (episodica/semantica/procedurale) allinea JARVIS VII a PESA e alle architetture a doppio emisfero, senza richiedere un rewrite.

### WS-3 – Multi-Agent Router (P0)

```text
WS-3 Multi-Agent Router
│
├── 3.1 Agent Registry
│   ├── Ogni agente dichiara: capabilities, cost, latency_class, risk_level
│   ├── Formato: dataclass Python + validazione JSON Schema
│   ├── Acceptance: 100% agenti esistenti registrati; introspection via API
│   └── Dipendenze: nessuna
│
├── 3.2 Router dinamico
│   ├── Scelta: classificatore LLM leggero (es. qwen2.5-3b locale) + regole simboliche
│   ├── Pattern: sequential, fan-out/fan-in, supervisor→workers
│   ├── Decision trace: ogni routing loggato con reasoning e confidence
│   ├── Acceptance: task complesso decomposto in ≥3 agenti paralleli; trace ispezionabile
│   └── Dipendenze: 3.1
│
├── 3.3 Confini con n8n
│   ├── n8n resta per: integrazioni esterne, scheduling, webhook
│   ├── Python router per: orchestrazione intra-sessione, decisioni realtime
│   ├── Contratto: n8n chiamato solo via tool-call tipizzati (no logica di routing in n8n)
│   ├── Acceptance: 0 decisioni di routing dentro workflow n8n
│   └── Dipendenze: 3.2
│
└── 3.4 Gestione errori e retry
    ├── Politica: retry esponenziale per errori transienti; circuit breaker per provider
    ├── Fallback: provider diverso → agente diverso → human-in-the-loop
    ├── Acceptance: 95% dei task recupera da errore singolo senza intervento umano
    └── Dipendenze: 3.2, 3.3
```

**Rischio residuo:** il classificatore locale può sbagliare su task ambigui. *Mitigazione:* confidence threshold → escalation a supervisor LLM o a `ask` (protocollo esistente).

### WS-4 – Independent Verification (P0)

```text
WS-4 Independent Verification
│
├── 4.1 Classificazione rischio azioni
│   ├── T0: read-only (nessuna verifica)
│   ├── T1: write reversibile (verifica leggera)
│   ├── T2: write irreversibile / esterno (verifica indipendente)
│   ├── T3: azioni distruttive / finanziarie (verifica + human-in-the-loop)
│   ├── Acceptance: 100% azioni esistenti classificate; default = T2 se incerto
│   └── Dipendenze: nessuna
│
├── 4.2 Checker indipendente
│   ├── Scelta: LLM di famiglia diversa (es. Claude Haiku o Mistral) via API
│   ├── Prompt: "given action + context + policy, approve/deny with reason"
│   ├── Policy engine: regole simboliche (allow/deny list, capability bounds)
│   ├── Acceptance: 0 azioni T3 eseguite senza approvazione; audit trail completo
│   └── Dipendenze: 4.1
│
├── 4.3 Anti prompt-injection hardening
│   ├── Separazione: contenuti esterni (web, documenti) mai eseguiti come istruzioni
│   ├── Marcatura: ogni contenuto esterno wrappato in [UNTRUSTED]...[/UNTRUSTED]
│   ├── Test suite: 50 payload di injection noti → 100% bloccati
│   ├── Acceptance: 0 bypass su suite red-team
│   └── Dipendenze: 4.2
│
└── 4.4 Human-in-the-loop UI
    ├── Richiesta approvazione: HUD + notifica + timeout con default deny
    ├── Audit: chi, cosa, quando, perché, esito
    ├── Acceptance: approvazione < 30s; 100% decisioni loggate
    └── Dipendenze: 4.2
```

**Allineamento:** risponde alla checklist di "architettura verificabile" (indipendenza, evidenza, neutralità).

### WS-5 – Task-Level Evaluation (P1)

```text
WS-5 Task-Level Evaluation
│
├── 5.1 Benchmark suite agenti
│   ├── Categorie: QA documentale, automazione desktop, multi-step tool use, voce end-to-end
│   ├── Metriche: task success rate, latency p50/p95, error recovery, hallucination rate
│   ├── Dimensione: ≥ 50 task reali per categoria, versionati in repo
│   ├── Acceptance: baseline misurata e committata; run < 15 min
│   └── Dipendenze: WS-1, WS-3
│
├── 5.2 RAG evaluation (per WS-2)
│   ├── Scelta: RAGChecker o equivalente (faithfulness, context precision/recall)
│   ├── Dataset: 200 query annotate su corpus di test
│   ├── Acceptance: faithfulness ≥ 0.85; context recall ≥ 0.80
│   └── Dipendenze: WS-2
│
├── 5.3 CI integration
│   ├── Gate: il benchmark blocca il merge se il success rate scende > 5% vs baseline
│   ├── Report: artefatto HTML per ogni PR
│   ├── Acceptance: 100% PR con report benchmark
│   └── Dipendenze: 5.1, 5.2
│
└── 5.4 Regression detection
    ├── Confronto automatico vs baseline precedente
    ├── Alert su drift di latenza o qualità
    ├── Acceptance: alert < 24h da regressione introdotta
    └── Dipendenze: 5.3
```

### WS-6 – Web Plugin SDK (P1)

```text
WS-6 Web Plugin SDK
│
├── 6.1 Specifica PLUGIN_WEB.md
│   ├── Manifest: id, version, permissions, ui_slots, lifecycle hooks
│   ├── Sandbox: iframe + CSP strict + postMessage tipizzato
│   ├── Acceptance: spec approvata; 3 esempi funzionanti
│   └── Dipendenze: nessuna
│
├── 6.2 Loader
│   ├── Firma plugin: verifica hash + firma opzionale
│   ├── Isolamento: iframe sandboxed, nessun accesso a filesystem/network non dichiarato
│   ├── Acceptance: plugin malevolo di test bloccato; 0 escape dalla sandbox
│   └── Dipendenze: 6.1
│
└── 6.3 SDK & esempi
    ├── SDK JS/TS con types e helper postMessage
    ├── 3 esempi: widget meteo, pannello note, visualizzatore log
    ├── Acceptance: uno sviluppatore esterno completa un plugin in < 2h seguendo la doc
    └── Dipendenze: 6.2
```

## 2. Cycle 1 – Integration & Hardening

```text
CYCLE 1 Integration & Hardening
│
├── INT-1 Integrazione core
│   ├── Feature flag per ogni WS: voice.local, memory.v2, router.v2, verify.v1, eval.ci, plugin.web
│   ├── Ordine di merge: WS-1 → WS-2 → WS-3 → WS-4 → WS-5 → WS-6
│   ├── Acceptance: tutti i flag attivi in staging; 0 regressioni sulla suite esistente
│   └── Dipendenze: WS-1..WS-6
│
├── INT-2 Security regression
│   ├── Red-team: prompt injection, sandbox escape, privilege escalation
│   ├── Pen-test memoria: accesso non autorizzato al sync server
│   ├── Acceptance: 0 finding critici; 0 high aperti
│   └── Dipendenze: INT-1
│
└── INT-3 Documentation update
    ├── LIMITI.md: rimuovere voci chiuse, aggiungere nuovi limiti emersi
    ├── ARCHITECTURE.md: diagrammi aggiornati (memoria, routing, verifica)
    ├── README.md: quickstart con modalità local-first
    ├── Acceptance: doc review firmata; 0 riferimenti obsoleti
    └── Dipendenze: INT-1
```

**Gate di uscita Cycle 1:** tutti gli Acceptance Criteria WS soddisfatti, security regression pulita, documentazione aggiornata. Solo allora si entra in Cycle 2.

## 3. Cycle 2 – Production Readiness

```text
CYCLE 2 Production Readiness
│
├── PR-1 Benchmark gate
│   ├── Soglie minime per dichiarare "production-ready":
│   │   ├── Task success rate ≥ 80% per categoria
│   │   ├── Latency p95 voce < 1.5s
│   │   ├── Hallucination rate < 5%
│   │   └── Fallback cloud rate < 10%
│   ├── Acceptance: benchmark stabile per 7 giorni consecutivi
│   └── Dipendenze: WS-5
│
├── PR-2 Rollback & DR
│   ├── Rollback memoria: export/import completo entro 5 min
│   ├── Rollback voce: switch a cloud in < 1s
│   ├── DR test: simulazione perdita DB, recovery < 30 min
│   ├── Acceptance: DR drill eseguito e documentato
│   └── Dipendenze: WS-1, WS-2
│
└── PR-3 Release candidate
    ├── Versioning semantico (v7.0.0)
    ├── Changelog completo
    ├── Binary/installer firmato
    ├── Acceptance: RC validato su 3 macchine diverse (Win10, Win11, hardware low-end)
    └── Dipendenze: PR-1, PR-2
```

## 4. Cycle 3 – Maturity (post-release)

```text
CYCLE 3 Maturity
│
├── M-1 Cross-device identity continuity
│   ├── Profilo utente sincronizzato (preferenze, skills, memorie chiave)
│   ├── Ripresa sessione su altro device < 10s
│   └── Dipendenze: WS-2.4
│
├── M-2 Procedural memory (skills)
│   ├── Apprendimento skill da dimostrazione (record → generalizza)
│   ├── Libreria condivisa di skill
│   └── Dipendenze: WS-2.3
│
└── M-3 Ecosystem plugin marketplace
    ├── Repository pubblico, firma, review
    ├── Revenue share / licensing
    └── Dipendenze: WS-6
```

## 5. Matrice dipendenze e priorità

| WS | Priorità | Dipende da | Blocca | Stima (settimane) |
|---|---|---|---|---|
| WS-1 Voice local | P0 | — | WS-5.1, PR-2 | 3–4 |
| WS-2 Memory | P0 | — | WS-5.2, INT-1 | 4–6 |
| WS-3 Router | P0 | — | WS-5.1, INT-1 | 3–4 |
| WS-4 Verification | P0 | — | INT-2 | 3–4 |
| WS-5 Evaluation | P1 | WS-1, WS-2, WS-3 | PR-1 | 2–3 |
| WS-6 Web SDK | P1 | — | M-3 | 2–3 |
| INT-1..3 | P0 | WS-1..6 | PR-1..3 | 2 |
| PR-1..3 | P0 | INT, WS-5 | Release | 2 |
| Cycle 3 | P2 | PR-3 | — | 4–8 |

**Percorso critico:** `WS-2 → WS-5.2 → PR-1 → PR-3`. WS-2 è il collo di bottiglia: va avviato per primo e con più risorse.

## 6. Quick wins vs investimenti strutturali

```text
Quick wins (≤ 1 settimana, valore immediato)
├── QW-1  Flag voice.mode esplicito + telemetry fallback_rate (WS-1.4)
├── QW-2  Wrapper [UNTRUSTED] sui contenuti esterni (WS-4.3 parziale)
├── QW-3  Classificazione rischio T0–T3 delle azioni esistenti (WS-4.1)
├── QW-4  Baseline benchmark minima (10 task) per CI (WS-5.1 parziale)
└── QW-5  PLUGIN_WEB.md draft con 1 esempio (WS-6.1 parziale)

Investimenti strutturali (≥ 3 settimane)
├── IS-1  Memoria vettoriale + sync cross-device (WS-2)
├── IS-2  Router dinamico multi-pattern (WS-3.2)
├── IS-3  Pipeline voce completamente offline (WS-1.1–1.2)
└── IS-4  Checker indipendente + HITL (WS-4.2, WS-4.4)
```

**Raccomandazione:** partire in parallelo con QW-1..QW-4 mentre si pianifica IS-1. I quick win riducono il rischio percepito e forniscono dati per prioritizzare gli investimenti.

## 7. Gate decisionali (Go / No-Go)

```text
Gate G0 – Inizio Cycle 0
├── Criterio: root map approvata, owner per WS assegnati
└── Decisione: go

Gate G1 – Fine Cycle 0
├── Criterio: tutti gli Acceptance Criteria WS soddisfatti; suite verde
├── Se KO: rimandare Cycle 1, aprire remediation
└── Se OK: go a Cycle 1

Gate G2 – Fine Cycle 1
├── Criterio: 0 finding critici security; doc aggiornata
├── Se KO: remediation mirata
└── Se OK: go a Cycle 2

Gate G3 – Fine Cycle 2 (Release)
├── Criterio: soglie PR-1 raggiunte per 7 giorni; DR drill superato; RC validato
├── Se KO: estendere soak test
└── Se OK: release v7.0.0
```

## 8. Allocazione risorse suggerita

```text
Team minimo (4 persone, 10–12 settimane a Cycle 0)
├── Dev A (senior, ML/audio): WS-1, supporto WS-5.1
├── Dev B (senior, backend/data): WS-2, supporto WS-5.2
├── Dev C (mid, systems/agents): WS-3, WS-4
└── Dev D (mid, frontend/security): WS-6, supporto WS-4.3–4.4

Ruoli trasversali
├── Security reviewer: gate INT-2
├── Tech writer: INT-3
└── QA: WS-5, PR-1, PR-3
```

Se il team è più piccolo, serializzare: `WS-2 → WS-1 → WS-3 → WS-4 → WS-5 → WS-6`, con i quick win in parallelo.

## 9. Rischi e mitigazioni

| Rischio | Probabilità | Impatto | Mitigazione |
|---|---|---|---|
| WS-2 (memoria) più lungo del previsto | Alta | Alto | Partire per primo; spike su sqlite-vec vs LanceDB in settimana 1 |
| Qualità STT locale insufficiente in italiano | Media | Medio | Valutare faster-whisper medium; fallback cloud automatico (già previsto) |
| Router dinamico introduce regressioni | Media | Alto | Feature flag + benchmark WS-5 come gate |
| Checker indipendente aggiunge latenza | Media | Medio | Checker asincrono per T2, sincrono solo per T3 |
| Sync cross-device complesso (CRDT) | Media | Medio | Iniziare con sync unidirezionale (export/import), poi CRDT |
| Resistenza al cambiamento (n8n vs router Python) | Bassa | Basso | Contratto chiaro WS-3.3; n8n resta per le integrazioni |

## 10. Sintesi operativa

```text
┌─────────────────────────────────────────────────────────────────┐
│  ROOT MAP IMPLEMENTATIVA – JARVIS VII                           │
│                                                                 │
│  Settimana 1–2   │ QW-1..QW-5 + spike WS-2 (sqlite-vec)         │
│  Settimana 2–7   │ WS-2 Memory (critico) + WS-1 Voice           │
│  Settimana 3–7   │ WS-3 Router + WS-4 Verification              │
│  Settimana 6–9   │ WS-5 Evaluation + WS-6 Web SDK               │
│  Settimana 8–10  │ INT-1..3 Integration & Hardening             │
│  Settimana 10–12 │ PR-1..3 Production Readiness → v7.0.0        │
│  Post-release    │ Cycle 3 Maturity (M-1..M-3)                  │
│                                                                 │
│  Gate: G0 → G1 (fine WS) → G2 (fine INT) → G3 (fine PR)         │
└─────────────────────────────────────────────────────────────────┘
```

**Decisione finale:** la root map è eseguibile con il team attuale se si accetta un orizzonte di 10–12 settimane per Cycle 0+1 e 2 settimane per il Cycle 2. Il percorso critico è la memoria distribuita (WS-2): va avviata subito, con uno spike tecnico in settimana 1 per scegliere tra **sqlite-vec** (leggero, stesso DB) e **LanceDB** (scalabile). Tutti gli altri workstream possono procedere in parallelo senza blocchi reciproci fino a INT-1.
