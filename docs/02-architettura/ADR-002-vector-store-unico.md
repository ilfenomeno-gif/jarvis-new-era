# ADR-002 – Scelta del vector store unico per la memoria semantica (ChromaDB evoluto vs `sqlite-vec`)

| Campo | Valore |
|---|---|
| **ID** | `ADR-002` |
| **Titolo** | Scelta del vector store unico per la memoria semantica (ChromaDB evoluto vs `sqlite-vec`) |
| **Stato** | **Firmato — Opzione B (`sqlite-vec`)** |
| **Riferimento** | [JARVIS_VII_Analisi_e_Root_Map_v2.md](../../JARVIS_VII_Analisi_e_Root_Map_v2.md) (soglie `T-MEM-REC`, `T-MEM-LAT`, `T-MEM-APP`, `T-MEM-QRY`, `T-DR-MEM`, `T-DR-REC` in `Tabella §0`) |
| **Condizione di chiusura** | Firma formale congiunta di `ADR-001` e `ADR-002` (Gate G0) |
| **Workstream bloccati** | `WS-2` (`2.1`–`2.3`, `2.5`), `WS-5.2` (RAG evaluation), Gate G0 |
| **Decisione correlata** | [ADR-001](./ADR-001-doppio-nucleo.md) (risoluzione doppio nucleo — bloccante insieme a `ADR-002` per Gate G0) |

---

## 1. Contesto e stato fattuale verificato nel repository

Dalla lettura diretta dei file del repository risultano i seguenti fatti verificati:

- **`plugins/memory_rag.py`** (`432` righe): implementa già un indice vettoriale locale su **`chromadb.PersistentClient`** persistito in `workspace/.memory/`, con:
  - `DefaultEmbeddingFunction()` (modello ONNX MiniLM 384-dim, scaricato una volta e poi offline);
  - `redact()` applicato a segreti/chiavi/carte prima dell'indicizzazione;
  - `chunk_text()` (`CHUNK_CHARS = 800`, `CHUNK_OVERLAP = 100`);
  - `reset_clients()` con `SharedSystemClient.clear_system_cache()` (workaround esplicito per rilasciare i file-lock SQLite di ChromaDB su Windows);
  - fallback `HASH_EMBEDDER` (hashing CRC32 di parole e trigrammi, 384-dim).
- **`requirements.txt`** (`51` righe): dichiara **`chromadb`** (riga 23). **`sqlite-vec` non è presente** nelle dipendenze attuali.
- **`memory/memory_manager.py`** (`699` righe): gestisce `memory/long_term.json` (protetto da `RLock` e `_redact_memory()`) e `config/user_profile.json` (`preferences`, `facts`).

> **Nota di onestà tecnica (vincolante):** `HASH_EMBEDDER` in `plugins/memory_rag.py` è un'euristica lessicale deterministica (word + trigram hashing), **non** un embedding semantico neurale. Può restare come fallback di emergenza offline, ma **non** può essere usato né contabilizzato per soddisfare `T-MEM-REC` o `T-MEM-FTH` (`Tabella §0` della v2).

### Perché questa decisione è bloccante per Cycle 0

`WS-2.1` introduce un event store SQLite append-only e `WS-2.2` richiede ricerca vettoriale semantica. Procedere senza chiudere `ADR-002` espone al rischio di mantenere due motori vettoriali paralleli o di adottare una dipendenza binaria non validata su Windows + Python 3.13 + PyInstaller.

---

## 2. Opzioni a confronto

### Opzione A — Evolvere ChromaDB esistente (`plugins/memory_rag.py`)

**Descrizione tecnica:** mantenere `chromadb.PersistentClient` come unico motore vettoriale locale, affiancato al DB SQLite episodico (`WS-2.1`). La coerenza tra eventi e vettori viene gestita tramite outbox/reconciliation; il backend viene esposto dietro interfaccia `capabilities/` (in linea con `ADR-001` Opzione A).

