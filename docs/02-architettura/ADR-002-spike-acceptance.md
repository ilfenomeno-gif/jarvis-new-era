# ADR-002 – Criteri di accettazione dello spike `sqlite-vec`

| Campo | Valore |
|---|---|
| **Riferimento** | [ADR-002-vector-store-unico.md](./ADR-002-vector-store-unico.md) · [Tabella §0](../../JARVIS_VII_Analisi_e_Root_Map_v2.md#0--tabella-unica-delle-soglie-numeriche-ssot) |
| **Script** | [scripts/spike_sqlite_vec.py](../../scripts/spike_sqlite_vec.py) |
| **Stato esecuzione** | **`PASS`** (eseguito localmente su `win32` / Python `3.13.7`, `sqlite-vec v0.1.9`: `load_ok=true`, `insert_ok=true`, `cold=3.327 ms`, `p50=3.000 ms`, `p95=3.427 ms`, `mean=3.043 ms`; `spec_ok=false` `WARNING` non bloccante) |

---

## Criteri di decisione (`PASS` / `FAIL`)

- **`PASS`** se e solo se **tutte e tre** le condizioni tecniche seguenti sono vere:
  - `load_ok == true` (`sqlite_vec` importato e caricato in SQLite su Windows + Python `3.13`)
  - `insert_ok == true` (tabella virtuale `vec0` creata e `10.000` vettori dim `384` inseriti)
  - `benchmark_p95_ms <= 100` (conforme a `T-MEM-LAT` in `Tabella §0`)
- **`FAIL`** se **qualsiasi** delle tre condizioni precedenti è falsa.
- **`spec_ok` (informativo, non blocking):** se `spec_ok == false`, lo spike **non** fallisce ma emette `warning`: *"sqlite-vec funziona; aggiunta a jarvis.spec.py è step di implementazione di Opzione B, non blocker della scelta."*

### Coerenza con la matrice decisionale (`ADR-002`)

Nella matrice di [ADR-002-vector-store-unico.md](./ADR-002-vector-store-unico.md), **Opzione B (`sqlite-vec`, `4.05`)** supera **Opzione A (`ChromaDB`, `3.65`)** con un margine di **`0.40` punti**. Questo spike è la verifica empirica sul merito tecnico reale (caricamento binario Windows + Python `3.13`, inserimento `10k` vettori, latenza `p95` rispetto a `T-MEM-LAT`), non un check su righe di packaging mancanti in un file di spec.

### Esito vincolante

- **`FAIL`** → attivazione immediata del *kill-switch* su **Opzione A (ChromaDB evoluto)**; `ADR-002` firmato **A**.
- **`PASS`** → `ADR-002` firmato **B (`sqlite-vec`)**; l'eventuale `warning` su `jarvis.spec.py` viene risolto come normale step di implementazione di Opzione B (insieme alla verifica di disaccoppiamento dell'embedder ONNX locale).

> **Nota fattuale su `jarvis.spec.py`:** allo stato attuale `jarvis.spec.py` è un estratto minimale privo di riferimenti a `sqlite_vec`; `spec_ok` viene riportato a solo scopo informativo. Non modificare `requirements.txt` finché non è chiuso lo spike.

---

## Esecuzione locale richiesta

### Prerequisiti
- Workspace attivo: `C:\Users\PC\Downloads\jarvis-vii-app`
- Ambiente `.venv` attivo
- Pacchetto `sqlite-vec` installato nella sola `.venv` (senza modificare `requirements.txt`):
  ```powershell
  .\.venv\Scripts\python.exe -m pip install sqlite-vec
  ```

### Comando esatto
```powershell
python scripts/spike_sqlite_vec.py
```
*(equivalente esplicito senza attivare la shell: `.\.venv\Scripts\python.exe scripts/spike_sqlite_vec.py`)*

### Output JSON atteso
```json
{
  "status": "unverified_until_local_run",
  "load_ok": true,
  "insert_ok": true,
  "benchmark_cold_ms": 0.0,
  "benchmark_p50_ms": 0.0,
  "benchmark_p95_ms": 0.0,
  "benchmark_mean_ms": 0.0,
  "spec_ok": false,
  "spec_note": "...",
  "warning": "sqlite-vec funziona; aggiunta a jarvis.spec.py è step di implementazione di Opzione B, non blocker della scelta.",
  "verdict": "pass"
}
```

### Passo successivo
Incollare integralmente l'output JSON ottenuto in chat per registrare i valori reali in [ADR-002-vector-store-unico.md](./ADR-002-vector-store-unico.md), firmare `ADR-002` (**A** o **B**) in base al `verdict` e chiudere il **Gate G0**.