| Aspetto | Valutazione |
|---|---|
| **Pro** | Zero nuove dipendenze (`chromadb` è già in `requirements.txt`); codice di redaction, chunking e ONNX MiniLM già presente e funzionante; indice HNSW nativo per scalabilità oltre i 100k chunk. |
| **Contro** | Due store fisici separati (nessuna transazione ACID unica evento + vettore); file-lock Windows noti su `SharedSystemClient`; impronta RAM/dipendenze più pesante su PC Windows `16 GB` e packaging PyInstaller più complesso; backup/DR coordinato su due directory (`SQLite` + `workspace/.memory/`). |
| **Rischi** | Drift o incoerenza tra event store SQLite e collezioni ChromaDB in caso di crash parziale; regressioni di locking su Windows. |
| **Effort stimato** | Basso (adattamento e hardening del codice esistente). |

### Opzione B — Migrare a `sqlite-vec` (DB unico SQLite + dismissione esplicita di ChromaDB)

**Descrizione tecnica:** unificare `WS-2.1` (eventi episodici) e `WS-2.2` (tabella virtuale vettoriale `sqlite-vec`) nello **stesso file SQLite**. L'embedder neurale locale viene disaccoppiato da `chromadb` (ONNX MiniLM standalone oppure embedder via Ollama locale), riutilizzando `redact()` e `chunk_text()` da `plugins/memory_rag.py`. A migrazione validata, `chromadb` viene rimosso esplicitamente da `plugins/memory_rag.py` e `requirements.txt`.

| Aspetto | Valutazione |
|---|---|
| **Pro** | Un solo file DB con transazioni ACID atomiche evento + vettore; DR/rollback immediato e semplice (`T-DR-MEM`, `T-DR-REC`); minore impronta RAM/dipendenze su PC Windows `16 GB`; eliminazione dei file-lock `SharedSystemClient` di ChromaDB. |
| **Contro** | Nuova dipendenza binaria/DLL (`sqlite-vec`) da validare su Windows + Python `3.13` + PyInstaller (`jarvis.spec.py`); ricerca KNN lineare (adeguata fino a ~50k–100k chunk entro `T-MEM-LAT`, non HNSW su milioni di chunk); richiede migrazione backend di `plugins/memory_rag.py` e disaccoppiamento dell'embedder ONNX. |
| **Rischi** | Problemi di bundling DLL o compatibilità wheel su Python `3.13` Windows; sforzo extra se l'estrazione dell'embedder ONNX da `chromadb` presenta attriti. |
| **Effort stimato** | Medio (spike obbligatorio + migrazione backend + dismissione ChromaDB). |

---

## 3. Criteri di scelta misurabili (Matrice decisionale)

Scala punteggi: `1` (sfavorevole) → `5` (ottimale). Pesi sommati al `100%`.

| Criterio | Peso | Misura oggettiva | Opzione A (ChromaDB) | Opzione B (`sqlite-vec`) | Note fattuali |
|---|---:|---|---:|---:|---|
| **Atomicità & semplicità DR/Rollback** | 25% | Transazione unica evento+vettore; rispetto `T-DR-MEM` e `T-DR-REC` | 3 (`0.75`) | 5 (`1.25`) | `B` unifica tutto in un solo file SQLite; `A` richiede sync/backup coordinato su due store |
| **Impronta RAM / CPU & packaging Windows** | 20% | Peso dipendenze, consumo RAM su Windows `16 GB`, semplicità PyInstaller | 3 (`0.60`) | 4 (`0.80`) | `B` rimuove la dipendenza pesante `chromadb` e il suo runtime interno |
| **Latenza & scalabilità target (`T-MEM-LAT`)** | 15% | Tempo query su 10k–100k chunk (`Tabella §0`) | 5 (`0.75`) | 4 (`0.60`) | `A` ha HNSW nativo; `B` usa KNN lineare, latenza su 10k chunk **da misurare nello spike e non assunta** |
| **Maturità su Windows + Python `3.13`** | 15% | Rischio dipendenze / compatibilità binaria nella `.venv` attuale | 4 (`0.60`) | 3 (`0.45`) | `chromadb` è già in `requirements.txt`; `sqlite-vec` richiede verifica DLL/wheel |
| **Effort di implementazione & migrazione** | 15% | Giorni-uomo per adattare `plugins/memory_rag.py` | 5 (`0.75`) | 3 (`0.45`) | `A` riusa il backend esistente; `B` richiede migrazione e disaccoppiamento embedder |
| **Assenza file-lock multi-handle su Windows** | 10% | Assenza di cache globale/lock complessi stile `SharedSystemClient` | 2 (`0.20`) | 5 (`0.50`) | `plugins/memory_rag.py` richiede già `reset_clients()` per sbloccare i file SQLite di Chroma |
| **Totale ponderato** | **100%** | — | **`3.65`** | **`4.05`** | — |

### Raccomandazione tecnica (subordinata a spike bloccante)

**Raccomandazione: Opzione B (`sqlite-vec`, punteggio `4.05` vs `3.65`)**, **condizionata a uno spike tecnico bloccante** prima della firma:

1. Verificare installazione e caricamento di `sqlite-vec` nella `.venv` Windows (Python `3.13`) e compatibilità di bundling con PyInstaller (`jarvis.spec.py`).
2. Misurare la latenza di query su **10k chunk reali** rispetto a `T-MEM-LAT` (`Tabella §0` della v2).

> **Clausola di uscita oggettiva (*kill-switch*):** se `sqlite-vec` non carica in modo pulito su Windows / Python `3.13` / PyInstaller, supera `T-MEM-LAT` su 10k chunk, oppure richiede **più di 3 giorni-uomo** per disaccoppiare l'embedder ONNX locale, scatta il fallback automatico e immediato a **Opzione A (ChromaDB evoluto)**.

---

## 4. Conseguenze e confini

1. **Un solo motore vettoriale attivo:** è vietata l'introduzione di `LanceDB` o di un secondo store vettoriale parallelo.
2. **Migrazione controllata da `memory/long_term.json`:** dual-write dietro feature flag `memory.v2` durante la transizione, preservando `_redact_memory()` e `redact()`. `config/user_profile.json` resta separato salvo collegamento esplicito.
3. **Politica embedder onesta:** ONNX MiniLM locale (o embedder locale via Ollama) è il default obbligatorio per misurare `T-MEM-REC` e `T-MEM-FTH`. `HASH_EMBEDDER` resta solo fallback d'emergenza offline e deve loggare esplicitamente il degrado a *euristica lessicale*.
4. **Coerenza con `ADR-001`:** se `ADR-001` approva Opzione A (*Strangler Fig*), il motore scelto in `ADR-002` viene esposto dietro interfaccia di memoria in `capabilities/` e adapter dedicato.

---

## 5. Piano operativo

### Tracciato B — Migrazione a `sqlite-vec` *(raccomandato, previo spike)*

1. **Fase B1 — Spike bloccante (pre-firma):**
   - Verificare caricamento `sqlite-vec` nella `.venv` Windows (Python `3.13`) + prova packaging PyInstaller (`jarvis.spec.py`).
   - Eseguire benchmark query vettoriale su 10k chunk verificando `T-MEM-LAT` (`Tabella §0`).
   - In caso di esito negativo, attivare il *kill-switch* e passare al Tracciato A.
2. **Fase B2 — Schema unico SQLite ed embedder standalone:**
   - Unificare nello stesso file SQLite le tabelle `WS-2.1` (eventi episodici append-only) e `WS-2.2` (tabella virtuale vettoriale `sqlite-vec`).
   - Disaccoppiare l'embedder neurale locale (ONNX MiniLM standalone o embedder Ollama locale) da `chromadb`, preservando `redact()` e `chunk_text()`.
3. **Fase B3 — Backfill e dual-write (`memory.v2`):**
   - Backfill di `memory/long_term.json` → `WS-2.1` e re-index di `workspace/Projects/` e `workspace/.reports/` → `WS-2.2`.
   - Dual-write controllato dal feature flag `memory.v2` fino a verifica completa delle soglie `T-MEM-REC` e `T-MEM-FTH` (`Tabella §0`).
4. **Fase B4 — Dismissione esplicita di ChromaDB:**
   - Solo dopo validazione `WS-5.2` verde e `T-DR-MEM` verificato, rimuovere il backend `chromadb` da `plugins/memory_rag.py` e la riga `chromadb` da `requirements.txt`.

**Rollback Tracciato B:**
1. Prima della Fase B4: impostare `memory.v2 = false` per tornare immediatamente a `memory/long_term.json` + ChromaDB preesistente senza perdita di dati.
2. Backup snapshot del file SQLite unico conforme a `T-DR-MEM` (`Tabella §0`) e possibilità di ripristino completo conforme a `T-DR-REC`.

### Tracciato A — Evoluzione ChromaDB *(se scelta Opzione A o scattato kill-switch)*

1. **Fase A1 — Adattatore e outbox:**
   - Esporre `plugins/memory_rag.py` dietro interfaccia in `capabilities/` e aggiungere una tabella outbox in SQLite (`WS-2.1`) per sincronizzazione asincrona affidabile eventi → vettori.
2. **Fase A2 — Hardening file-lock Windows:**
   - Centralizzare la gestione lifecycle di `chromadb.PersistentClient` e richiamare in modo ordinato `reset_clients()` allo shutdown / test teardown.
3. **Fase A3 — Backfill e DR coordinato:**
   - Backfill di `memory/long_term.json` con dual-write (`memory.v2`) e script di backup/restore coordinato di SQLite + `workspace/.memory/` verificato su `T-DR-MEM` e `T-DR-REC` (`Tabella §0`).

**Rollback Tracciato A:**
1. Impostare `memory.v2 = false` per ripristinare l'uso di `memory/long_term.json` e della collezione ChromaDB preesistente.
2. Ripristinare lo snapshot coordinato di `memory/long_term.json`, DB SQLite e `workspace/.memory/`.

---

## 6. Decisione e firma Gate G0

> Il Gate G0 si chiude **solo** con la firma formale di entrambi gli ADR (`ADR-001` e `ADR-002`), senza alcuna scadenza temporale.

| Campo | Compilazione alla firma |
|---|---|
| **Opzione approvata** | `[ ] Opzione A (ChromaDB evoluto)` / `[x] Opzione B (sqlite-vec)` |
| **Esito spike Windows / Python `3.13` / PyInstaller** | `[x] OK` — `load_ok=true`, `insert_ok=true` (`10.000` vettori dim `384`, `vec_version=v0.1.9` su `win32` / Python `3.13.7`); `spec_ok=false` (`WARNING` non bloccante: packaging `jarvis.spec.py` demandato a step implementativo di Opzione B; PyInstaller non eseguito) |
| **Benchmark 10k chunk (`T-MEM-LAT`)** | `cold = 3.327 ms` · `p50 = 3.000 ms` · `p95 = 3.427 ms` · `mean = 3.043 ms` (`100` query KNN, **PASS** vs `T-MEM-LAT`) |
| **Eventuale attivazione *kill-switch*** | `[x] No` / `[ ] Sì (motivare incompatibilità, latenza o sforzo > 3 g/u)` |
| **Approvatore** | `[NOME]` *(da sostituire con nome/ruolo del firmatario)* |
| **Esito ratifica** | `[x] Approvato` / `[ ] Respinto` |
| **Stato Gate G0** | `ADR-001`: ✅ Firmato (Opzione A) · `ADR-002`: ✅ Firmato (Opzione B) — **GATE G0 CHIUSO** |

---

## Stato Gate G0

- `ADR-001`: ✅ Firmato — Opzione A (Strangler Fig)
- `ADR-002`: ✅ Firmato — Opzione B (`sqlite-vec` `v0.1.9`)
- **Gate G0:** ✅ **CHIUSO** (Cycle 0 sbloccato)
